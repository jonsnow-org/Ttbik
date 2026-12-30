"""Train Qalam's own motion codec (src/qalam/motion_codec.py), resumable, on whatever the session has.

Data: films of the Prelinger Archives on archive.org that are marked public domain (about 1,900 of them). Each session takes a different random set of films; one film in
twenty is held out forever. Every film used is written down beside the weights. ledger.jsonl gets one line a session: held-out PSNR of the three later frames, beside what
simply repeating the first frame would score (the codec is useful only where it beats that), and how many codes are used.

  python qalam/train/motion_codec.py --state DIR --hours 8
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from qalam.motion_codec import CODES, STRIDE, MotionCodec  # noqa: E402

SEARCH = "https://archive.org/advancedsearch.php?"
LICENSE = "public domain (Prelinger Archives, archive.org)"
SIDE = 128
GAP = 3                  # source frames between two kept frames (about 10 pictures a second)
MAX_BYTES = 150_000_000


def held_out(name: str) -> bool:
    return int(hashlib.sha1(name.encode()).hexdigest(), 16) % 20 == 0


def _get(url: str, timeout: int = 90):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "qalam-codec"}), timeout=timeout)


def films(rng: random.Random, count: int) -> list[str]:
    q = {"q": "collection:prelinger AND licenseurl:*publicdomain*", "fl[]": "identifier", "rows": "2000", "output": "json"}
    with _get(SEARCH + urllib.parse.urlencode(q)) as r:
        names = [d["identifier"] for d in json.load(r)["response"]["docs"]]
    held = [n for n in names if held_out(n)]
    rest = [n for n in names if not held_out(n)]
    return rng.sample(held, min(6, len(held))) + rng.sample(rest, min(count, len(rest)))


def film_file(name: str) -> str | None:
    with _get(f"https://archive.org/metadata/{urllib.parse.quote(name)}") as r:
        files = json.load(r).get("files", [])
    ok = [f for f in files if f.get("name", "").endswith(".mp4") and 1_000_000 < int(f.get("size", 0) or 0) < MAX_BYTES]
    return f"https://archive.org/download/{urllib.parse.quote(name)}/{urllib.parse.quote(min(ok, key=lambda f: int(f['size']))['name'])}" if ok else None


def clips_of(path: str, rng: random.Random, limit: int = 120) -> list[torch.Tensor]:
    """uint8 [4, 3, H, W] clips from random places of one film, short side SIDE, sides multiples of 16."""
    import cv2
    cap = cv2.VideoCapture(path)
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    out: list[torch.Tensor] = []
    for start in sorted(rng.sample(range(0, max(total - STRIDE * GAP, 0)), min(limit, max(total - STRIDE * GAP, 0)))):
        cap.set(cv2.CAP_PROP_POS_FRAMES, start)
        frames = []
        for k in range(STRIDE * GAP):
            ok, frame = cap.read()
            if not ok:
                break
            if k % GAP == 0:
                k_ = SIDE / min(frame.shape[:2])
                frame = cv2.resize(frame, (max(SIDE, round(frame.shape[1] * k_)), max(SIDE, round(frame.shape[0] * k_))))
                h, w = min(frame.shape[0], SIDE), min(frame.shape[1], SIDE * 4 // 3 // 16 * 16)
                top, left = (frame.shape[0] - h) // 2, (frame.shape[1] - w) // 2
                frames.append(torch.from_numpy(frame[top:top + h, left:left + w, ::-1].copy()).permute(2, 0, 1))
        if len(frames) == STRIDE:
            out.append(torch.stack(frames))
    cap.release()
    return out


def fetch(rng: random.Random, count: int, deadline: float, log=print) -> list[tuple[str, torch.Tensor]]:
    out: list[tuple[str, torch.Tensor]] = []
    for name in films(rng, count):
        if time.time() > deadline:
            break
        try:
            url = film_file(name)
            if not url:
                continue
            with tempfile.NamedTemporaryFile(suffix=".mp4") as f:
                with _get(url, 600) as r:
                    while chunk := r.read(1 << 20):
                        f.write(chunk)
                f.flush()
                out += [(name, c) for c in clips_of(f.name, rng)]
        except Exception as exc:  # noqa: BLE001 - one film is skipped
            log(f"film skipped: {type(exc).__name__}")
    log(f"{len(out):,} clips from {len({n for n, _ in out})} films")
    return out


def _batch(clips: list[torch.Tensor], idx: list[int]) -> torch.Tensor:
    return torch.stack([clips[i] for i in idx]).float() / 127.5 - 1.0


@torch.no_grad()
def measure(codec: MotionCodec, held: list[torch.Tensor], device: str) -> dict:
    was = codec.training
    codec.eval()
    err, still, used = [], [], set()
    for c in held:
        x = (c.float() / 127.5 - 1.0).unsqueeze(0).to(device)
        codes = codec.encode(x)
        y = codec.decode(x[:, 0], codes)
        err.append(float(((y[:, 1:] - x[:, 1:]) ** 2).mean()))
        still.append(float(((x[:, :1] - x[:, 1:]) ** 2).mean()))
        used.update(codes.flatten().tolist())
    codec.train(was)
    db = lambda values: round(float(10 * torch.log10(torch.tensor(4.0 / max(sum(values) / len(values), 1e-9)))), 3)       # noqa: E731
    return {"psnr_db": db(err), "repeating_first_frame_db": db(still), "codes_used": len(used), "codes": CODES, "held": len(held)}


def save(state: Path, codec, opt, step: int) -> None:
    tmp = state / "codec.tmp"
    torch.save({"model": codec.state_dict(), "args": codec.args, "opt": opt.state_dict(), "step": step}, tmp)
    os.replace(tmp, state / "codec.pt")


def train(state: Path, hours: float, clips: list | None = None, max_steps: int | None = None, films_count: int = 120, batch: int = 0, width: int = 48,
          device: str | None = None, log=print) -> dict:
    """`clips` = [(film name, uint8 [4,3,H,W])] replaces the download (tests)."""
    state.mkdir(parents=True, exist_ok=True)
    device = device or ("cuda" if torch.cuda.is_available() else "cpu")
    batch = batch or (48 if device == "cuda" else 12)
    saved = torch.load(state / "codec.pt", map_location=device, weights_only=True) if (state / "codec.pt").exists() else None
    codec = MotionCodec(**(saved["args"] if saved else {"width": width})).to(device)
    opt = torch.optim.AdamW(codec.parameters(), lr=3e-4, betas=(0.9, 0.95), weight_decay=0.01)
    step = 0
    if saved:
        codec.load_state_dict(saved["model"])
        opt.load_state_dict(saved["opt"])
        step = int(saved["step"])
    rng = random.Random(step)
    t0 = time.time()
    clips = clips if clips is not None else fetch(rng, films_count, t0 + hours * 3600 * 0.4, log)
    by_shape: dict = {}
    for name, c in clips:
        if not held_out(name):
            by_shape.setdefault(tuple(c.shape), []).append(c)
    held = [c for name, c in clips if held_out(name)][:200]
    if not by_shape or not held:
        raise RuntimeError("no clips to train on or to measure")
    with open(state / "films.jsonl", "a", encoding="utf-8") as f:
        for name in sorted({n for n, _ in clips if not held_out(n)}):
            f.write(json.dumps({"film": name, "license": LICENSE}) + "\n")
    groups = list(by_shape.values())
    weights = [len(g) for g in groups]
    before = measure(codec, held, device)
    start, deadline, last_save = step, t0 + hours * 3600, time.time()
    codec.train()
    while time.time() < deadline and (max_steps is None or step - start < max_steps):
        g = rng.choices(groups, weights)[0]
        _, info = codec(_batch(g, [rng.randrange(len(g)) for _ in range(batch)]).to(device))
        opt.zero_grad(set_to_none=True)
        info["loss"].backward()
        torch.nn.utils.clip_grad_norm_(codec.parameters(), 1.0)
        opt.step()
        step += 1
        if step % 50 == 0:
            codec.revive(info["latent"])
        if step % 200 == 0:
            log(f"step {step:,} | loss {float(info['loss']):.4f}")
        if time.time() - last_save > 1200:
            save(state, codec, opt, step)
            last_save = time.time()
    save(state, codec, opt, step)
    entry = {"step": step, "trained_steps": step - start, "device": device, "clips": len(clips), "before": before, "after": measure(codec, held, device)}
    with open(state / "ledger.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
    log("CODEC " + json.dumps(entry))
    return entry


def main(argv=None) -> dict:
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", type=Path, required=True)
    ap.add_argument("--hours", type=float, default=8.0)
    a = ap.parse_args(argv)
    return train(a.state, a.hours)


if __name__ == "__main__":
    main()
