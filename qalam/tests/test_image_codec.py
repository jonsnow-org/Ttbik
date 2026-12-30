import json
import sys
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))

import image_codec as T
from qalam.config import small_config
from qalam.image_codec import CODES, PATCH, ImageCodec
from qalam.media import image_layout, parse_image


def test_the_codec_meets_the_frozen_contract_and_feeds_the_language_model():
    cfg = small_config()
    assert (CODES, PATCH) == (cfg.image_codes, cfg.image_patch)
    codec = ImageCodec(width=16)
    codes = codec.encode(torch.rand(1, 3, 48, 80) * 2 - 1)
    assert tuple(codes.shape) == (1, 3, 5) and int(codes.max()) < CODES
    assert codec.decode(codes).shape == (1, 3, 48, 80)
    layout = image_layout(cfg, codes[0])
    assert torch.equal(parse_image(cfg, layout.ids), codes[0])


def _pictures(n=60):
    out = []
    for i in range(n):
        base = torch.tensor([(i * 37) % 255, (i * 91) % 255, (i * 53) % 255], dtype=torch.uint8).view(3, 1, 1)
        out.append(({"id": f"img{i:04d}", "subset": "validation", "license": "x", "author": "a"}, base.expand(3, 176, 192).clone()))
    return out


def test_a_session_learns_saves_resumes_and_never_trains_on_held_out(tmp_path):
    pics = _pictures(120)
    assert any(T.held_out(r["id"]) for r, _ in pics)
    torch.manual_seed(0)
    first = T.train(tmp_path, hours=1, images=pics, max_steps=30, batch=2, width=16, device="cpu", log=lambda *a: None)
    assert first["step"] == 30 and first["after"]["psnr_db"] > first["before"]["psnr_db"]
    second = T.train(tmp_path, hours=1, images=pics, max_steps=2, batch=2, device="cpu", log=lambda *a: None)
    assert second["step"] == 32                                    # it went on from the saved weights
    used = [json.loads(x)["id"] for x in (tmp_path / "pictures.jsonl").read_text().splitlines()]
    assert used and not any(T.held_out(i) for i in used)
    assert len((tmp_path / "ledger.jsonl").read_text().splitlines()) == 2


def test_only_cc_by_rows_are_used():
    text = ("ImageID,Subset,License,Author\n"
            "a,validation,https://creativecommons.org/licenses/by/2.0/,x\n"
            "b,validation,https://creativecommons.org/licenses/by-nc/2.0/,y\n"
            "c,validation,,z\n")
    assert [r["id"] for r in T.licensed_rows(text)] == ["a"]
