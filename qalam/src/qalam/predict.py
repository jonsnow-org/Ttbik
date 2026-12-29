"""Next-part prediction for Qalam: the joint-embedding predictive idea (JEPA), written for this model.

The mean hidden state of the first half of a document goes through a small predictor and must point the same way as the mean hidden state of its second half (which carries no
gradient). A variance floor keeps the representation from collapsing to one point. The predictor is a training tool: it is never part of the model or its checkpoint."""
from __future__ import annotations

import torch
import torch.nn as nn
import torch.nn.functional as F

MIN_SPAN = 8                      # a document shorter than this has no two halves worth predicting


class NextLatent(nn.Module):
    def __init__(self, width: int):
        super().__init__()
        self.predict = nn.Sequential(nn.Linear(width, width), nn.GELU(), nn.Linear(width, width))

    def forward(self, hidden: torch.Tensor, segments: torch.Tensor | None = None, floor: float = 0.1) -> torch.Tensor:
        """`hidden` [batch, time, width] from the causal pass; with `segments` (packed documents) only each row's first document is read, so no context predicts another text."""
        contexts, targets = [], []
        for row in range(hidden.shape[0]):
            n = hidden.shape[1] if segments is None else int((segments[row, : hidden.shape[1]] == segments[row, 0]).sum())
            if n < MIN_SPAN:
                continue
            contexts.append(hidden[row, : n // 2].float().mean(0))
            targets.append(hidden[row, n // 2 : n].detach().float().mean(0))
        if not contexts:
            return hidden.sum() * 0.0
        context = torch.stack(contexts)
        loss = (1 - F.cosine_similarity(self.predict(context), torch.stack(targets), dim=-1)).mean()
        if len(contexts) > 1:
            loss = loss + F.relu(floor - context.std(dim=0)).mean()
        return loss
