"""Qalam's eyes in training: a picture becomes image codes (Qalam's own codec), and the model learns to say what the codes show.

The codec keeps training, and a code's meaning moves with it, so the language model reads a PINNED copy: the first codec that is good enough (MIN_PSNR, MIN_CODES) is copied to
`image_codec_pinned.pt` in the round's state and never replaced. Pictures and words: Open Images (CC BY 2.0 pictures) with Localized Narratives (CC BY 4.0 captions).
Until a codec passes, a round runs without vision rows and says why."""
from __future__ import annotations

import json
import os
import random
import shutil
import sys
import urllib.request
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from image_codec import fetch_images, held_out  # noqa: E402
from qalam.image_codec import PATCH, ImageCodec  # noqa: E402
from qalam.media import image_layout  # noqa: E402

PINNED = "image_codec_pinned.pt"
MIN_PSNR = float(os.environ.get("QALAM_VISION_MIN_PSNR", "20"))
MIN_CODES = int(os.environ.get("QALAM_VISION_MIN_CODES", "1000"))
SIDE = 128                                                            # 8 x 8 codes: a picture is 74 tokens, it fits the training window
SHARDS = 10
CAPTIONS = "https://storage.googleapis.com/localized-narratives/annotations/open_images_train_v6_localized_narratives-{:05d}-of-00010.jsonl"
ASK = ("ماذا في هذه الصورة؟", "صف هذه الصورة.", "What is in this picture?", "Describe this image.")


def pinned_codec(state: Path, source: Path | None) -> tuple[ImageCodec | None, str]:
    """(codec, why). `source` = the codec training's own folder (codec.pt + ledger.jsonl)."""
    pin = state / PINNED
    if not pin.exists():
        if not source or not (source / "codec.pt").exists() or not (source / "ledger.jsonl").exists():
            return None, "no trained image codec yet"
        lines = (source / "ledger.jsonl").read_text(encoding="utf-8").strip().splitlines()
        last = json.loads(lines[-1]) if lines else {}
        last = last.get("after", last)                    # a session's line keeps its measurements under "after" (train/image_codec.py)
        if float(last.get("psnr_db", 0)) < MIN_PSNR or int(last.get("codes_used", 0)) < MIN_CODES:
            return None, f"codec not good enough yet (psnr {last.get('psnr_db')} dB, {last.get('codes_used')} codes)"
        state.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / "codec.pt", pin)
    blob = torch.load(pin, map_location="cpu", weights_only=True)
    codec = ImageCodec(**blob["args"])
    codec.load_state_dict(blob["model"])
    codec.eval()
    return codec, "pinned codec"


def short_caption(text: str, limit: int = 220) -> str:
    """Whole sentences up to `limit` characters (narratives run long; the window is short)."""
    out = ""
    for s in str(text).replace("\n", " ").split(". "):
        s = s.strip().rstrip(".")
        if not s or len(out) + len(s) + 2 > limit:
            break
        out = f"{out} {s}.".strip()
    return out


def caption_slice(rng: random.Random, size: int = 40_000_000, get=None) -> dict[str, str]:
    """{image id: caption} from a random stretch of one shard of the narratives."""
    url = CAPTIONS.format(rng.randrange(SHARDS))
    start = rng.randrange(0, 60_000_000)

    def ranged(a: int, b: int) -> str:
        req = urllib.request.Request(url, headers={"User-Agent": "qalam-vision", "Range": f"bytes={a}-{b}"})
        with urllib.request.urlopen(req, timeout=300) as r:
            return r.read().decode("utf-8", "replace")
    out: dict[str, str] = {}
    for line in (get or ranged)(start, start + size).split("\n")[1:-1]:
        try:
            row = json.loads(line)
            cap = short_caption(row["caption"])
        except (ValueError, KeyError, TypeError):
            continue
        if cap:
            out[str(row["image_id"])] = cap
    return out


def vision_example(cfg, encode, codes: torch.Tensor, question: str, answer: str) -> tuple[list[int], list[int]]:
    """USER <picture codes> question ASSISTANT answer EOS; the loss is on the answer."""
    head = [cfg.special_id("USER")] + image_layout(cfg, codes).ids.tolist() + encode(question) + [cfg.special_id("ASSISTANT")]
    tail = encode(answer) + [cfg.special_id("EOS")]
    return head + tail, [0] * len(head) + [1] * len(tail)


AUDIO_PINNED = "audio_codec_pinned.pt"
MIN_SISDR = float(os.environ.get("QALAM_HEARING_MIN_SISDR", "3"))


