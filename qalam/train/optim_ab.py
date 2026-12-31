#!/usr/bin/env python3
"""A/B of one training idea before it touches Qalam (owner 2026-12-31: borrow the idea, measure it): cautious weight decay (from the IMU-1 recipe) against plain AdamW.
Two copies of the SMALL model start from the same weights and see the same batches; only the decay differs. Prints the held-out loss of every path for both.
It publishes nothing and reads only the public release and the training sources."""
from __future__ import annotations

import os
import random
import sys
from pathlib import Path

import torch

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / "src", ROOT / "train", ROOT / "notebooks"):
    sys.path.insert(0, str(p))

STEPS = int(os.environ.get("QALAM_AB_STEPS", "300"))
LR, WD = 3e-4, 0.1


@torch.no_grad()
def cautious_decay(params, lr: float, wd: float) -> None:
    """Decay a weight only where the step's gradient already points the same way as the weight (shrinking it agrees with the gradient); elsewhere leave it."""
    for p in params:
        if p.grad is not None and p.dim() > 1:
            p.sub_(lr * wd * p * (p.grad * p > 0))


def train(model, domains: dict, cautious: bool, steps: int, log=print):
    import selfimprove as si
    from qalam.training import joint_loss
    rng, g = random.Random(1), torch.Generator().manual_seed(1)
    torch.manual_seed(1)
    opt = torch.optim.AdamW(model.parameters(), lr=LR, betas=(0.9, 0.95), weight_decay=0.0 if cautious else WD)
    model.train()
    for n in range(steps):
        ids, seg, lm = si.sample_batch(domains, rng, g)
        lr = LR * min(1.0, (n + 1) / 30)
        for gp in opt.param_groups:
            gp["lr"] = lr
        opt.zero_grad(set_to_none=True)
        loss, info = joint_loss(model, ids, tldm_weight=0.15, segments=seg, loss_mask=lm * (seg >= 0))
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        opt.step()
        if cautious:
            cautious_decay(model.parameters(), lr, WD)
        if (n + 1) % 50 == 0:
            log(f"{'cautious' if cautious else 'adamw'} step {n + 1} causal {info['causal']:.3f}")
    return model


def main() -> int:
    import urllib.request

    import selfimprove as si
    from qalam import Qalam
    from qalam.config import small_config
    from qalam.tokenizer import QalamTokenizer
    state = Path(os.environ.get("QALAM_STATE", "/tmp/qalam_ab"))
    state.mkdir(parents=True, exist_ok=True)
    tok_path = state / "tokenizer.json"
    if not tok_path.exists():
        urllib.request.urlretrieve("https://github.com/jonsnow-org/Ttbik/releases/download/qalam-state/tokenizer.json", tok_path)
    tok, cfg = QalamTokenizer.load(tok_path), small_config()
    domains = si.build_domains(tok, cfg)
    paths = list(si.DOMAINS)
    results = {}
    for name, cautious in (("adamw", False), ("cautious", True)):
        torch.manual_seed(0)
        model = train(Qalam(cfg), domains, cautious, STEPS)
        model.eval()
        results[name] = {d: si.mean_loss(model, domains[d]["held"]) for d in paths}
    for name, r in results.items():
        print(f"AB {name}: " + " ".join(f"{d}={v:.4f}" for d, v in r.items()) + f" | mean {sum(r.values()) / len(r):.4f}")
    better = sum(results["cautious"].values()) < sum(results["adamw"].values())
    print(f"AB verdict after {STEPS} steps: cautious decay is {'better' if better else 'not better'} on the mean held-out loss")
    return 0


if __name__ == "__main__":
    sys.exit(main())
