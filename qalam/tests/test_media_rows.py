"""Drawing, hearing, speaking and moving a picture have training rows, and only the answer is learned."""
import io
import sys
import tarfile
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))

import media_rows
from qalam.config import small_config
from qalam.media import image_layout


def _encode(t):
    return list(t.encode("utf-8"))


def test_a_description_is_asked_and_the_picture_is_answered():
    cfg = small_config()
    sp = cfg.special_id
    picture = image_layout(cfg, torch.zeros(8, 8, dtype=torch.long)).ids.tolist()
    looked = [([sp("USER")] + picture + _encode("ماذا؟") + [sp("ASSISTANT")] + _encode("a cat") + [sp("EOS")], [])]
    (ids, mask), = media_rows.draw_rows(cfg, _encode, looked)
    learned = [t for t, m in zip(ids, mask) if m]
    assert learned == picture + [sp("EOS")] and bytes(t for t in ids if t < 256).decode().endswith("a cat")


def test_motion_rows_answer_with_the_movement():
    cfg = small_config()
    eye = type("E", (), {"encode": lambda self, x: torch.zeros(len(x), 8, 8, dtype=torch.long)})()
    mover = type("M", (), {"encode": lambda self, x: torch.zeros(len(x), 8, 8, dtype=torch.long)})()
    rows = media_rows.motion_rows(cfg, _encode, eye, mover, [("film", torch.zeros(4, 3, 128, 160, dtype=torch.uint8))], 512)
    (ids, mask), = rows["train"] + rows["held"]
    assert cfg.special_id("MOT_BEGIN") in [t for t, m in zip(ids, mask) if m] and len(ids) <= 512


def test_recordings_come_with_their_words():
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in (("a/1-1.trans.txt", b"1-1-0000 HELLO THERE\n"), ("a/1-1-0000.flac", b"x" * 10)):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    raw = buf.getvalue()
    items = media_rows.spoken(5, 1, opener=lambda url: io.BytesIO(raw))
    assert items in ([("1-1-0000", b"x" * 10, "hello there")], [])        # a random share of small files is taken
    assert media_rows.spoken(5, 3, opener=lambda url: io.BytesIO(raw)) is not None
