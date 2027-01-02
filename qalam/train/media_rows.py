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


# (rows, columns) of codes and the word that asks for it: one codec, several sizes and shapes (a code is 16x16 pixels)
SHAPES = ((8, 8, "مربعة", "square"), (8, 12, "أفقية", "wide"), (12, 8, "عمودية", "tall"), (16, 16, "كبيرة", "large"))


def shaped_rows(cfg, encode, eye, captions: dict, images: list, limit: int) -> dict:
    """{"train", "held"}: "draw a wide picture: ..." -> that many codes, from the same picture cropped (never squashed) to the shape. `images` = [(row, uint8 [3,H,W])]."""
    out: dict = {"train": [], "held": []}
    for n, (row, t) in enumerate(images):
        h, w, ar, en = SHAPES[n % len(SHAPES)]
        tall, wide = t.shape[1], t.shape[2]
        if tall < h * 16 or wide < w * 16:
            continue
        top, left = (tall - h * 16) // 2, (wide - w * 16) // 2
        codes = eye.encode(t[:, top:top + h * 16, left:left + w * 16].float().unsqueeze(0) / 127.5 - 1.0)[0]
        asked = f"ارسم صورة {ar}: " if n % 2 == 0 else f"Draw a {en} picture: "
        answer = image_layout(cfg, codes).ids.tolist()
        if n % 5 == 4:                                   # a video asked in words: draw the first picture, then call for the movement
            asked, answer = ("اصنع فيديو: " if n % 2 == 0 else "Make a video: "), answer + [cfg.special_id("MOT_BEGIN")]
        ex = _example(cfg, encode, encode(asked + captions[row["id"]]), answer)
        if len(ex[0]) <= limit:
            out["held" if held(row["id"]) else "train"].append(ex)
    return out


def large_pictures(captions: dict, n: int, seed: int) -> list:
    """The same pictures fetched with a short side of 256, so the larger shape is not an enlargement."""
    from image_codec import IMAGE, _get, to_tensor
    ids = list(captions)
    random.Random(seed).shuffle(ids)
    out = []
    for i in ids[:n]:
        try:
            t = to_tensor(_get(IMAGE.format(subset="train", id=i)), 256)
        except Exception:  # noqa: BLE001 - one picture is skipped
            continue
        if t is not None:
            out.append(({"id": i}, t))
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
    """{"train", "held"}: the first picture of a clip, then how it moves, one temporal step per four frames (consecutive steps share their boundary frame).
    `clips` = [(film, uint8 [1 + 3k, 3, H, W])]; the frame keeps its own shape (sides cut to multiples of 16)."""
    out: dict = {"train": [], "held": []}
    made: list = []                                         # (film, row): split after every clip is made
    for i, (film, clip) in enumerate(clips):
        h, w = clip.shape[2] // 16 * 16, min(clip.shape[3] // 16 * 16, 160)
        h = min(h, 128)
        steps = (clip.shape[0] - 1) // 3
        if h < 96 or w < 96 or steps < 1:
            continue
        x = clip[:, :, (clip.shape[2] - h) // 2:(clip.shape[2] - h) // 2 + h, (clip.shape[3] - w) // 2:(clip.shape[3] - w) // 2 + w].float() / 127.5 - 1.0
        first = image_layout(cfg, eye.encode(x[:1])[0]).ids.tolist()
        for take in range(steps, 0, -1):                    # as many steps as fit the window
            codes = torch.cat([mover.encode(x[3 * k:3 * k + 4].unsqueeze(0)) for k in range(take)])
            row = _example(cfg, encode, first + encode(MOVE[i % 2]), motion_layout(cfg, codes).ids.tolist())
            if len(row[0]) <= limit:
                made.append((film, row))
                break
    films = [f for f, _row in made]
    keep = {f for f in films if held(f)}
    # a session reads only a couple of films, so usually none fell to the measuring side and motion was never measured (2027-01-02: «120 rows, 0 held out»)
    if not keep and len(set(films)) > 1:
        keep = {films[-1]}
    if len(set(films)) == 1 or keep == set(films):
        cut = max(1, len(made) // 10) if len(made) > 1 else 0          # one film: its last clips are kept out of training
        out["train"] = [r for _f, r in made[:len(made) - cut]]
        out["held"] = [r for _f, r in made[len(made) - cut:]]
    else:
        for film, row in made:
            out["held" if film in keep else "train"].append(row)
    return out


def long_clips(path: str, rng: random.Random, steps: int = 4, limit: int = 40) -> list[torch.Tensor]:
    """Runs of 1 + 3*steps frames (about 10 a second) from random places of one film, in the film's own shape (short side 128, long side at most 160)."""
    import cv2
    from motion_codec import GAP, SIDE
    cap = cv2.VideoCapture(path)
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    want = 1 + 3 * steps
    out: list[torch.Tensor] = []
    room = max(total - want * GAP, 0)
    for start in sorted(rng.sample(range(room), min(limit, room))):
        cap.set(cv2.CAP_PROP_POS_FRAMES, start)
        frames = []
        for k in range(want * GAP):
            ok, frame = cap.read()
            if not ok:
                break
            if k % GAP == 0:
                scale = SIDE / min(frame.shape[:2])
                frame = cv2.resize(frame, (max(SIDE, round(frame.shape[1] * scale)), max(SIDE, round(frame.shape[0] * scale))))
                h, w = min(frame.shape[0] // 16 * 16, 160), min(frame.shape[1] // 16 * 16, 160)
                top, left = (frame.shape[0] - h) // 2, (frame.shape[1] - w) // 2
                frames.append(torch.from_numpy(frame[top:top + h, left:left + w, ::-1].copy()).permute(2, 0, 1))
        if len(frames) == want:
            out.append(torch.stack(frames))
    cap.release()
    return out


def films_clips(seed: int, count: int = 2, seconds: int = 600) -> list:
    import tempfile

    import motion_codec
    rng = random.Random(seed)
    out: list = []
    deadline = time.time() + seconds
    for name in motion_codec.films(rng, count):
        if time.time() > deadline:
            break
        try:
            url = motion_codec.film_file(name)
            if not url:
                continue
            with tempfile.NamedTemporaryFile(suffix=".mp4") as f:
                with motion_codec._get(url, 600) as r:
                    while chunk := r.read(1 << 20):
                        f.write(chunk)
                f.flush()
                out += [(name, c) for c in long_clips(f.name, rng)]
        except Exception:  # noqa: BLE001 - one film is skipped
            continue
    return out
