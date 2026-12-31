"""Train Qalam's own audio codec (src/qalam/audio_codec.py), resumable, on whatever the session has.

Data: LibriSpeech (public-domain books read aloud; the corpus is CC BY 4.0), from openslr.org: `train-clean-100` to learn, `dev-clean` (other speakers) held out and never
trained on. 16 kHz recordings brought to 24 kHz, so the codec learns speech; music and other sounds need their own sources later. Each session appends one line to
ledger.jsonl: held-out SI-SDR (dB) and how many codes of each book the held-out audio uses.

  python qalam/train/audio_codec.py --state DIR --hours 8
"""
from __future__ import annotations

import argparse
import io
import json
import os
import random
import sys
import tarfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from qalam.audio_codec import HOP, RATE, AudioCodec, si_sdr  # noqa: E402

_SLR = "https://www.openslr.org/resources/12/"
TRAIN_SETS = ((_SLR + "train-clean-100.tar.gz", 28539), (_SLR + "train-clean-360.tar.gz", 104014), (_SLR + "train-other-500.tar.gz", 148688))   # ~1000 hours in all
SOURCES = {"held": _SLR + "dev-clean.tar.gz"}
LICENSE = "CC BY 4.0 (LibriSpeech, V. Panayotov et al.)"
CLIP = HOP * 25          # one second


def resample(x: torch.Tensor, rate: int) -> torch.Tensor:
    if rate == RATE:
        return x
    return torch.nn.functional.interpolate(x.view(1, 1, -1), size=int(round(x.numel() * RATE / rate)), mode="linear", align_corners=False).view(-1)


def _open(url: str, tries: int = 6):
    """The archive's host answers 503 now and then (a whole session died on it, 2026-12-31): wait and ask again."""
    for i in range(tries):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "qalam-codec"}), timeout=120)
        except (urllib.error.URLError, TimeoutError):
            if i == tries - 1:
                raise
            time.sleep(30 * (i + 1))


def read_tar(url: str, folder: Path, limit: int, log=print, skip: int = 0) -> list[torch.Tensor]:
    """Up to `limit` recordings of the archive as 24 kHz float tensors (streamed: nothing but the picked files is kept)."""
    import soundfile as sf
    out: list[torch.Tensor] = []
    with _open(url) as r, tarfile.open(fileobj=r, mode="r|gz") as tar:
        for member in tar:
            if not member.name.endswith(".flac"):
                continue
            if skip > 0:
                skip -= 1
                continue
            # the archive is read as a stream, which cannot seek; the decoder needs to (2026-12-31: every audio session died here), so the one file is held in memory
            data, rate = sf.read(io.BytesIO(tar.extractfile(member).read()), dtype="float32")
            x = resample(torch.from_numpy(data), rate)
            if x.numel() >= CLIP:
                out.append((x * 32767).clamp(-32768, 32767).to(torch.int16))
            if len(out) >= limit:
                break
    log(f"{len(out):,} recordings from {url.rsplit('/', 1)[1]}")
    return out


def clips(audio: list[torch.Tensor], n: int, rng: random.Random) -> torch.Tensor:
    out = []
    for _ in range(n):
        a = audio[rng.randrange(len(audio))]
        s = rng.randrange(a.numel() - CLIP + 1)
        out.append(a[s:s + CLIP])
    return torch.stack(out).float() / 32768.0


@torch.no_grad()
def measure(codec: AudioCodec, held: list[torch.Tensor], device: str) -> dict:
    was = codec.training
    codec.eval()
    db, used = [], [set() for _ in range(codec.args["books"])]
    for a in held:
        n = min(a.numel() // HOP, 100) * HOP
        x = (a[:n].float() / 32768.0).unsqueeze(0).to(device)
        codes = codec.encode(x)
        db.append(si_sdr(codec.decode(codes)[0].cpu(), x[0].cpu()))
        for k in range(codes.shape[-1]):
            used[k].update(codes[..., k].flatten().tolist())
    codec.train(was)
    return {"si_sdr_db": round(sum(db) / len(db), 3), "codes_used": [len(u) for u in used], "held": len(held)}


def save(state: Path, codec: AudioCodec, opt, step: int) -> None:
    tmp = state / "codec.tmp"
    torch.save({"model": codec.state_dict(), "args": codec.args, "opt": opt.state_dict(), "step": step}, tmp)
    os.replace(tmp, state / "codec.pt")


def train(state: Path, hours: float, audio: list | None = None, held: list | None = None, max_steps: int | None = None, pool: int = 15000, batch: int = 0,
          width: int = 24, device: str | None = None, log=print) -> dict:
    state.mkdir(parents=True, exist_ok=True)
    device = device or ("cuda" if torch.cuda.is_available() else "cpu")
    batch = batch or (32 if device == "cuda" else 8)
    saved = torch.load(state / "codec.pt", map_location=device, weights_only=True) if (state / "codec.pt").exists() else None
    codec = AudioCodec(**(saved["args"] if saved else {"width": width})).to(device)
    opt = torch.optim.AdamW(codec.parameters(), lr=3e-4, betas=(0.8, 0.99), weight_decay=0.01)
    step = 0
    if saved:
        codec.load_state_dict(saved["model"])
        opt.load_state_dict(saved["opt"])
        step = int(saved["step"])
    t0 = time.time()
    rng = random.Random(step)
    if audio is None:
        held = read_tar(SOURCES["held"], state, 100, log)
        url, size = TRAIN_SETS[rng.randrange(len(TRAIN_SETS))]          # another archive and another stretch of it each session
        audio = read_tar(url, state, pool, log, skip=rng.randrange(max(1, min(size - pool, 40_000))))          # a skipped recording is still downloaded: bounded
    if not audio or not held:
        raise RuntimeError("no audio to train on or to measure")
    before = measure(codec, held, device)
    start, deadline, last_save = step, t0 + hours * 3600, time.time()
    codec.train()
    while time.time() < deadline and (max_steps is None or step - start < max_steps):
        _, info = codec(clips(audio, batch, rng).to(device))
        opt.zero_grad(set_to_none=True)
        info["loss"].backward()
        torch.nn.utils.clip_grad_norm_(codec.parameters(), 1.0)
        opt.step()
        step += 1
        if step % 50 == 0:
            codec.revive(info["asked"])
        if step % 200 == 0:
            log(f"step {step:,} | loss {float(info['loss']):.4f}")
        if time.time() - last_save > 1200:
            save(state, codec, opt, step)
            last_save = time.time()
    save(state, codec, opt, step)
    entry = {"step": step, "trained_steps": step - start, "device": device, "license": LICENSE, "before": before, "after": measure(codec, held, device)}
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
