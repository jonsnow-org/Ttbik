"""The paths of Qalam's media that no round trained (owner 2027-01-01: training covers everything): DRAWING (a description -> picture codes), HEARING (sound -> words),
SPEAKING (words -> sound) and MOVING A PICTURE (picture -> motion codes). Each starts by itself the round its codec is good enough; until then the round says why.
Data: Open Images words (the round's own pictures, turned around), LibriSpeech (CC BY 4.0, recordings with their transcripts), Prelinger Archives (public domain films)."""
from __future__ import annotations

import io
import json
import os
import random
import shutil
import sys
import tarfile
import time
import zlib
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from qalam.media import audio_layout, image_layout, motion_layout  # noqa: E402

LIBRI = "https://www.openslr.org/resources/12/dev-clean.tar.gz"
MIN_MOTION_GAIN = float(os.environ.get("QALAM_MOTION_MIN_GAIN", "2"))       # dB over repeating the first frame
DRAW = ("ارسم: {}", "Draw: {}")
HEAR = ("ماذا قيل؟", "What is said?")
SAY = ("قل: {}", "Say: {}")
MOVE = ("حرّك هذه الصورة.", "Animate this picture.")


def held(key: str) -> bool:
    return zlib.crc32(key.encode()) % 10 == 0


def _example(cfg, encode, asked: list[int], answer: list[int]) -> tuple[list[int], list[int]]:
    """USER asked ASSISTANT answer EOS; only the answer is trained on."""
    head = [cfg.special_id("USER")] + asked + [cfg.special_id("ASSISTANT")]
    tail = answer + [cfg.special_id("EOS")]
    return head + tail, [0] * len(head) + [1] * len(tail)


def draw_rows(cfg, encode, looked: list) -> list:
    """The vision rows turned around: what was the description is asked for, and the picture's codes are the answer."""
    begin, end, asst = (cfg.special_id(n) for n in ("IMG_BEGIN", "IMG_END", "ASSISTANT"))
    out = []
    for i, (ids, _mask) in enumerate(looked):
        if begin not in ids or end not in ids or asst not in ids:
            continue
        picture = ids[ids.index(begin): ids.index(end) + 1]
        said = ids[ids.index(asst) + 1: -1]
        out.append(_example(cfg, encode, encode(DRAW[i % 2].format("")) + said, picture))
    return out


def pinned_motion(state: Path, source: Path | None):
    """(codec, why): pinned on the same terms as the picture codec - good enough first, then never replaced (a code's meaning must not move under the model)."""
    from qalam.motion_codec import MotionCodec
    pin = state / "motion_codec_pinned.pt"
    if not pin.exists():
        if not source or not (source / "codec.pt").exists() or not (source / "ledger.jsonl").exists():
            return None, "no trained motion codec yet"
        lines = (source / "ledger.jsonl").read_text(encoding="utf-8").strip().splitlines()
        last = json.loads(lines[-1]) if lines else {}
        last = last.get("after", last)
        gain = float(last.get("psnr_db", 0)) - float(last.get("repeating_first_frame_db", 99))
        if gain < MIN_MOTION_GAIN:
            return None, f"motion codec not good enough yet ({gain:+.1f} dB over a still picture)"
        state.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / "codec.pt", pin)
    blob = torch.load(pin, map_location="cpu", weights_only=True)
    codec = MotionCodec(**blob["args"])
    codec.load_state_dict(blob["model"])
    codec.eval()
    return codec, "pinned codec"


def spoken(n: int, seed: int, url: str = LIBRI, opener=None) -> list[tuple[str, bytes, str]]:
    """(id, flac bytes, transcript) of up to `n` short recordings, streamed: nothing else of the archive is kept."""
    from audio_codec import _open
    rng = random.Random(seed)
    words: dict[str, str] = {}
    sounds: dict[str, bytes] = {}
    out: list = []
    taken: set = set()
    with (opener or _open)(url) as r, tarfile.open(fileobj=r, mode="r|gz") as tar:
        for member in tar:
            name = member.name.rsplit("/", 1)[-1]
            if name.endswith(".trans.txt"):
                for line in tar.extractfile(member).read().decode("utf-8").splitlines():
                    key, _, said = line.partition(" ")
                    words[key] = said.strip().lower()
            elif name.endswith(".flac") and member.size < 90_000 and rng.random() < 0.7:         # a small file is a short recording
                sounds[name[:-5]] = tar.extractfile(member).read()
            for key in [k for k in sounds if k in words and k not in taken]:
                out.append((key, sounds.pop(key), words[key]))
                taken.add(key)
            if len(out) >= n:
                break
    return out[:n]


def sound_rows(cfg, encode, codec, items: list, limit: int) -> dict:
    """{"hearing": {"train", "held"}, "speech": {...}} from (id, flac bytes, transcript); a recording longer than the window is left out, never cut from its words."""
    from vision_data import _sound
    out = {"hearing": {"train": [], "held": []}, "speech": {"train": [], "held": []}}
    for i, (key, data, said) in enumerate(items):
        wave = _sound(data)
        if wave is None:
            continue
        codes = audio_layout(cfg, codec.encode(wave.unsqueeze(0))[0]).ids.tolist()
        split = "held" if held(key) else "train"
        for kind, row in (("hearing", _example(cfg, encode, codes + encode(HEAR[i % 2]), encode(said))),
                          ("speech", _example(cfg, encode, encode(SAY[i % 2].format(said)), codes))):
            if len(row[0]) <= limit:
                out[kind][split].append(row)
    return out


def motion_rows(cfg, encode, eye, mover, clips: list, limit: int) -> dict:
    """{"train", "held"}: the first picture of a clip, then how it moves. `clips` = [(film, uint8 [4,3,H,W])]."""
    out: dict = {"train": [], "held": []}
    for i, (film, clip) in enumerate(clips):
        h, w = clip.shape[2], clip.shape[3]
        if h < 128 or w < 128:
            continue
        x = clip[:, :, (h - 128) // 2:(h - 128) // 2 + 128, (w - 128) // 2:(w - 128) // 2 + 128].float() / 127.5 - 1.0
        first = image_layout(cfg, eye.encode(x[:1])[0]).ids.tolist()
        moved = motion_layout(cfg, mover.encode(x.unsqueeze(0))[0].unsqueeze(0)).ids.tolist()
        row = _example(cfg, encode, first + encode(MOVE[i % 2]), moved)
        if len(row[0]) <= limit:
            out["held" if held(film) else "train"].append(row)
    return out


def films_clips(seed: int, count: int = 2, seconds: int = 600) -> list:
    import motion_codec
    return motion_codec.fetch(random.Random(seed), count, time.time() + seconds, log=lambda *_: None)
