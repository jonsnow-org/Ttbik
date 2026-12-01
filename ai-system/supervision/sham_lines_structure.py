"""What exactly differs between the live head (sham-merged-checkpoint) and Sham's other training lines (read-only; owner 2026-12-01 asked: «what do you mean a different structure?»).

For every line: its step, its config (every field that differs from the head's), and the tensors whose shape or name differs from the head's state dict. Nothing is published or written.
"""
from __future__ import annotations

import sys
from pathlib import Path

import torch

LINES = ["sham-merged-checkpoint", "sham-chat-checkpoint", "sham-multimodal-checkpoint", "sham-checkpoint", "sham-cpu-track-checkpoint-v2", "sham-research-track-checkpoint-v2"]
FILES = {"sham-merged-checkpoint": "final_merged.pt", "sham-chat-checkpoint": "final_chat.pt", "sham-multimodal-checkpoint": "final_multimodal.pt"}


def read(path: Path):
    p = torch.load(path, map_location="cpu", weights_only=False, mmap=True)
    return p.get("config", {}), p.get("step"), {k: tuple(v.shape) for k, v in p["model_state_dict"].items()}


def main() -> int:
    root = Path(__file__).resolve().parent.parent / "colab" / "sham_small"
    sys.path.insert(0, str(root))
    from sham_inputs import fetch_dataset
    info = {}
    for name in LINES:
        try:
            d = Path(fetch_dataset(name))
            f = sorted(d.rglob(FILES.get(name, "*.pt")))
            f = f or sorted(d.rglob("final*.pt")) or sorted(d.rglob("*.pt"))
            info[name] = (f[0].name, *read(f[0]))
        except Exception as exc:                                               # noqa: BLE001
            print(f"{name}: not read ({type(exc).__name__}: {str(exc)[:120]})", flush=True)
    head = info.get("sham-merged-checkpoint")
    if not head:
        print("the head could not be read")
        return 1
    _, hcfg, hstep, hshapes = head
    print(f"HEAD sham-merged-checkpoint: step {hstep}, d_model {hcfg.get('d_model')}, layers {hcfg.get('n_layers')}, heads {hcfg.get('n_heads')}/{hcfg.get('n_kv_heads')}, mlp {hcfg.get('mlp_hidden')}, vocab {hcfg.get('vocab_size')}, tensors {len(hshapes)}", flush=True)
    for name, (fname, cfg, step, shapes) in info.items():
        if name == "sham-merged-checkpoint":
            continue
        dcfg = {k: (hcfg.get(k), cfg.get(k)) for k in set(hcfg) | set(cfg) if hcfg.get(k) != cfg.get(k)}
        only_h = [k for k in hshapes if k not in shapes]
        only_c = [k for k in shapes if k not in hshapes]
        diff = [(k, hshapes[k], shapes[k]) for k in hshapes if k in shapes and hshapes[k] != shapes[k]]
        print(f"\n{name} ({fname}): step {step}", flush=True)
        print(f"  config differences (head, line): {dcfg or 'none'}", flush=True)
        print(f"  tensors only in head: {len(only_h)} {only_h[:3]}; only in line: {len(only_c)} {only_c[:3]}; same name, different shape: {len(diff)} {diff[:4]}", flush=True)
        verdict = "SAME STRUCTURE (same names and shapes): weights merge directly" if not (only_h or only_c or diff) else "DIFFERENT STRUCTURE"
        print(f"  verdict: {verdict}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
