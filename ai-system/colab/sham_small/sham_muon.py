"""Muon for Sham's own training: written here, from the published idea (orthogonalise the momentum of every hidden weight matrix with a few
Newton-Schulz steps), not copied from any repository. Embeddings, the tied output head, norms and biases keep AdamW.

One optimizer object holds both kinds of parameter groups, so the learning-rate scheduler, `state_dict()` and resume in train.py work unchanged.
`lr` and `weight_decay` mean the same as for AdamW: the update of a matrix is rescaled to the RMS an AdamW update would have (about 0.2),
so the same learning rate can be tried on both.  It is OFF by default (SHAM_OPTIMIZER=muon turns it on) until the measurement says it is worth it.
"""
from __future__ import annotations

import math
import torch

_NS = (3.4445, -4.7750, 2.0315)      # the quintic's coefficients: pushes every singular value of the input towards 1 in a few steps


def orthogonalize(g: torch.Tensor, steps: int = 5, eps: float = 1e-7) -> torch.Tensor:
    """Nearest (semi-)orthogonal matrix to g by Newton-Schulz iteration, computed in float32."""
    a, b, c = _NS
    x = g.float()
    tall = x.shape[0] > x.shape[1]
    if tall:
        x = x.T
    x = x / (x.norm() + eps)
    for _ in range(steps):
        s = x @ x.T
        x = a * x + (b * s + c * (s @ s)) @ x
    return x.T if tall else x


class ShamMuon(torch.optim.Optimizer):
    """Groups carry `muon: True` (matrices) or `muon: False` (AdamW rule). Build with `split_params`."""

    def __init__(self, groups, lr: float = 3e-3, betas=(0.9, 0.95), weight_decay: float = 0.1, momentum: float = 0.95, ns_steps: int = 5, eps: float = 1e-8):
        defaults = dict(lr=lr, betas=betas, weight_decay=weight_decay, momentum=momentum, ns_steps=ns_steps, eps=eps, muon=False)
        super().__init__(groups, defaults)

    @torch.no_grad()
    def step(self, closure=None):
        loss = None
        if closure is not None:
            with torch.enable_grad():
                loss = closure()
        for grp in self.param_groups:
            lr, wd = grp["lr"], grp["weight_decay"]
            for p in grp["params"]:
                if p.grad is None:
                    continue
                st = self.state[p]
                if grp["muon"] and p.ndim == 2:
                    buf = st.setdefault("momentum_buffer", torch.zeros_like(p))
                    buf.mul_(grp["momentum"]).add_(p.grad)
                    upd = orthogonalize(p.grad + grp["momentum"] * buf, grp["ns_steps"])      # Nesterov form
                    upd = upd * (0.2 * math.sqrt(max(p.shape)))                                 # AdamW-like RMS, so lr/wd carry over
                    if wd:
                        p.mul_(1 - lr * wd)
                    p.add_(upd.to(p.dtype), alpha=-lr)
                else:
                    b1, b2 = grp["betas"]
                    if not st:
                        st["step"] = 0
                        st["exp_avg"] = torch.zeros_like(p)
                        st["exp_avg_sq"] = torch.zeros_like(p)
                    st["step"] += 1
                    m, v = st["exp_avg"], st["exp_avg_sq"]
                    m.mul_(b1).add_(p.grad, alpha=1 - b1)
                    v.mul_(b2).addcmul_(p.grad, p.grad, value=1 - b2)
                    denom = (v / (1 - b2 ** st["step"])).sqrt_().add_(grp["eps"])
                    if wd:
                        p.mul_(1 - lr * wd)
                    p.addcdiv_(m, denom, value=-lr / (1 - b1 ** st["step"]))
        return loss


def split_params(model, weight_decay: float, skip=("embed", "lm_head", "tok", "wte")):
    """Hidden 2-D matrices -> Muon; embeddings / head / norms / biases -> AdamW."""
    mats, rest, rest_nd = [], [], []
    for name, p in model.named_parameters():
        if not p.requires_grad:
            continue
        if p.ndim == 2 and not any(s in name.lower() for s in skip):
            mats.append(p)
        elif p.ndim >= 2:
            rest.append(p)
        else:
            rest_nd.append(p)
    return [
        {"params": mats, "muon": True, "weight_decay": weight_decay},
        {"params": rest, "muon": False, "weight_decay": weight_decay},
        {"params": rest_nd, "muon": False, "weight_decay": 0.0},
    ]


def build_muon(model, lr: float, weight_decay: float) -> ShamMuon:
    return ShamMuon(split_params(model, weight_decay), lr=lr, weight_decay=weight_decay)
