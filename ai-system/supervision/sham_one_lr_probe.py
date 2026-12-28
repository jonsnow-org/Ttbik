"""Read-only experiment: which optimizer setting continues Sham 1's published line without making it worse? (2026-12-27)

Measured before this: the carried candidate (20k more steps at Muon lr 3e-3) was 25% WORSE than the line on the frozen yardstick, and every partial mix of the two
was far worse still (the weights had left the line's region), so neither the whole-copy check nor the take-apart merge could ever pass. Here the line itself is
continued for a few dozen steps with several settings on fresh Wikipedia (far from the frozen documents) and measured on the frozen sets. Publishes nothing.
"""
from __future__ import annotations

import copy
import os
import sys
import time
from pathlib import Path

import torch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "colab" / "sham_small"))

from checkpoint import load_checkpoint  # noqa: E402
from sham_one_line import load_frozen_sets, set_losses  # noqa: E402
from sham_one_measure import find  # noqa: E402
from train import build_optimizer  # noqa: E402

SEQ, BATCH = 256, 4
STEPS = int(os.environ.get("PROBE_STEPS", "40"))
VARIANTS = [("muon", 3e-3), ("muon", 1e-3), ("muon", 3e-4), ("adamw", 1e-4)]


def windows(tok, need: int) -> torch.Tensor:
    """Fresh Arabic + English Wikipedia windows, far into the dump (the frozen documents are never trained on)."""
    from datasets import load_dataset
    ids: list[int] = []
    for lang in ("ar", "en"):
        got = 0
        for row in load_dataset("wikimedia/wikipedia", f"20231101.{lang}", split="train", streaming=True).skip(200_000):
            piece = tok.encode(row["text"]).ids[:2000]
            ids += piece
            got += len(piece)
            if got >= need * SEQ // 2 + SEQ:
                break
    w = [ids[i:i + SEQ] for i in range(0, len(ids) - SEQ, SEQ)]
    return torch.tensor(w)[torch.randperm(len(w), generator=torch.Generator().manual_seed(0))]


def distance(a, b) -> float:
    num = den = 0.0
    for (_, p), (_, q) in zip(a.named_parameters(), b.named_parameters()):
        num += float((p.detach().float() - q.detach().float()).pow(2).sum())
        den += float(q.detach().float().pow(2).sum())
    return (num / max(den, 1e-9)) ** 0.5


def main() -> int:
    from tokenizers import Tokenizer
    line, step, _ = load_checkpoint(find("sham-one-checkpoint", "final_merged.pt"))
    tok = Tokenizer.from_file(str(find("sham-one-checkpoint", "sham_small_tokenizer.json")))
    train_w = windows(tok, STEPS * BATCH)
    sets = load_frozen_sets(HERE, scan=8, confirm=8, final=32)
    names = ["final"] + sorted(g for g in sets if g.startswith("guard:"))
    subs = {n: {"kind": "fixed", "windows": sets[n]["windows"][: 32 if n == "final" else 16]} for n in names}
    held = train_w[-16:]
    train_w = train_w[:-16]

    def measure(m) -> str:
        m.eval()
        return " ".join(f"{n}={float(set_losses(m, subs[n]).mean()):.4f}" for n in names) + f" wiki_fresh={float(set_losses(m, {'kind': 'fixed', 'windows': held}).mean()):.4f}"

    print(f"line step {step:,} | {len(train_w)} training windows", flush=True)
    print("LINE " + measure(line), flush=True)
    for name, lr in VARIANTS:
        torch.manual_seed(0)
        m = copy.deepcopy(line)
        m.train()
        os.environ["SHAM_OPTIMIZER"] = name
        opt = build_optimizer(m, lr=lr, weight_decay=0.1)
        t = time.time()
        for n in range(STEPS):
            b = train_w[(n * BATCH) % (len(train_w) - BATCH):][:BATCH]
            for g in opt.param_groups:
                g["lr"] = lr * min(1.0, (n + 1) / 10)
            opt.zero_grad(set_to_none=True)
            _, loss = m(b, labels=b)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(m.parameters(), 1.0)
            opt.step()
        print(f"PROBE {name} lr={lr} steps={STEPS} moved={distance(m, line):.4f} " + measure(m) + f" ({(time.time() - t) / STEPS:.1f} s/step)", flush=True)
        del m, opt
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
