"""Growing Qalam to a larger size without losing what it learned (owner 2026-12-31: grow it to its full size, if that does not harm what was reached).

The new dimensions, heads and expert units are added SILENT: nothing writes into them yet (those weights are zero), while what reads from them starts random, so the
grown model answers exactly as before and gradients reach the new parts from the first step. Same vocabulary, blocks, cycles, experts and head size; wider only."""
from __future__ import annotations

import math

import torch

from .config import ModelConfig
from .model import Qalam

_WRITERS = ("attn.o.weight", ".down.weight", "compressor.o.weight", "reader.o.weight")          # [width, in]: what they add to the stream
_NEW_COLUMNS_SILENT = ("embed.weight", "lm_head.weight", "cycle_embed.weight", "latent_queries")


def can_grow(small: ModelConfig, big: ModelConfig) -> bool:
    same = all(getattr(small, f) == getattr(big, f) for f in ("unique_blocks", "cycles", "experts", "top_k", "text_vocab", "image_codes", "audio_codes", "motion_codes", "tool_codes"))
    return (same and small.width // small.heads == big.width // big.heads and small.heads // small.kv_heads == big.heads // big.kv_heads
            and big.width >= small.width and big.expert_hidden >= small.expert_hidden and big.shared_hidden >= small.shared_hidden and (small.shared_hidden > 0) == (big.shared_hidden > 0))


@torch.no_grad()
def grow(model: Qalam, cfg: ModelConfig, seed: int = 0) -> Qalam:
    """`model` widened to `cfg`: the same answers, more room."""
    if not can_grow(model.cfg, cfg):
        raise ValueError("this size cannot be grown into without changing what the model already does")
    torch.manual_seed(seed)
    big = Qalam(cfg)
    old = model.state_dict()
    scale = math.sqrt(model.cfg.width / cfg.width)          # RMSNorm over a wider vector whose new part is zero is larger by 1/scale: the weight takes it back
    for name, new in big.state_dict().items():
        was = old[name]
        if new.shape == was.shape:
            new.copy_(was)
            if "norm" in name:
                new.mul_(scale)
        elif name in _NEW_COLUMNS_SILENT:
            new.zero_()
            new[..., : was.shape[-1]] = was
        elif "norm" in name:
            new.fill_(float(was.mean()) * scale)
            new[: was.shape[0]] = was * scale
        elif name.endswith(_WRITERS):
            new.zero_()
            new[: was.shape[0], : was.shape[1]] = was
        else:                                                # a reader (q, k, v, gate, up, router): its old part as it was, the rest free to start
            new[: was.shape[0], : was.shape[1]] = was
    return big
