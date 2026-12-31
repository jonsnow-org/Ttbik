"""Qalam's vision rows: a picture is read as its own codec's codes, and only from a codec good enough to be pinned."""
import json
import sys
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))
from vision_data import PINNED, caption_slice, pinned_codec, short_caption, vision_rows  # noqa: E402

from qalam.config import small_config  # noqa: E402
from qalam.image_codec import ImageCodec  # noqa: E402


def test_the_codec_is_pinned_only_when_good_and_then_never_replaced(tmp_path):
    src, state = tmp_path / "src", tmp_path / "state"
    src.mkdir()
    assert pinned_codec(state, src)[0] is None
    codec = ImageCodec(width=8, dim=4, codes=16)
    torch.save({"model": codec.state_dict(), "args": codec.args}, src / "codec.pt")
    (src / "ledger.jsonl").write_text(json.dumps({"psnr_db": 9.0, "codes_used": 2000}) + "\n")
    assert pinned_codec(state, src)[0] is None and not (state / PINNED).exists()
    (src / "ledger.jsonl").write_text(json.dumps({"step": 1, "before": {"psnr_db": 9.5}, "after": {"psnr_db": 22.0, "codes_used": 2000}}) + "\n")
    assert pinned_codec(state, src)[0] is not None
    first = (state / PINNED).read_bytes()
    torch.save({"model": ImageCodec(width=8, dim=4, codes=16).state_dict(), "args": codec.args}, src / "codec.pt")
    assert pinned_codec(state, src)[0] is not None and (state / PINNED).read_bytes() == first


def test_a_picture_row_holds_its_codes_and_learns_only_the_answer():
    cfg = small_config()
    codec = ImageCodec(width=8, dim=4, codes=16)
    images = [({"id": f"p{i}"}, torch.randint(0, 255, (3, 176, 200), dtype=torch.uint8)) for i in range(60)]
    train, held = vision_rows(cfg, lambda t: list(t.encode())[:5], codec, captions={f"p{i}": "A cat sits." for i in range(60)}, images=images)
    assert train and len(train) + len(held) == 60
    ids, mask = train[0]
    assert ids[0] == cfg.special_id("USER") and ids[1] == cfg.special_id("IMG_BEGIN") and ids.count(cfg.special_id("ROW_END")) == 8
    assert sum(mask) == 6 and mask[-1] == 1 and mask[0] == 0


def test_captions_are_whole_sentences_and_broken_lines_are_skipped():
    assert short_caption("One thing. " + "x" * 300) == "One thing."
    text = 'cut\n{"image_id": "a", "caption": "A dog. It runs."}\nnot json\ncut'
    assert caption_slice(__import__("random").Random(0), get=lambda a, b: text) == {"a": "A dog. It runs."}


def test_a_memorised_path_does_not_veto_a_round_but_a_real_loss_does():
    import os
    import tempfile
    os.environ.setdefault("QALAM_STATE", tempfile.mkdtemp())
    from selfimprove import grown

    assert grown({"agent": 0.079, "tools": 0.849}, {"agent": 0.085, "tools": 0.379}) == []
    assert grown({"agent": 0.079, "ar": 4.5}, {"agent": 0.30, "ar": 4.9}) == ["agent", "ar"]
    assert grown({"ar": 4.5}, {"ar": float("nan")}) == ["ar"]


def test_a_taught_picture_and_sound_become_examples_in_the_owners_words():
    import base64
    import io
    import shutil as sh

    from PIL import Image
    from vision_data import taught_rows

    from qalam.audio_codec import AudioCodec
    cfg = small_config()
    buf = io.BytesIO()
    Image.new("RGB", (240, 200), (200, 30, 30)).save(buf, "PNG")
    lessons = [{"kind": "image", "b64": base64.b64encode(buf.getvalue()).decode(), "caption": "مربع أحمر"}]
    rows = taught_rows(cfg, lambda t: list(t.encode())[:40], lessons, image_codec=ImageCodec(width=8, dim=4, codes=16))
    assert len(rows) == 8 and rows[0][0][1] == cfg.special_id("IMG_BEGIN") and rows[0][1][-1] == 1
    assert taught_rows(cfg, lambda t: [1], lessons) == []                      # no codec yet: kept for later
    if sh.which("ffmpeg"):
        import wave
        w = io.BytesIO()
        with wave.open(w, "wb") as f:
            f.setnchannels(1), f.setsampwidth(2), f.setframerate(24000)
            f.writeframes(bytes(24000 * 2))
        sound = [{"kind": "audio", "b64": base64.b64encode(w.getvalue()).decode(), "caption": "صمت تام"}]
        ear = AudioCodec(width=8, codes=16) if "width" in AudioCodec.__init__.__code__.co_varnames else AudioCodec()
        assert len(taught_rows(cfg, lambda t: list(t.encode())[:40], sound, audio_codec=ear)) == 8