def pinned_audio(state: Path, source: Path | None):
    """(codec, why): the audio codec's pinned copy, on the same terms as the picture one (good enough first, then never replaced)."""
    from qalam.audio_codec import AudioCodec  # noqa: PLC0415
    pin = state / AUDIO_PINNED
    if not pin.exists():
        if not source or not (source / "codec.pt").exists() or not (source / "ledger.jsonl").exists():
            return None, "no trained audio codec yet"
        lines = (source / "ledger.jsonl").read_text(encoding="utf-8").strip().splitlines()
        last = json.loads(lines[-1]) if lines else {}
        last = last.get("after", last)
        if float(last.get("si_sdr_db", -99)) < MIN_SISDR:
            return None, f"audio codec not good enough yet (SI-SDR {last.get('si_sdr_db')} dB)"
        state.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / "codec.pt", pin)
    blob = torch.load(pin, map_location="cpu", weights_only=True)
    codec = AudioCodec(**blob["args"])
    codec.load_state_dict(blob["model"])
    codec.eval()
    return codec, "pinned codec"


def _sound(data: bytes) -> torch.Tensor | None:
    """Any recording -> mono float at the codec's rate, at most 4 seconds (ffmpeg)."""
    import subprocess  # noqa: PLC0415
    from qalam.audio_codec import HOP, RATE  # noqa: PLC0415
    done = subprocess.run(["ffmpeg", "-v", "error", "-i", "pipe:0", "-t", "4", "-ac", "1", "-ar", str(RATE), "-f", "s16le", "pipe:1"], input=data, capture_output=True)
    n = len(done.stdout) // 2 // HOP * HOP
    if done.returncode or n < HOP:
        return None
    return torch.frombuffer(bytearray(done.stdout[: n * 2]), dtype=torch.int16).float() / 32768.0


def taught_rows(cfg, encode, lessons: list, image_codec=None, audio_codec=None, repeat: int = 8) -> list:
    """Examples from the owner's own lessons: the codes, a question, and the owner's words as the answer. A kind whose codec is not ready is left for later."""
    import base64  # noqa: PLC0415
    from image_codec import to_tensor  # noqa: PLC0415
    from qalam.media import audio_layout  # noqa: PLC0415
    out = []
    for item in lessons:
        try:
            raw = base64.b64decode(item["b64"])
            if item["kind"] == "image" and image_codec is not None:
                t = to_tensor(raw)
                y, x = (t.shape[1] - SIDE) // 2, (t.shape[2] - SIDE) // 2
                codes = image_codec.encode(t[:, y:y + SIDE, x:x + SIDE].float().unsqueeze(0) / 127.5 - 1.0)[0]
                out += [vision_example(cfg, encode, codes, ASK[i % len(ASK)], item["caption"]) for i in range(repeat)]
            elif item["kind"] == "audio" and audio_codec is not None:
                wave = _sound(raw)
                if wave is None:
                    continue
                codes = audio_codec.encode(wave.unsqueeze(0))[0]
                head = [cfg.special_id("USER")] + audio_layout(cfg, codes).ids.tolist() + encode("ماذا تسمع؟") + [cfg.special_id("ASSISTANT")]
                tail = encode(item["caption"]) + [cfg.special_id("EOS")]
                out += [(head + tail, [0] * len(head) + [1] * len(tail))] * repeat
        except Exception:  # noqa: BLE001 - one broken lesson is skipped
            continue
    return out


def vision_rows(cfg, encode, codec: ImageCodec, n: int = 1500, seed: int = 0, captions: dict | None = None, images=None) -> tuple[list, list]:
    """(training examples, held-out examples). Which pictures are held out is decided by their id, the same every round."""
    rng = random.Random(seed)
    captions = caption_slice(rng) if captions is None else captions
    ids = list(captions)
    rng.shuffle(ids)
    images = fetch_images([{"id": i, "subset": "train"} for i in ids[:n]]) if images is None else images
    train, held = [], []
    for row, t in images:
        h, w = t.shape[1], t.shape[2]
        y, x = (h - SIDE) // 2, (w - SIDE) // 2
        if y < 0 or x < 0:
            continue
        codes = codec.encode(t[:, y:y + SIDE, x:x + SIDE].float().unsqueeze(0) / 127.5 - 1.0)[0]
        assert codes.shape == (SIDE // PATCH, SIDE // PATCH)
        ex = vision_example(cfg, encode, codes, rng.choice(ASK), captions[row["id"]])
        (held if held_out(row["id"]) else train).append(ex)
    return train, held
