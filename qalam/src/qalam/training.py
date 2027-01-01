"""One joint objective: causal next-token loss + masked-block T-LDM diffusion loss + MoE balance. Bounded, resumable steps for a CPU trainer."""
from __future__ import annotations

import os
import random

import torch
import torch.nn.functional as F

from .model import Qalam


def joint_loss(model: Qalam, ids: torch.Tensor, tldm_weight: float = 0.15, aux_weight: float = 0.01, block: int = 16,
               cycle_dropout: bool = True, generator: torch.Generator | None = None, z_weight: float = 1e-4,
               loss_mask: torch.Tensor | None = None, segments: torch.Tensor | None = None,
               next_latent: torch.nn.Module | None = None, next_weight: float = 0.05) -> tuple[torch.Tensor, dict]:
    """`cycle_dropout`: each step runs a random number of cycles, so the model is valid at every depth (this is what makes adaptive depth real)."""
    cyc = random.randint(1, model.cfg.cycles) if cycle_dropout else model.cfg.cycles
    held: list = []
    hook = model.final_norm.register_forward_hook(lambda _m, _i, out: held.append(out)) if next_latent is not None else None
    try:
        logits, aux = model(ids[:, :-1], cycles=cyc, segments=None if segments is None else segments[:, :-1])
    finally:
        if hook is not None:
            hook.remove()                                                # only the causal pass: the T-LDM passes use final_norm too
    lf = logits.reshape(-1, logits.shape[-1]).float()
    per = F.cross_entropy(lf, ids[:, 1:].reshape(-1), reduction="none")
    valid = ids[:, 1:] != model.cfg.special_id("PAD")                    # padding is never a target
    if segments is not None:
        valid &= segments[:, 1:] == segments[:, :-1]                      # the first token of a packed document is not predicted from the previous document
    if loss_mask is not None:                                           # train only where it is 1 (e.g. the assistant's tokens, never the user's)
        valid &= loss_mask[:, 1:].bool()
    w = valid.reshape(-1).float()
    causal = (per * w).sum() / w.sum().clamp(min=1.0)
    zloss = torch.logsumexp(lf, dim=-1).pow(2).mean()                    # output z-loss: keeps the output logits from drifting
    diffusion = (model.tldm_loss(ids, block=min(block, ids.shape[1] - 1), cycles=cyc, generator=generator, loss_mask=loss_mask, segments=segments)
                 if tldm_weight > 0 else causal.new_zeros(()))
    aux = model.aux_loss()                                               # balance over every application of the causal AND the T-LDM passes
    total = causal + tldm_weight * diffusion + aux_weight * aux + z_weight * zloss
    info = {"causal": float(causal.detach()), "tldm": float(diffusion.detach()), "aux": float(aux.detach()), "cycles": cyc}
    if next_latent is not None:
        ahead = next_latent(held[0], None if segments is None else segments[:, :-1])
        total = total + next_weight * ahead
        info["next"] = float(ahead.detach())
    return total, info


def train_steps(model: Qalam, batches, steps: int, lr: float = 3e-4, weight_decay: float = 0.01, max_grad_norm: float = 1.0,
                tldm_weight: float = 0.15) -> list[dict]:
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=weight_decay)
    model.train()
    log: list[dict] = []
    for _, ids in zip(range(steps), batches):
        opt.zero_grad(set_to_none=True)
        loss, info = joint_loss(model, ids, tldm_weight=tldm_weight)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), max_grad_norm)
        opt.step()
        log.append(info | {"loss": float(loss.detach())})
    return log


def cpu_bf16() -> bool:
    """Train in bf16 on a CPU whose hardware has it (avx512_bf16 / amx): measured 2027-01-01 at full size, 12% faster with the same loss to 5 digits.
    Without the instructions it is emulated and slower, so it stays off. The weights, the optimizer and every measurement stay fp32. QALAM_CPU_BF16=0 turns it off."""
    if os.environ.get("QALAM_CPU_BF16", "1") == "0":
        return False
    try:
        with open("/proc/cpuinfo", encoding="ascii", errors="ignore") as f:
            flags = f.read()
    except OSError:
        return False
    return "avx512_bf16" in flags or "amx_bf16" in flags
