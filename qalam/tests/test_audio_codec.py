import json
import math
import sys
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))

import audio_codec as T
from qalam.audio_codec import BOOKS, CODES, HOP, RATE, AudioCodec
from qalam.config import small_config
from qalam.media import audio_layout, parse_audio


def test_it_meets_the_frozen_contract_and_feeds_the_language_model():
    cfg = small_config()
    assert (RATE, HOP, BOOKS, CODES) == (cfg.audio_sample_rate, cfg.audio_sample_rate // cfg.audio_frame_rate, cfg.audio_books, cfg.audio_codes)
    codec = AudioCodec(width=8)
    codes = codec.encode(torch.rand(1, HOP * 7) * 2 - 1)
    assert tuple(codes.shape) == (1, 7, 4) and int(codes.max()) < CODES
    assert codec.decode(codes).shape == (1, HOP * 7)
    layout = audio_layout(cfg, codes[0])
    assert torch.equal(parse_audio(cfg, layout.ids, 4, 7), codes[0])


def test_a_session_learns_saves_and_resumes(tmp_path):
    tones = [(torch.sin(torch.arange(T.CLIP * 2) * 2 * math.pi * f / RATE) * 12000).to(torch.int16) for f in (220, 330, 440, 550)]
    torch.manual_seed(0)
    first = T.train(tmp_path, hours=1, audio=tones, held=tones[:2], max_steps=40, batch=2, width=8, device="cpu", log=lambda *a: None)
    assert first["step"] == 40 and first["after"]["si_sdr_db"] > first["before"]["si_sdr_db"] + 10          # at 12 steps the difference was noise near -87 dB
    second = T.train(tmp_path, hours=1, audio=tones, held=tones[:2], max_steps=2, batch=2, device="cpu", log=lambda *a: None)
    assert second["step"] == 42
    assert len([json.loads(x) for x in (tmp_path / "ledger.jsonl").read_text().splitlines()]) == 2
