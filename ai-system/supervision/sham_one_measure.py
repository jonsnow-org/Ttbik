"""Read-only: how does Sham 1's carried candidate compare with the published line? (owner 2026-12-27: why does Sham 1 not improve?)

The notebook's gate decides inside a Kaggle session and its numbers are gone when the next session starts. This measures the same frozen yardstick and guards
on a free CPU runner, for the whole copy and for partial steps towards it (line + a * (copy - line)). Nothing is published or changed.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "colab" / "sham_small"))

from checkpoint import load_checkpoint  # noqa: E402
from sham_inputs import fetch_dataset  # noqa: E402
from sham_one_line import Blender, load_frozen_sets, set_losses  # noqa: E402


def find(dataset: str, name: str) -> Path:
    root = fetch_dataset(dataset, fresh=True)
    hits = sorted(Path(root).rglob(name)) if root else []
    if not hits:
        raise SystemExit(f"{dataset}: no {name}")
    return hits[0]


def main() -> int:
    line_path = find("sham-one-checkpoint", "final_merged.pt")
    cand_path = find("sham-one-candidate", "candidate.pt")
    line, line_step, _ = load_checkpoint(line_path)
    cand, cand_step, _ = load_checkpoint(cand_path)
    line.eval()
    state = {k: v.detach().cpu() for k, v in cand.state_dict().items()}
    del cand
    print(f"line step {line_step:,} | candidate step {cand_step:,}", flush=True)
    sets = load_frozen_sets(HERE, scan=8, confirm=8, final=64)
    names = ["final"] + sorted(g for g in sets if g.startswith("guard:"))
    subs = {n: {"kind": "fixed", "windows": sets[n]["windows"][: 64 if n == "final" else 32]} for n in names}
    base = {n: float(set_losses(line, subs[n]).mean()) for n in names}
    print("LINE " + " ".join(f"{n}={v:.4f}" for n, v in base.items()), flush=True)
    bl = Blender(line, state)
    keys = [k for k, ns in bl.groups.items() if any(x in state for x in ns)]
    out = {"line_step": int(line_step), "candidate_step": int(cand_step), "line": base, "alpha": {}}
    for a in (1.0, 0.5, 0.25, 0.1):
        t = time.time()
        bl.blend({k: a for k in keys})
        try:
            vals = {n: float(set_losses(line, subs[n]).mean()) for n in names}
        finally:
            bl.restore()
        rel = {n: (vals[n] - base[n]) / max(abs(base[n]), 1e-6) for n in names}
        out["alpha"][str(a)] = {"loss": vals, "relative": rel}
        print(f"ALPHA {a} " + " ".join(f"{n}={rel[n]:+.2%}" for n in names) + f"  ({time.time() - t:.0f} s)", flush=True)
    print("RESULT " + json.dumps(out), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
