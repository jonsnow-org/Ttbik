"""Qalam's own audio codec (the contract in config.py): 24 kHz mono, one code frame per 960 samples (25 a second), 4 residual codebooks of 1024 codes.
The language model learns these codes, so once it has trained on them the codec is frozen for good. Written here from the published residual-VQ ideas; it shares no code,
weights or data with any other model. Any length that is a multiple of 960 works (fully convolutional)."""
from __future__ import annotations

import torch
import torch.nn as nn
import torch.nn.functional as F

RATE = 24000
HOP = 960
BOOKS = 4
CODES = 1024
_STRIDES = (8, 6, 5, 4)         # 8 * 6 * 5 * 4 = 960


class _Res(nn.Module):
    def __init__(self, ch: int) -> None:
        super().__init__()
        self.body = nn.Sequential(nn.SiLU(), nn.Conv1d(ch, ch, 7, padding=3), nn.SiLU(), nn.Conv1d(ch, ch, 1))

    def forward(self, x):
        return x + self.body(x)


class AudioCodec(nn.Module):
    def __init__(self, width: int = 24, dim: int = 16, books: int = BOOKS, codes: int = CODES) -> None:
        super().__init__()
        self.args = {"width": width, "dim": dim, "books": books, "codes": codes}
        ch = [width, width * 2, width * 4, width * 6, width * 8]
        enc: list[nn.Module] = [nn.Conv1d(1, ch[0], 7, padding=3)]
        for i, s in enumerate(_STRIDES):
            enc += [_Res(ch[i]), nn.SiLU(), nn.Conv1d(ch[i], ch[i + 1], 2 * s, stride=s, padding=(s + 1) // 2 if s % 2 else s // 2)]
        self.encoder = nn.Sequential(*enc, nn.SiLU(), nn.Conv1d(ch[4], dim, 3, padding=1))
        dec: list[nn.Module] = [nn.Conv1d(dim, ch[4], 7, padding=3)]
        for i, s in reversed(list(enumerate(_STRIDES))):
            dec += [nn.SiLU(), nn.ConvTranspose1d(ch[i + 1], ch[i], 2 * s, stride=s, padding=(s + 1) // 2 if s % 2 else s // 2, output_padding=s % 2), _Res(ch[i])]
        self.decoder = nn.Sequential(*dec, nn.SiLU(), nn.Conv1d(ch[0], 1, 7, padding=3), nn.Tanh())
        self.book = nn.Parameter(torch.randn(books, codes, dim))
        self.register_buffer("idle", torch.zeros(books, codes, dtype=torch.long))

    @staticmethod
    def _check(x: torch.Tensor) -> None:
        if x.ndim != 2 or x.shape[1] % HOP or not x.shape[1]:
            raise ValueError("audio must be [batch, samples] with a multiple of 960 samples")

    def _quantise(self, z: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, list]:
        """z [B, dim, T] -> (quantised [B, dim, T], codes [B, T, books], the codebook + commitment loss, what each book was asked to explain)."""
        b, d, t = z.shape
        rest = z.permute(0, 2, 1).reshape(-1, d)
        total = torch.zeros_like(rest)
        codes, loss, asked = [], z.new_zeros(()), []
        for k in range(self.book.shape[0]):
            book = self.book[k]
            with torch.no_grad():
                idx = (rest.pow(2).sum(1, keepdim=True) - 2 * rest @ book.t() + book.pow(2).sum(1)).argmin(1)
            q = book[idx]
            loss = loss + F.mse_loss(q, rest.detach()) + 0.25 * F.mse_loss(rest, q.detach())
            asked.append(rest.detach())
            total = total + rest + (q - rest).detach()          # straight-through per book
            rest = rest - q.detach()
            codes.append(idx)
        out = (total - total.detach()) + sum(self.book[k][c].detach() for k, c in enumerate(codes))
        return out.view(b, t, d).permute(0, 2, 1), torch.stack(codes, dim=1).view(b, t, -1), loss, asked

    def forward(self, x: torch.Tensor) -> tuple[torch.Tensor, dict]:
        """x [B, samples] in [-1, 1] -> (reconstruction, {"loss", "codes", "asked"})."""
        self._check(x)
        z = self.encoder(x.unsqueeze(1))
        st = z + (self._quantise(z)[0] - z).detach()
        _, codes, vq, asked = self._quantise(z)
        y = self.decoder(st).squeeze(1)
        loss = wave_loss(y, x) + spectral_loss(y, x) + vq
        if self.training:
            with torch.no_grad():
                self.idle += 1
                for k in range(codes.shape[-1]):
                    self.idle[k][codes[..., k].flatten()] = 0
        return y, {"loss": loss, "codes": codes, "asked": asked}

    @torch.no_grad()
    def revive(self, asked: list, after: int = 100) -> int:
        """Codes nobody chose for `after` batches move onto what their book is really asked to explain."""
        moved = 0
        for k, vectors in enumerate(asked):
            dead = (self.idle[k] > after).nonzero().flatten()
            if len(dead):
                self.book.data[k][dead] = vectors[torch.randint(len(vectors), (len(dead),), device=vectors.device)]
                self.idle[k][dead] = 0
                moved += len(dead)
        return int(moved)

    @torch.no_grad()
    def encode(self, x: torch.Tensor) -> torch.Tensor:
        """[batch, samples] -> [batch, frames, books] code indices (what media.audio_layout takes, one batch row at a time)."""
        self._check(x)
        return self._quantise(self.encoder(x.unsqueeze(1)))[1]

    @torch.no_grad()
    def decode(self, codes: torch.Tensor) -> torch.Tensor:
        z = sum(self.book[k][codes[..., k]] for k in range(codes.shape[-1])).permute(0, 2, 1)
        return self.decoder(z).squeeze(1)


def wave_loss(y: torch.Tensor, x: torch.Tensor) -> torch.Tensor:
    """The waveform difference measured against how loud the recording is (a floor keeps silence from dividing by nothing)."""
    return 10 * F.mse_loss(y, x) / (x.pow(2).mean() + 1e-3)


def spectral_loss(a: torch.Tensor, b: torch.Tensor) -> torch.Tensor:
    """Log and linear magnitude differences at three window sizes: what a waveform difference alone does not hear. Magnitudes are scaled by their window and the logarithm has a
    floor of -40 dB: with raw magnitudes and a floor of 1e-5 the silent frequencies owned the gradient and the waveform was never learned (measured 2027-01-02: on four clips
    the old loss stayed at -40 dB SI-SDR, the network without it reached 29 dB, and weights trained with it recovered within 600 steps of this one)."""
    total = a.new_zeros(())
    for n in (512, 1024, 2048):
        win = torch.hann_window(n, device=a.device)
        scale = win.sum() / 2
        sa = torch.stft(a.float(), n, n // 4, window=win, return_complex=True).abs() / scale
        sb = torch.stft(b.float(), n, n // 4, window=win, return_complex=True).abs() / scale
        total = total + 0.5 * F.l1_loss(sa, sb) / (sb.mean() + 1e-3) + F.l1_loss(torch.log(sa + 1e-2), torch.log(sb + 1e-2))
    return total / 3


def si_sdr(y: torch.Tensor, x: torch.Tensor) -> float:
    """Scale-invariant signal-to-distortion ratio in dB (higher is better)."""
    x, y = x - x.mean(), y - y.mean()
    s = (torch.dot(y, x) / (torch.dot(x, x) + 1e-9)) * x
    return float(10 * torch.log10((s.pow(2).sum() + 1e-9) / ((y - s).pow(2).sum() + 1e-9)))
