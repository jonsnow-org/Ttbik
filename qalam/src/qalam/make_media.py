"""What the model wrote in media codes, turned into a file by Qalam's own codecs: a picture (PNG), speech (WAV), a moving picture (GIF). The model decides what it makes
(it writes IMG_BEGIN / AUD_BEGIN / MOT_BEGIN itself); this only decodes, and a stream that is not well formed makes no file."""
from __future__ import annotations

import io
import wave

import torch

from .media import parse_audio, parse_image, parse_motion

KINDS = (("image", "IMG_BEGIN", "IMG_END"), ("audio", "AUD_BEGIN", "AUD_END"), ("video", "MOT_BEGIN", "MOT_END"))


def tokens(cfg, kinds) -> frozenset[int]:
    """The ids a served model may write for the kinds that are open."""
    sp = cfg.special_id
    out: set[int] = set()
    if "image" in kinds:
        out |= set(range(cfg.image_base, cfg.audio_base)) | {sp("IMG_BEGIN"), sp("IMG_END"), sp("ROW_END")}
    if "audio" in kinds:
        out |= set(range(cfg.audio_base, cfg.motion_base)) | {sp("AUD_BEGIN"), sp("AUD_END"), sp("PAD")}
    if "video" in kinds:
        out |= set(range(cfg.motion_base, cfg.motion_base + cfg.motion_codes)) | {sp("MOT_BEGIN"), sp("MOT_END"), sp("ROW_END"), sp("FRAME_END")}
    return frozenset(out)


def segment(cfg, written: list[int]) -> tuple[str, list[int]] | None:
    """The first whole media stream in what was written."""
    sp = cfg.special_id
    for kind, begin, end in KINDS:
        b, e = cfg.special_id(begin), cfg.special_id(end)
        if b in written and e in written[written.index(b):]:
            i = written.index(b)
            j = written.index(e, i) + 1
            if kind == "image" and written[j:j + 1] == [sp("MOT_BEGIN")] and sp("MOT_END") not in written[j:]:
                return "clip", written[i:j]          # a video asked in words: it drew the first picture and calls for the movement
            return kind, written[i:j]
    return None


def _png(picture: torch.Tensor):
    from PIL import Image
    t = ((picture.clamp(-1, 1) + 1) * 127.5).round().to(torch.uint8).permute(1, 2, 0)
    return Image.frombytes("RGB", (t.shape[1], t.shape[0]), bytes(t.flatten().tolist()))


FPS = 10                  # the rate the training clips are cut at


def moved(cfg, ids: list[int], codec, first: torch.Tensor) -> list[torch.Tensor]:
    """The frames of one motion stream: each temporal step moves on from the last frame of the one before. first: [3, H, W]."""
    frames = [first]
    for step in parse_motion(cfg, torch.tensor(ids)):
        out = codec("motion").decode(frames[-1].unsqueeze(0), step.unsqueeze(0))[0]
        frames += list(out[1:])
    return frames


def mp4(frames: list[torch.Tensor], fps: int = FPS) -> bytes | None:
    """A real H.264 video file (ffmpeg); None on a machine without it."""
    import shutil
    import subprocess
    import tempfile
    from pathlib import Path
    if not shutil.which("ffmpeg") or not frames:
        return None
    h, w = frames[0].shape[-2], frames[0].shape[-1]
    raw = b"".join(_png(f).tobytes() for f in frames)
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "v.mp4"
        done = subprocess.run(["ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps), "-i", "pipe:0",
                               "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)], input=raw, capture_output=True, timeout=120)
        return out.read_bytes() if done.returncode == 0 and out.exists() else None


def sharpen(frames: list[torch.Tensor], refiner) -> list[torch.Tensor]:
    """Twice the pixels through the refiner, when one has been published."""
    return [refiner(f.unsqueeze(0))[0] for f in frames] if refiner is not None else frames


def render(cfg, kind: str, ids: list[int], codec, first_codes: torch.Tensor | None = None, refiner=None) -> tuple[str, bytes] | None:
    """`codec(name)` -> Qalam's pinned image / audio / motion codec. A video moves a picture: `first_codes` is that picture's code grid."""
    try:
        buf = io.BytesIO()
        with torch.no_grad():
            if kind == "image":
                _png(sharpen([codec("image").decode(parse_image(cfg, torch.tensor(ids)).unsqueeze(0))[0]], refiner)[0]).save(buf, "PNG")
                return "qalam.png", buf.getvalue()
            if kind == "audio":
                books = cfg.audio_books
                frames = (len(ids) - 2) // books - (books - 1)
                sound = codec("audio").decode(parse_audio(cfg, torch.tensor(ids), books, frames).unsqueeze(0))[0]
                with wave.open(buf, "wb") as w:
                    w.setnchannels(1)
                    w.setsampwidth(2)
                    w.setframerate(cfg.audio_sample_rate)
                    w.writeframes(bytes((sound.clamp(-1, 1) * 32767).to(torch.int16).numpy().tobytes()))
                return "qalam.wav", buf.getvalue()
            if first_codes is None:
                return None
            frames = moved(cfg, ids, codec, codec("image").decode(first_codes.unsqueeze(0))[0])
            video = mp4(sharpen(frames, refiner))
            return ("qalam.mp4", video) if video else None
    except (ValueError, IndexError, RuntimeError):
        return None
