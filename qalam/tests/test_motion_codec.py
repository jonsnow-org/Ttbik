import json
import sys
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))

import audio_codec as A
import image_codec as I
import motion_codec as T
from qalam.config import small_config
from qalam.motion_codec import CODES, STRIDE, MotionCodec


def test_it_meets_the_frozen_contract():
    cfg = small_config()
    assert (STRIDE, CODES) == (cfg.video_stride, cfg.motion_codes)
    codec = MotionCodec(width=8)
    clip = torch.rand(1, 4, 3, 32, 48) * 2 - 1
    codes = codec.encode(clip)
    assert tuple(codes.shape) == (1, 2, 3) and int(codes.max()) < CODES
    out = codec.decode(clip[:, 0], codes)
    assert out.shape == clip.shape and torch.equal(out[:, 0], clip[:, 0])
    assert torch.allclose(out[:, 1], clip[:, 0])          # untrained it says «nothing moved»


def test_it_learns_movement_better_than_repeating_the_first_frame(tmp_path):
    clips = []
    for i in range(60):
        base = torch.zeros(3, 32, 32, dtype=torch.uint8)
        base[:, 8:24, 2:10] = 255
        clips.append((f"film{i}", torch.stack([torch.roll(base, shifts=5 * k, dims=2) for k in range(4)])))
    assert any(T.held_out(n) for n, _ in clips)
    torch.manual_seed(0)
    got = T.train(tmp_path, hours=1, clips=clips, max_steps=60, batch=4, width=16, device="cpu", log=lambda *a: None)
    assert got["after"]["psnr_db"] > got["after"]["repeating_first_frame_db"] + 1
    used = [json.loads(x)["film"] for x in (tmp_path / "films.jsonl").read_text().splitlines()]
    assert used and not any(T.held_out(n) for n in used)


def test_the_bigger_sources_are_read_in_changing_stretches():
    import random

    rows = "ImageID,Subset,License,Author\n"
    body = "cut\n" + "".join(f"p{i},train,https://creativecommons.org/licenses/by/2.0/,a\n" for i in range(5)) + "cut"
    got = I.train_slice(random.Random(1), size=100, get=lambda a, b: rows if a == 0 else body)
    assert [r["id"] for r in got] == [f"p{i}" for i in range(5)]
    assert sum(n for _, n in A.TRAIN_SETS) > 250_000


def test_the_language_model_can_read_the_motion_codes():
    from qalam.media import motion_layout, parse_motion

    cfg = small_config()
    codes = torch.randint(0, CODES, (2, 3, 4))
    layout = motion_layout(cfg, codes)
    assert torch.equal(parse_motion(cfg, layout.ids), codes) and len(layout.ids) == len(layout.grid)
    assert int(layout.ids.max()) < cfg.vocab_size
