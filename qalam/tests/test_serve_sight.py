import base64
import importlib.util
import io
from pathlib import Path

import pytest
import torch
from PIL import Image

from qalam.config import small_config
from qalam.image_codec import ImageCodec

spec = importlib.util.spec_from_file_location("qalam_server", Path(__file__).parents[1] / "serve" / "server.py")
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)


def test_a_picture_becomes_the_codes_training_shows_only_when_sight_is_on(tmp_path, monkeypatch):
    buf = io.BytesIO()
    Image.new("RGB", (640, 480), (30, 120, 30)).save(buf, "JPEG")
    photo = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
    cfg = small_config()
    codec = ImageCodec(width=8, dim=4, codes=16)
    args = {"width": 8, "dim": 4, "codes": 16}
    torch.save({"args": args, "model": codec.state_dict()}, tmp_path / "image_codec_pinned.pt")
    monkeypatch.setattr(server, "STATE", tmp_path)
    monkeypatch.delenv("QALAM_VISION", raising=False)
    with pytest.raises(ValueError, match="does not see"):
        server.Engine().see(cfg, photo)
    monkeypatch.setenv("QALAM_VISION", "1")
    ids = server.Engine().see(cfg, photo)
    assert ids[0] == cfg.special_id("IMG_BEGIN") and len(ids) > 8 * 8
