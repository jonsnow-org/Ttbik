"""Train Qalam's own image codec (src/qalam/image_codec.py), resumable, on whatever the session has (CPU or GPU).

Data: Open Images V7 photographs, only rows whose licence is CC BY, fetched from its public bucket; id, author and licence of every picture used are kept beside the
weights. A fixed 1 in 50 of the ids is held out forever and never trained on. Each session appends one line to ledger.jsonl: held-out PSNR (dB), reconstruction error,
and how many of the 4096 codes the held-out pictures use. The codec is NOT final until those numbers are good; the language model trains on no image before that.

  python qalam/train/image_codec.py --state DIR --hours 8
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import random
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from qalam.image_codec import CODES, PATCH, ImageCodec, psnr  # noqa: E402

LISTS = {s: f"https://storage.googleapis.com/openimages/2018_04/{s}/{s}-images-with-rotation.csv" for s in ("validation", "test")}
IMAGE = "https://open-images-dataset.s3.amazonaws.com/{subset}/{id}.jpg"
SIDES = (96, 128, 160)          # several sizes: the language model may ask for any grid
SHORT = 176                     # pictures are kept with this short side


def held_out(image_id: str) -> bool:
    return int(hashlib.sha1(image_id.encode()).hexdigest(), 16) % 50 == 0


def _get(url: str, timeout: int = 60) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "qalam-codec"}), timeout=timeout) as r:
        return r.read()


def licensed_rows(text: str) -> list[dict]:
    """Rows of an Open Images list that carry a CC BY licence (anything else is not used)."""
    out = []
    for row in csv.DictReader(io.StringIO(text)):
        if "creativecommons.org/licenses/by/" in row.get("License", "") and row.get("ImageID") and row.get("Subset"):
            out.append({"id": row["ImageID"], "subset": row["Subset"], "license": row["License"], "author": row.get("Author", "")})
    return out


TRAIN_LIST = "https://storage.googleapis.com/openimages/2018_04/train/train-images-boxable-with-rotation.csv"      # ~1.7 million pictures
TRAIN_LIST_BYTES = 638_000_000


def train_slice(rng: random.Random, size: int = 20_000_000, get=None) -> list[dict]:
    """A random stretch of the big train list (about 50,000 rows), its first and last partial lines dropped: every session reads another part of the 1.7 million."""
    start = rng.randrange(0, TRAIN_LIST_BYTES - size)

    def ranged(a: int, b: int) -> str:
        req = urllib.request.Request(TRAIN_LIST, headers={"User-Agent": "qalam-codec", "Range": f"bytes={a}-{b}"})
        with urllib.request.urlopen(req, timeout=300) as r:
            return r.read().decode("utf-8", "replace")
    get = get or ranged
    header = get(0, 2000).split("\n", 1)[0]
    body = get(start, start + size).split("\n")[1:-1]
    return licensed_rows("\n".join([header] + body))


def to_tensor(data: bytes, short: int = SHORT) -> torch.Tensor | None:
    """JPEG bytes -> uint8 [3, H, W] with the short side `short` and the long side at most twice that."""
    from PIL import Image
    try:
        im = Image.open(io.BytesIO(data))
        im.draft("RGB", (short * 2, short * 2))
        im = im.convert("RGB")
        k = short / min(im.size)
        im = im.resize((max(short, round(im.width * k)), max(short, round(im.height * k))), Image.BICUBIC)
        w, h = min(im.width, short * 2), min(im.height, short * 2)
        im = im.crop(((im.width - w) // 2, (im.height - h) // 2, (im.width - w) // 2 + w, (im.height - h) // 2 + h))
        return torch.frombuffer(bytearray(im.tobytes()), dtype=torch.uint8).view(h, w, 3).permute(2, 0, 1).clone()
    except Exception:  # noqa: BLE001 - one broken file is skipped
        return None


def fetch_images(rows: list[dict], workers: int = 16) -> list[tuple[dict, torch.Tensor]]:
    def one(row):
        try:
            t = to_tensor(_get(IMAGE.format(subset=row["subset"], id=row["id"])))
        except Exception:  # noqa: BLE001
            t = None
        return None if t is None else (row, t)
    with ThreadPoolExecutor(workers) as pool:
        return [x for x in pool.map(one, rows) if x]


def crops(pictures: list[torch.Tensor], side: int, n: int, rng: random.Random) -> torch.Tensor:
    out = []
    for _ in range(n):
        p = pictures[rng.randrange(len(pictures))]
        y, x = rng.randrange(p.shape[1] - side + 1), rng.randrange(p.shape[2] - side + 1)
        c = p[:, y:y + side, x:x + side]
        out.append(c.flip(2) if rng.random() < 0.5 else c)
    return torch.stack(out).float() / 127.5 - 1.0


@torch.no_grad()
def measure(codec: ImageCodec, held: list[torch.Tensor], device: str) -> dict:
    was = codec.training
    codec.eval()
    db, l1, used = [], [], set()
    for i, p in enumerate(held):
        side_h, side_w = p.shape[1] // PATCH * PATCH, p.shape[2] // PATCH * PATCH
        x = (p[:, :side_h, :side_w].float() / 127.5 - 1.0).unsqueeze(0).to(device)
        codes = codec.encode(x)
        y = codec.decode(codes)
        db.append(psnr(y, x))
        l1.append(float((y - x).abs().mean()))
        used.update(codes.flatten().tolist())
    codec.train(was)
    return {"psnr_db": round(sum(db) / len(db), 3), "l1": round(sum(l1) / len(l1), 5), "codes_used": len(used), "codes": CODES, "held": len(held)}


def save(state: Path, codec: ImageCodec, opt: torch.optim.Optimizer, step: int) -> None:
    tmp = state / "codec.tmp"
    torch.save({"model": codec.state_dict(), "args": codec.args, "opt": opt.state_dict(), "step": step}, tmp)
    os.replace(tmp, state / "codec.pt")


def train(state: Path, hours: float, images: list[tuple[dict, torch.Tensor]] | None = None, max_steps: int | None = None, pool: int = 20000, batch: int = 0,
          width: int = 48, device: str | None = None, log=print) -> dict:
    """One session. `images` (row, uint8 tensor) replaces the download (tests)."""
    state.mkdir(parents=True, exist_ok=True)
    device = device or ("cuda" if torch.cuda.is_available() else "cpu")
    batch = batch or (48 if device == "cuda" else 12)
    saved = torch.load(state / "codec.pt", map_location=device, weights_only=True) if (state / "codec.pt").exists() else None
    codec = ImageCodec(**(saved["args"] if saved else {"width": width})).to(device)
    opt = torch.optim.AdamW(codec.parameters(), lr=2e-4, betas=(0.9, 0.95), weight_decay=0.01)
    step = 0
    if saved:
        codec.load_state_dict(saved["model"])
        opt.load_state_dict(saved["opt"])
        step = int(saved["step"])
    rng = random.Random(step)
    t0 = time.time()
    if images is None:
        rows = [r for url in LISTS.values() for r in licensed_rows(_get(url, 300).decode("utf-8", "replace"))]
        train_rows = [r for r in rows if not held_out(r["id"])]
        held_rows = sorted((r for r in rows if held_out(r["id"])), key=lambda r: r["id"])[:200]
        try:
            big = [r for r in train_slice(rng) + train_slice(rng) if not held_out(r["id"])]
        except Exception as exc:  # noqa: BLE001 - the smaller lists still train
            big = []
            log(f"train list not read ({type(exc).__name__})")
        train_rows = train_rows + big
        images = fetch_images(rng.sample(train_rows, min(pool, len(train_rows)))) + fetch_images(held_rows)
        log(f"pictures: {len(images):,} of {len(rows):,} CC BY rows ({time.time() - t0:.0f} s)")
    held = [t for r, t in images if held_out(r["id"])]
    used = [(r, t) for r, t in images if not held_out(r["id"])]
    if not used or not held:
        raise RuntimeError("no pictures to train on or to measure")
    with open(state / "pictures.jsonl", "a", encoding="utf-8") as f:
        for r, _ in used:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    pictures = [t for _, t in used]
    before = measure(codec, held, device)
    start_step, deadline, last_save = step, t0 + hours * 3600, time.time()
    codec.train()
    while time.time() < deadline and (max_steps is None or step - start_step < max_steps):
        x = crops(pictures, SIDES[step % len(SIDES)], batch, rng).to(device)
        _, info = codec(x)
        opt.zero_grad(set_to_none=True)
        info["loss"].backward()
        torch.nn.utils.clip_grad_norm_(codec.parameters(), 1.0)
        opt.step()
        step += 1
        if step % 50 == 0:
            codec.revive(info["latent"])
        if step % 200 == 0:
            log(f"step {step:,} | loss {float(info['loss']):.4f} | l1 {float(info['l1']):.4f}")
        if time.time() - last_save > 1200:
            save(state, codec, opt, step)
            last_save = time.time()
    save(state, codec, opt, step)
    entry = {"step": step, "trained_steps": step - start_step, "device": device, "before": before, "after": measure(codec, held, device)}
    with open(state / "ledger.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
    log("CODEC " + json.dumps(entry))
    return entry


def main(argv=None) -> dict:
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", type=Path, required=True)
    ap.add_argument("--hours", type=float, default=8.0)
    ap.add_argument("--pool", type=int, default=int(os.environ.get("QALAM_CODEC_PICTURES", "20000")))
    a = ap.parse_args(argv)
    return train(a.state, a.hours, pool=a.pool)


if __name__ == "__main__":
    main()
