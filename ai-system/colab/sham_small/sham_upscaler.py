"""Sham 1's own picture upscaler (owner 2027-01-01: higher resolution, not poor): twice the pixels with the detail its decoder loses, learned on top of a plain
enlargement. It starts as exactly that enlargement and is published only when it measures better, to its own dataset; the language model's codes never change.

  python sham_decoder_refine.py upscale 200        # kind, minutes
"""
from __future__ import annotations

import io
import json
import os
import random
import time
from pathlib import Path

import torch
import torch.nn.functional as F
from torch import nn

DATASET = "sham-image-upscaler"
FILE = "image_upscaler.pt"


class _Block(nn.Module):
    def __init__(self, width: int) -> None:
        super().__init__()
        self.a = nn.Conv2d(width, width, 3, padding=1)
        self.b = nn.Conv2d(width, width, 3, padding=1)

    def forward(self, x):
        return x + self.b(F.silu(self.a(x)))


class Upscaler(nn.Module):
    def __init__(self, width: int = 48, blocks: int = 6) -> None:
        super().__init__()
        self.args = {"width": width, "blocks": blocks}
        self.head = nn.Conv2d(3, width, 3, padding=1)
        self.body = nn.Sequential(*[_Block(width) for _ in range(blocks)])
        self.tail = nn.Conv2d(width, 12, 3, padding=1)
        nn.init.zeros_(self.tail.weight)
        nn.init.zeros_(self.tail.bias)

    def forward(self, x):
        up = F.interpolate(x, scale_factor=2, mode="bicubic", align_corners=False)
        return (up + F.pixel_shuffle(self.tail(self.body(self.head(x))), 2)).clamp(-1, 1)


def load(path: str | Path):
    blob = torch.load(path, map_location="cpu", weights_only=True)
    net = Upscaler(**blob["args"])
    net.load_state_dict(blob["model"])
    return net.eval()


_LOADED: dict = {}


def enlarge(frames: torch.Tensor) -> torch.Tensor:
    """[n, 3, H, W] -> twice the size through the published upscaler (SHAM_UPSCALER = its file); unchanged when there is none."""
    path = os.environ.get("SHAM_UPSCALER", "").strip()
    if not path or not os.path.isfile(path):
        return frames
    if path not in _LOADED:
        _LOADED[path] = load(path)
    with torch.no_grad():
        return torch.cat([_LOADED[path](f.unsqueeze(0).float()) for f in frames])


def _crops(pictures: list, n: int, side: int, rng: random.Random) -> torch.Tensor:
    out = []
    for _ in range(n):
        p = pictures[rng.randrange(len(pictures))]
        y, x = rng.randrange(p.shape[1] - side + 1), rng.randrange(p.shape[2] - side + 1)
        out.append(p[:, y:y + side, x:x + side])
    return torch.stack(out).float() / 127.5 - 1.0


def _pictures(manifest: str, side: int, limit: int = 3000) -> list:
    from PIL import Image
    root = Path(manifest).parent
    out = []
    for line in open(manifest, encoding="utf-8"):
        try:
            im = Image.open(root / json.loads(line)["image"]).convert("RGB")
        except (OSError, ValueError, KeyError):
            continue
        if min(im.size) < side:
            continue
        out.append(torch.frombuffer(bytearray(im.tobytes()), dtype=torch.uint8).view(im.height, im.width, 3).permute(2, 0, 1).clone())
        if len(out) >= limit:
            break
    return out


def train(tokenizer, pictures: list, minutes: float, work: Path, saved: Path | None = None, side: int = 128, max_steps: int | None = None, batch: int = 8) -> dict:
    """The input is what the tokenizer gives back for the half-size picture; the target is the picture."""
    if len(pictures) < 8:
        return {"why": "no pictures large enough"}
    blob = torch.load(saved, map_location="cpu", weights_only=True) if saved and saved.exists() else None
    net = Upscaler(**(blob["args"] if blob else {}))
    step = 0
    if blob:
        net.load_state_dict(blob["model"])
        step = int(blob["step"])
    tokenizer.eval()

    def pair(hi):
        with torch.no_grad():
            lo = F.interpolate(hi, scale_factor=0.5, mode="area")
            return tokenizer.decode(tokenizer.encode(lo)).clamp(-1, 1), hi

    rng = random.Random(step)
    held = [pair(_crops([p], 1, side, random.Random(i))) for i, p in enumerate(pictures[::20][:100])]
    used = [p for i, p in enumerate(pictures) if i % 20]

    def db(mine: bool) -> float:
        values = []
        with torch.no_grad():
            for low, hi in held:
                y = net(low) if mine else F.interpolate(low, scale_factor=2, mode="bicubic", align_corners=False).clamp(-1, 1)
                values.append(float(10 * torch.log10(4.0 / ((y - hi) ** 2).mean().clamp_min(1e-9))))
        return round(sum(values) / len(values), 3)

    opt = torch.optim.AdamW(net.parameters(), lr=2e-4, betas=(0.9, 0.95), weight_decay=0.01)
    before, enlarged = db(True), db(False)
    t0, start = time.time(), step
    net.train()
    while time.time() < t0 + minutes * 60 and (max_steps is None or step - start < max_steps):
        low, hi = pair(_crops(used, batch, side, rng))
        out = net(low)
        loss = F.l1_loss(out, hi) + F.l1_loss(out.diff(dim=-1), hi.diff(dim=-1)) + F.l1_loss(out.diff(dim=-2), hi.diff(dim=-2))
        opt.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
        opt.step()
        step += 1
    net.eval()
    after = db(True)
    result = {"step": step, "before": before, "after": after, "enlarged": enlarged, "published": False}
    if after > max(enlarged + 0.1, before):                   # better than enlarging, and never worse than the last one
        work.mkdir(parents=True, exist_ok=True)
        torch.save({"model": net.state_dict(), "args": net.args, "step": step}, work / FILE)
        result["published"] = True
    return result


def run(minutes: float) -> dict:
    """The decoder-refine workflow's third job: fetch the tokenizer and pictures, train, publish if better."""
    import tempfile

    from sham_decoder_refine import BASE, FILE as TOKENIZER_FILE, _load
    from sham_inputs import fetch_dataset, publish_dataset
    from sham_media_shards import with_factory
    work = Path(tempfile.mkdtemp(prefix="sham_upscaler_"))
    base, last = fetch_dataset(BASE), fetch_dataset(DATASET)
    found = sorted(Path(base).rglob(TOKENIZER_FILE["image"])) if base else []
    if not found:
        return {"why": "no image tokenizer"}
    tokenizer, _step = _load("image", found[0])
    manifest = with_factory("image", None, str(work), k=2, limit=4000, seed=int(time.time()) // 3600)
    if not manifest:
        return {"why": "no pictures"}
    saved = sorted(Path(last).rglob(FILE)) if last else []
    out = train(tokenizer, _pictures(manifest, 128), minutes, work / "upload", saved[0] if saved else None)
    if out.get("published"):
        out["published"] = bool(publish_dataset(work / "upload", DATASET, f"upscaler: {out['enlarged']} dB enlarged -> {out['after']} dB"))
    return out


def image_bytes(frame: torch.Tensor) -> bytes:
    from PIL import Image
    t = ((frame.clamp(-1, 1) + 1) * 127.5).byte().permute(1, 2, 0).contiguous()
    buf = io.BytesIO()
    Image.frombytes("RGB", (t.shape[1], t.shape[0]), bytes(t.flatten().tolist())).save(buf, "PNG")
    return buf.getvalue()
