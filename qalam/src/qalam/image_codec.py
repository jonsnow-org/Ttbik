"""Qalam's own image codec (the contract in config.py: `image_patch` = 16 pixels per code side, `image_codes` = 4096): pixels -> a grid of code indices -> pixels.
The language model learns these codes, so once it has trained on them the codec is frozen for good. Written here from the published VQ-VAE ideas; it shares no code, weights or
data with any other model. Any size whose sides are multiples of 16 works (the network is fully convolutional)."""
from __future__ import annotations

import torch
import torch.nn as nn
import torch.nn.functional as F

PATCH = 16
CODES = 4096


class _Res(nn.Module):
    def __init__(self, ch: int) -> None:
        super().__init__()
        self.body = nn.Sequential(nn.GroupNorm(8, ch), nn.SiLU(), nn.Conv2d(ch, ch, 3, padding=1), nn.GroupNorm(8, ch), nn.SiLU(), nn.Conv2d(ch, ch, 3, padding=1))

    def forward(self, x):
        return x + self.body(x)


class ImageCodec(nn.Module):
    """Four halvings (16x) down to one `dim`-wide vector per patch, quantised by cosine against `codes` unit vectors. A small code width keeps a 4096-entry book in use."""

    def __init__(self, width: int = 48, dim: int = 16, codes: int = CODES) -> None:
        super().__init__()
        self.args = {"width": width, "dim": dim, "codes": codes}
        ch = [width, width * 2, width * 4, width * 4]
        enc: list[nn.Module] = [nn.Conv2d(3, ch[0], 3, padding=1)]
        for i in range(4):
            out = ch[min(i + 1, 3)]
            enc += [_Res(ch[i]), nn.Conv2d(ch[i], out, 4, stride=2, padding=1)]
        self.encoder = nn.Sequential(*enc, _Res(ch[3]), nn.GroupNorm(8, ch[3]), nn.SiLU(), nn.Conv2d(ch[3], dim, 1))
        dec: list[nn.Module] = [nn.Conv2d(dim, ch[3], 3, padding=1), _Res(ch[3])]
        for i in range(3, -1, -1):
            out = ch[i]
            dec += [nn.Upsample(scale_factor=2, mode="nearest"), nn.Conv2d(ch[min(i + 1, 3)], out, 3, padding=1), _Res(out)]
        self.decoder = nn.Sequential(*dec, nn.GroupNorm(8, ch[0]), nn.SiLU(), nn.Conv2d(ch[0], 3, 3, padding=1))
        self.book = nn.Parameter(torch.randn(codes, dim))
        self.register_buffer("idle", torch.zeros(codes, dtype=torch.long))          # training batches since each code was last chosen

    def _nearest(self, z: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        flat = F.normalize(z.permute(0, 2, 3, 1).reshape(-1, z.shape[1]), dim=1)
        idx = (flat @ F.normalize(self.book, dim=1).t()).argmax(1)
        return flat, idx

    def _vectors(self, idx: torch.Tensor, b: int, h: int, w: int) -> torch.Tensor:
        return F.normalize(self.book, dim=1)[idx].view(b, h, w, -1).permute(0, 3, 1, 2)

    @staticmethod
    def _check(x: torch.Tensor) -> None:
        if x.ndim != 4 or x.shape[1] != 3 or x.shape[2] % PATCH or x.shape[3] % PATCH:
            raise ValueError("images must be [batch, 3, H, W] with H and W multiples of 16")

    def forward(self, x: torch.Tensor) -> tuple[torch.Tensor, dict]:
        """x in [-1, 1] -> (reconstruction, {"loss", "l1", "idx"})."""
        self._check(x)
        z = self.encoder(x)
        b, _, h, w = z.shape
        flat, idx = self._nearest(z)
        q = self._vectors(idx, b, h, w)
        zn = flat.view(b, h, w, -1).permute(0, 3, 1, 2)
        st = zn + (q - zn).detach()                                                  # straight-through: the encoder learns through the chosen codes
        y = self.decoder(st)
        l1 = F.l1_loss(y, x)
        loss = l1 + F.mse_loss(y, x) + F.mse_loss(q, zn.detach()) + 0.25 * F.mse_loss(zn, q.detach())
        if self.training:
            with torch.no_grad():
                self.idle += 1
                self.idle[idx] = 0
        return y, {"loss": loss, "l1": l1.detach(), "idx": idx.view(b, h, w), "latent": flat.detach()}

    @torch.no_grad()
    def revive(self, latents: torch.Tensor, after: int = 100) -> int:
        """Codes nobody chose for `after` batches move onto real encoder outputs (otherwise most of the book stays dead)."""
        dead = (self.idle > after).nonzero().flatten()
        if len(dead):
            pick = latents[torch.randint(len(latents), (len(dead),), device=latents.device)]
            self.book.data[dead] = pick + 0.01 * torch.randn_like(pick)
            self.idle[dead] = 0
        return int(len(dead))

    @torch.no_grad()
    def encode(self, x: torch.Tensor) -> torch.Tensor:
        """[batch, 3, H, W] in [-1, 1] -> [batch, H/16, W/16] code indices (what media.image_layout takes)."""
        self._check(x)
        was = self.training
        self.eval()
        z = self.encoder(x)
        idx = self._nearest(z)[1].view(z.shape[0], z.shape[2], z.shape[3])
        self.train(was)
        return idx

    @torch.no_grad()
    def decode(self, codes: torch.Tensor) -> torch.Tensor:
        was = self.training
        self.eval()
        b, h, w = codes.shape
        y = self.decoder(self._vectors(codes.reshape(-1), b, h, w)).clamp(-1, 1)
        self.train(was)
        return y


def psnr(a: torch.Tensor, b: torch.Tensor) -> float:
    """Peak signal-to-noise in dB for images in [-1, 1] (peak-to-peak 2)."""
    mse = float(F.mse_loss(a.clamp(-1, 1), b))
    return 99.0 if mse <= 0 else float(10 * torch.log10(torch.tensor(4.0 / mse)))
