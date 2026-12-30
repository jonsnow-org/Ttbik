"""Qalam's own motion codec (the contract in config.py: `video_stride` = 4 frames to one temporal step, `motion_codes` = 512, one code per 16x16 patch). The picture itself
is the image codec's job: this one only says how the next frames differ from the first. Frozen for good once the language model has trained on its codes. Written here; it
shares no code, weights or data with any other model."""
from __future__ import annotations

import torch
import torch.nn as nn
import torch.nn.functional as F

STRIDE = 4
PATCH = 16
CODES = 512


class MotionCodec(nn.Module):
    def __init__(self, width: int = 48, dim: int = 16, codes: int = CODES) -> None:
        super().__init__()
        self.args = {"width": width, "dim": dim, "codes": codes}
        ch = [width, width * 2, width * 3, width * 4]
        later = 3 * (STRIDE - 1)                      # the three following frames, each minus the first
        enc: list[nn.Module] = [nn.Conv2d(later + 3, ch[0], 3, padding=1)]
        for i in range(4):
            enc += [nn.SiLU(), nn.Conv2d(ch[min(i, 3)], ch[min(i + 1, 3)], 4, stride=2, padding=1)]
        self.encoder = nn.Sequential(*enc, nn.SiLU(), nn.Conv2d(ch[3], dim, 1))
        self.context = nn.Sequential(nn.Conv2d(3, ch[0], 3, padding=1), nn.SiLU(), nn.Conv2d(ch[0], ch[0], 3, padding=1))        # the first frame, known to the decoder
        dec: list[nn.Module] = [nn.Conv2d(dim, ch[3], 3, padding=1)]
        for i in range(3, -1, -1):
            dec += [nn.SiLU(), nn.Upsample(scale_factor=2, mode="nearest"), nn.Conv2d(ch[min(i + 1, 3)], ch[i], 3, padding=1)]
        self.decoder = nn.Sequential(*dec)
        self.merge = nn.Sequential(nn.Conv2d(ch[0] * 2, ch[0], 3, padding=1), nn.SiLU(), nn.Conv2d(ch[0], later, 3, padding=1))
        nn.init.zeros_(self.merge[-1].weight)          # it starts as «nothing moved», so every step can only add what it learnt
        nn.init.zeros_(self.merge[-1].bias)
        self.book = nn.Parameter(torch.randn(codes, dim))
        self.register_buffer("idle", torch.zeros(codes, dtype=torch.long))

    @staticmethod
    def _check(clip: torch.Tensor) -> None:
        if clip.ndim != 5 or clip.shape[1] != STRIDE or clip.shape[2] != 3 or clip.shape[3] % PATCH or clip.shape[4] % PATCH:
            raise ValueError("clips must be [batch, 4, 3, H, W] with H and W multiples of 16")

    def _latent(self, clip: torch.Tensor) -> torch.Tensor:
        first = clip[:, :1]
        diff = (clip[:, 1:] - first).flatten(1, 2)
        return self.encoder(torch.cat([first[:, 0], diff], dim=1))

    def _nearest(self, z):
        flat = F.normalize(z.permute(0, 2, 3, 1).reshape(-1, z.shape[1]), dim=1)
        return flat, (flat @ F.normalize(self.book, dim=1).t()).argmax(1)

    def _predict(self, first: torch.Tensor, q: torch.Tensor) -> torch.Tensor:
        moved = self.merge(torch.cat([self.decoder(q), self.context(first)], dim=1))
        later = first.unsqueeze(1) + moved.view(first.shape[0], STRIDE - 1, 3, first.shape[2], first.shape[3])
        return torch.cat([first.unsqueeze(1), later], dim=1)

    def forward(self, clip: torch.Tensor) -> tuple[torch.Tensor, dict]:
        self._check(clip)
        z = self._latent(clip)
        b, _, h, w = z.shape
        flat, idx = self._nearest(z)
        q = F.normalize(self.book, dim=1)[idx].view(b, h, w, -1).permute(0, 3, 1, 2)
        zn = flat.view(b, h, w, -1).permute(0, 3, 1, 2)
        y = self._predict(clip[:, 0], zn + (q - zn).detach())
        loss = F.l1_loss(y[:, 1:], clip[:, 1:]) * 4 + F.mse_loss(q, zn.detach()) + 0.25 * F.mse_loss(zn, q.detach())
        if self.training:
            with torch.no_grad():
                self.idle += 1
                self.idle[idx] = 0
        return y, {"loss": loss, "latent": flat.detach()}

    @torch.no_grad()
    def revive(self, latents: torch.Tensor, after: int = 100) -> int:
        dead = (self.idle > after).nonzero().flatten()
        if len(dead):
            self.book.data[dead] = latents[torch.randint(len(latents), (len(dead),), device=latents.device)]
            self.idle[dead] = 0
        return int(len(dead))

    @torch.no_grad()
    def encode(self, clip: torch.Tensor) -> torch.Tensor:
        """[batch, 4, 3, H, W] -> [batch, H/16, W/16] motion codes (0..511)."""
        self._check(clip)
        z = self._latent(clip)
        return self._nearest(z)[1].view(z.shape[0], z.shape[2], z.shape[3])

    @torch.no_grad()
    def decode(self, first: torch.Tensor, codes: torch.Tensor) -> torch.Tensor:
        q = F.normalize(self.book, dim=1)[codes].permute(0, 3, 1, 2)
        return self._predict(first, q).clamp(-1, 1)
