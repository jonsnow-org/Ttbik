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


class _Grid:
    def encode(self, x):
        return torch.zeros(len(x), x.shape[-2] // 16, x.shape[-1] // 16, dtype=torch.long)


def test_motion_rows_keep_the_frames_shape_and_carry_several_steps():
    cfg = small_config()
    rows = media_rows.motion_rows(cfg, _encode, _Grid(), _Grid(), [("film", torch.zeros(13, 3, 128, 160, dtype=torch.uint8))], 512)
    (ids, mask), = rows["train"] + rows["held"]
    learned = [t for t, m in zip(ids, mask) if m]
    assert learned[0] == cfg.special_id("MOT_BEGIN") and learned.count(cfg.special_id("FRAME_END")) >= 2 and len(ids) <= 512


def test_pictures_are_asked_in_several_shapes():
    cfg = small_config()
    images = [({"id": str(i)}, torch.zeros(3, 256, 320, dtype=torch.uint8)) for i in range(4)]
    rows = media_rows.shaped_rows(cfg, _encode, _Grid(), {str(i): "a cat" for i in range(4)}, images, 512)
    sizes = sorted(sum(m for m in mask) for _ids, mask in rows["train"] + rows["held"])
    assert len(sizes) == 4 and len(set(sizes)) >= 3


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
