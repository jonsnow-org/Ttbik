"""Qalam's own picture refiner: twice the pixels, with detail the picture codec's decoder loses. It learns a correction on top of a plain enlargement and starts as
exactly that enlargement (its last layer is zero), so it is published only once it measures better (train/refiner_codec.py). Fully convolutional: any size."""
from __future__ import annotations

import torch
import torch.nn.functional as F
from torch import nn


class _Block(nn.Module):
    def __init__(self, width: int) -> None:
        super().__init__()
        self.a = nn.Conv2d(width, width, 3, padding=1)
        self.b = nn.Conv2d(width, width, 3, padding=1)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return x + self.b(F.silu(self.a(x)))


class Refiner(nn.Module):
    def __init__(self, width: int = 48, blocks: int = 6) -> None:
        super().__init__()
        self.args = {"width": width, "blocks": blocks}
        self.head = nn.Conv2d(3, width, 3, padding=1)
        self.body = nn.Sequential(*[_Block(width) for _ in range(blocks)])
        self.tail = nn.Conv2d(width, 12, 3, padding=1)
        nn.init.zeros_(self.tail.weight)
        nn.init.zeros_(self.tail.bias)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """[batch, 3, H, W] in [-1, 1] -> [batch, 3, 2H, 2W]."""
        up = F.interpolate(x, scale_factor=2, mode="bicubic", align_corners=False)
        return (up + F.pixel_shuffle(self.tail(self.body(self.head(x))), 2)).clamp(-1, 1)
