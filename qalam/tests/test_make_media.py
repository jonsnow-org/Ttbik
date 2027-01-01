"""What the model writes in media codes comes back as a file, and only for the kinds that are open."""
import base64
import io
import sys
import wave
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "serve"))

import server
from qalam import make_media
from qalam.audio_codec import AudioCodec
from qalam.config import small_config
from qalam.image_codec import ImageCodec
from qalam.media import audio_layout, image_layout


def test_a_picture_and_a_sound_the_model_wrote_become_files():
    cfg = small_config()
    codecs = {"image": ImageCodec().eval(), "audio": AudioCodec().eval()}
    picture = image_layout(cfg, torch.zeros(8, 8, dtype=torch.long)).ids.tolist()
    sound = audio_layout(cfg, torch.zeros(25, 4, dtype=torch.long)).ids.tolist()
    assert make_media.segment(cfg, [5] + picture + [6])[1] == picture and make_media.segment(cfg, picture[:-1]) is None
    name, data = make_media.render(cfg, "image", picture, codecs.__getitem__)
    assert name == "qalam.png" and data[:4] == b"\x89PNG"
    name, data = make_media.render(cfg, "audio", sound, codecs.__getitem__)
    with wave.open(io.BytesIO(data)) as w:
        assert name == "qalam.wav" and w.getnframes() == 25 * 960
    assert make_media.render(cfg, "video", picture, codecs.__getitem__) is None


def test_the_served_model_returns_what_it_drew_only_when_drawing_passed(monkeypatch, tmp_path):
    cfg = small_config()
    sp = cfg.special_id
    picture = image_layout(cfg, torch.zeros(8, 8, dtype=torch.long)).ids.tolist()
    seen = []

    class Batcher:
        def generate(self, ids, n, **kw):
            seen.append((n, sp("IMG_BEGIN") in kw["allowed"]))
            return torch.tensor([picture + [sp("EOS")]])

    class Tok:
        encode = staticmethod(lambda t: list(t.encode())[:40])
        decode = staticmethod(lambda ids: bytes(i for i in ids if i < 256).decode("utf-8", "replace"))

    monkeypatch.setattr(server, "STATE", tmp_path)
    engine = server.Engine()
    engine.codecs = {"image": ImageCodec().eval()}
    monkeypatch.setattr(engine, "_batcher", lambda m: Batcher())
    model = type("M", (), {"cfg": cfg})()
    for opened, expected in ((False, []), (True, ["qalam.png"])):
        engine.exam, engine.side = ({"sha": "a", "draw": {"passed": 6, "total": 6}} if opened else {}), {"sha256": "a"}
        made: list = []
        engine._agent(model, Tok(), [5], 80, 0.0, 0.9, 1, made=made)
        assert [f["name"] for f in made] == expected and seen[-1][1] == opened
    assert base64.b64decode(made[0]["b64"])[:4] == b"\x89PNG"
