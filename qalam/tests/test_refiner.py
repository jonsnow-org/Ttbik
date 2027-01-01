"""The refiner starts as a plain enlargement, is used only once it beats one, and a video asked in words is a drawn picture followed by a call for movement."""
import sys
from pathlib import Path

import torch
import torch.nn.functional as F

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))

import refiner_codec
from qalam import make_media
from qalam.config import small_config
from qalam.image_codec import ImageCodec
from qalam.media import image_layout
from qalam.refiner import Refiner


def test_it_starts_as_the_enlargement_and_training_writes_what_it_measured(tmp_path):
    x = torch.rand(1, 3, 32, 48) * 2 - 1
    assert torch.allclose(Refiner()(x), F.interpolate(x, scale_factor=2, mode="bicubic", align_corners=False).clamp(-1, 1), atol=1e-5)
    pictures = [torch.randint(0, 255, (3, 200, 220), dtype=torch.uint8) for _ in range(10)]
    assert not refiner_codec.better(tmp_path)
    line = refiner_codec.train(tmp_path, 1.0, codec=ImageCodec().eval(), pictures=pictures, max_steps=2, batch=2, log=lambda *_: None)
    assert line["after"]["held"] >= 1 and (tmp_path / "codec.pt").exists() and "enlarged_db" in line["after"]


def test_a_drawn_picture_followed_by_motion_begin_is_a_video_request():
    cfg = small_config()
    picture = image_layout(cfg, torch.zeros(8, 8, dtype=torch.long)).ids.tolist()
    assert make_media.segment(cfg, picture) == ("image", picture)
    assert make_media.segment(cfg, picture + [cfg.special_id("MOT_BEGIN"), cfg.special_id("EOS")]) == ("clip", picture)
    name, data = make_media.render(cfg, "image", picture, {"image": ImageCodec().eval()}.__getitem__, refiner=Refiner().eval())
    import io

    from PIL import Image
    assert name == "qalam.png" and Image.open(io.BytesIO(data)).size == (256, 256)
