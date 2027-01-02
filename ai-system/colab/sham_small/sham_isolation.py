"""Sham 1 never trains on its own exam (idea of an evaluation-isolation audit, written here for Sham).

The frozen held-out windows (`supervision/sham_frozen_eval.py`, `frozen_guard.json.gz`) judge every merge. The training streams draw from the same kinds of sources, so a frozen passage can
come back as training text and make the next copy look better than it is. Every training batch that repeats a frozen passage is dropped before the mixture is built.

A passage is repeated when any 32 consecutive tokens of a training row equal a frozen 32-token piece (pieces start every 16 tokens, so an overlap of 47 tokens or more is always seen)."""
from __future__ import annotations

import gzip
import json
from pathlib import Path

import torch

GRAM = 32
STRIDE = 16
SUPERVISION = Path(__file__).resolve().parents[2] / "supervision"
_WEIGHTS = torch.randint(-(2 ** 62), 2 ** 62, (GRAM,), generator=torch.Generator().manual_seed(20270102))


def _hashes(ids: torch.Tensor, stride: int = 1) -> torch.Tensor:
    """(L,) token ids -> one integer per 32-token piece (the products wrap around in int64, which a hash may)."""
    if ids.numel() < GRAM:
        return torch.empty(0, dtype=torch.long)
    return (ids.long().unfold(0, GRAM, stride) * _WEIGHTS).sum(1)


def fingerprints(supervision_dir: str | Path = SUPERVISION) -> torch.Tensor:
    """The frozen passages as sorted hashes; empty when the files are not there."""
    sup = Path(supervision_dir)
    rows: list = []
    held = sup / "frozen_heldout.json.gz"
    if held.exists():
        rows += json.loads(gzip.open(held, "rt", encoding="utf-8").read())["docs"]
    guard = sup / "frozen_guard.json.gz"
    if guard.exists():
        for windows in json.loads(gzip.open(guard, "rt", encoding="utf-8").read()).get("sets", {}).values():
            rows += windows
    if not rows:
        return torch.empty(0, dtype=torch.long)
    return torch.unique(torch.cat([_hashes(torch.tensor(r), STRIDE) for r in rows]))


def repeats(batch, frozen: torch.Tensor) -> bool:
    """`batch` is ids (B, L) or (ids, labels). True when any row carries a frozen passage."""
    ids = batch[0] if isinstance(batch, (tuple, list)) else batch
    if not frozen.numel():
        return False
    return any(bool(torch.isin(_hashes(row), frozen).any()) for row in ids.reshape(-1, ids.shape[-1]))


def isolate(groups: dict, frozen: torch.Tensor, log=print) -> dict:
    """`groups` of `mix_groups`: {name: (batches, share)} without the batches that repeat the exam."""
    if not frozen.numel():
        log("exam isolation: the frozen files were not found, nothing filtered")
        return groups
    out, dropped = {}, {}
    for name, (batches, share) in groups.items():
        kept = [b for b in batches if not repeats(b, frozen)]
        if len(kept) != len(batches):
            dropped[name] = len(batches) - len(kept)
        out[name] = (kept, share)
    log("exam isolation: %s" % (", ".join(f"{n} -{c} batches" for n, c in dropped.items()) if dropped else "no training batch repeats the frozen windows"))
    return out
