"""Predict the NEXT part's representation, not its tokens (the joint-embedding predictive idea, written for our models).

The mean hidden state of a window's first half goes through a small predictor and must point the same way as the mean hidden state of its second half (the target carries no
gradient). A variance floor keeps the representation from collapsing to one point. The predictor is a training tool only: it is never saved in a model's checkpoint."""
from __future__ import annotations

import torch
import torch.nn as nn
import torch.nn.functional as F


class NextLatent(nn.Module):
    def __init__(self, d: int):
        super().__init__()
        self.predict = nn.Sequential(nn.Linear(d, d), nn.GELU(), nn.Linear(d, d))

    def forward(self, hidden: torch.Tensor, floor: float = 0.1) -> torch.Tensor:
        """`hidden`: [batch, time, width] from a causal model, so the first half has not seen the second."""
        cut = hidden.shape[1] // 2
        context, target = hidden[:, :cut].mean(1).float(), hidden[:, cut:].mean(1).detach().float()
        loss = (1 - F.cosine_similarity(self.predict(context), target, dim=-1)).mean()
        if hidden.shape[0] > 1:
            loss = loss + F.relu(floor - context.std(dim=0)).mean()
        return loss


def capture(module: nn.Module) -> tuple[list, object]:
    """Keep the output of `module` (a model's final norm) from the next forward pass -> (holder, hook handle)."""
    held: list = [None]

    def hook(_m, _inp, out):
        held[0] = out

    return held, module.register_forward_hook(hook)
