"""The audio codec's loss has to let the waveform be learned: with the first loss it could not even repeat one clip (2027-01-02)."""
import math

import torch

from qalam.audio_codec import RATE, AudioCodec, si_sdr


def test_it_can_learn_to_repeat_a_clip():
    torch.manual_seed(0)
    t = torch.arange(960 * 6) / RATE
    x = torch.stack([0.3 * sum(torch.sin(2 * math.pi * k * f * t) / k for k in range(1, 5)) for f in (130.0, 220.0)])
    codec = AudioCodec(width=12)
    opt = torch.optim.AdamW(codec.parameters(), lr=1e-3)
    for step in range(1, 301):
        _, info = codec(x)
        opt.zero_grad()
        info["loss"].backward()
        torch.nn.utils.clip_grad_norm_(codec.parameters(), 1.0)
        opt.step()
        if step % 50 == 0:
            codec.revive(info["asked"])
    codec.eval()
    said = codec.decode(codec.encode(x))
    assert min(si_sdr(said[i], x[i]) for i in range(2)) > 3.0          # the publish gate (QALAM_HEARING_MIN_SISDR)
