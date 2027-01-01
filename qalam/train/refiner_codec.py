"""Train Qalam's picture refiner (qalam/refiner.py) against its PINNED picture codec: the input is what the codec gives back for the half-size picture, the target is
the picture itself. Same command line as the codec trainers (`--state`, `--hours`), so the codec notebook takes it in its turn; nothing to train before a pin exists."""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
import urllib.request
from pathlib import Path

import torch
import torch.nn.functional as F

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from qalam.image_codec import ImageCodec  # noqa: E402
from qalam.refiner import Refiner  # noqa: E402

PIN_URL = "https://github.com/jonsnow-org/Ttbik/releases/download/qalam-state/image_codec_pinned.pt"
HI = 192


def load_codec(path: Path) -> ImageCodec:
    blob = torch.load(path, map_location="cpu", weights_only=True)
    codec = ImageCodec(**blob["args"])
    codec.load_state_dict(blob["model"])
    return codec.eval()


def pair(codec: ImageCodec, hi: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
    with torch.no_grad():
        lo = F.interpolate(hi, scale_factor=0.5, mode="area")
        return codec.decode(codec.encode(lo)), hi


def crops(pictures: list[torch.Tensor], n: int, rng: random.Random) -> torch.Tensor:
    out = []
    for _ in range(n):
        p = pictures[rng.randrange(len(pictures))]
        y, x = rng.randrange(p.shape[1] - HI + 1), rng.randrange(p.shape[2] - HI + 1)
        out.append(p[:, y:y + HI, x:x + HI])
    return torch.stack(out).float() / 127.5 - 1.0


@torch.no_grad()
def measure(net: Refiner, pairs: list) -> dict:
    db = lambda a, b: float(10 * torch.log10(4.0 / ((a - b) ** 2).mean().clamp_min(1e-9)))          # noqa: E731
    mine = [db(net(low), hi) for low, hi in pairs]
    plain = [db(F.interpolate(low, scale_factor=2, mode="bicubic", align_corners=False).clamp(-1, 1), hi) for low, hi in pairs]
    return {"psnr_db": round(sum(mine) / len(mine), 3), "enlarged_db": round(sum(plain) / len(plain), 3), "held": len(pairs)}


def _edges(x: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
    return x[..., 1:] - x[..., :-1], x[..., 1:, :] - x[..., :-1, :]


def train(state: Path, hours: float, codec: ImageCodec | None = None, pictures: list | None = None, max_steps: int | None = None, batch: int = 0, log=print) -> dict:
    """`codec` / `pictures` (uint8 [3,H,W], short side >= 192) replace the downloads (tests)."""
    state.mkdir(parents=True, exist_ok=True)
    if codec is None:
        pin = state / "image_codec_pinned.pt"
        try:
            with urllib.request.urlopen(urllib.request.Request(PIN_URL, headers={"User-Agent": "qalam-codec"}), timeout=300) as r:
                pin.write_bytes(r.read())
        except OSError as exc:
            log(f"no pinned picture codec yet ({type(exc).__name__}): nothing to refine")
            return {}
        codec = load_codec(pin)
        pin.unlink()
    device = "cuda" if torch.cuda.is_available() else "cpu"
    codec = codec.to(device)
    saved = torch.load(state / "codec.pt", map_location=device, weights_only=True) if (state / "codec.pt").exists() else None
    net = Refiner(**(saved["args"] if saved else {})).to(device)
    opt = torch.optim.AdamW(net.parameters(), lr=2e-4, betas=(0.9, 0.95), weight_decay=0.01)
    step = 0
    if saved:
        net.load_state_dict(saved["model"])
        opt.load_state_dict(saved["opt"])
        step = int(saved["step"])
    rng = random.Random(step)
    if pictures is None:
        from vision_data import caption_slice

        from media_rows import large_pictures
        pictures = [t for _row, t in large_pictures(caption_slice(rng), 3000, step)]
    pictures = [p for p in pictures if min(p.shape[1:]) >= HI]
    if len(pictures) < 8:
        raise RuntimeError("no pictures to train the refiner on")
    held_set, used = pictures[::20] or pictures[:1], [p for i, p in enumerate(pictures) if i % 20]
    held = [pair(codec, crops([p], 1, random.Random(i)).to(device)) for i, p in enumerate(held_set[:100])]
    before = measure(net, held)
    t0, start = time.time(), step
    net.train()
    while time.time() < t0 + hours * 3600 and (max_steps is None or step - start < max_steps):
        low, hi = pair(codec, crops(used, batch or (32 if device == "cuda" else 6), rng).to(device))
        out = net(low)
        loss = F.l1_loss(out, hi) + sum(F.l1_loss(a, b) for a, b in zip(_edges(out), _edges(hi)))       # edges: blur costs
        opt.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
        opt.step()
        step += 1
    net.eval()
    after = measure(net, held)
    torch.save({"model": net.state_dict(), "args": net.args, "opt": opt.state_dict(), "step": step}, state / "codec.tmp")
    os.replace(state / "codec.tmp", state / "codec.pt")
    line = {"step": step, "trained_steps": step - start, "device": device, "before": before, "after": after}
    with open(state / "ledger.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(line) + "\n")
    log(json.dumps(line))
    return line


def better(source: Path) -> bool:
    """Worth using: it measured above a plain enlargement of the same decoded pictures."""
    try:
        last = json.loads((source / "ledger.jsonl").read_text(encoding="utf-8").strip().splitlines()[-1])["after"]
        return (source / "codec.pt").exists() and last["psnr_db"] > last["enlarged_db"] + 0.1
    except (OSError, ValueError, KeyError, IndexError):
        return False


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--state", required=True)
    p.add_argument("--hours", type=float, default=9.0)
    a = p.parse_args()
    train(Path(a.state), a.hours)
