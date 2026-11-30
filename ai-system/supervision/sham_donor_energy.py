"""How much of a donor matrix survives the cut to Sham 1's shape (engineer brief 2026-11-30, step 1). Measured, not estimated; read-only.

For every layer and every matrix of the donor, with the cut the brief names (d 960 -> 768, ffn 2560 -> 2048, heads 15 -> 12, kv heads 5 -> 4 for SmolLM2-360M):
  svd_energy   sum of the top-r squared singular values / all, r = min(out_cut, in_cut): the best any rank-r reconstruction can keep (a diagnostic only, never used as a weight);
  slice_energy the squared Frobenius mass inside the rows x columns actually kept (rows / columns / heads chosen by their own norm), i.e. what a hard slice keeps. A random matrix keeps
               (out_cut/out) * (in_cut/in) of it; a structured one keeps more.
Threshold 0.85 (brief): a matrix below it is not transplanted (alpha 0).
"""
from __future__ import annotations

import json
import sys

import torch


def svd_energy(W: torch.Tensor, r: int) -> float:
    s = torch.linalg.svdvals(W.float())
    return float((s[:r] ** 2).sum() / (s ** 2).sum())


def slice_energy(W: torch.Tensor, out_keep: int, in_keep: int, out_groups: int = 0, in_groups: int = 0) -> float:
    """Energy kept when the strongest output rows and input columns are kept. `out_groups` / `in_groups` = the number of heads along that side (0 = every row/column on its own), so a head is
    kept or dropped whole (never split)."""
    W = W.float()
    o, i = W.shape
    go = o // out_groups if out_groups else 1                                   # rows per output group
    gi = i // in_groups if in_groups else 1
    R = W.reshape(o // go, go, i)
    keep_o = torch.topk((R ** 2).sum((1, 2)), out_keep // go).indices
    Wr = R[keep_o].reshape(-1, i)
    C = Wr.reshape(Wr.shape[0], i // gi, gi)
    keep_i = torch.topk((C ** 2).sum((0, 2)), in_keep // gi).indices
    Ws = C[:, keep_i]
    return float((Ws ** 2).sum() / (W ** 2).sum())


def main(argv: list[str]) -> int:
    from transformers import AutoModelForCausalLM
    donor_id = argv[0] if argv else "HuggingFaceTB/SmolLM2-360M"
    SD, SF, SH, SKV, HD = 768, 2048, 12, 4, 64
    m = AutoModelForCausalLM.from_pretrained(donor_id, dtype=torch.float32).train(False)
    c = m.config
    d, f, nh, nkv, hd = c.hidden_size, c.intermediate_size, c.num_attention_heads, c.num_key_value_heads, c.hidden_size // c.num_attention_heads
    assert hd == HD, f"head_dim {hd} != {HD}"
    print(f"{donor_id}: d {d} ffn {f} heads {nh}/{nkv} head_dim {hd}, layers {c.num_hidden_layers} -> Sham d {SD} ffn {SF} heads {SH}/{SKV}", flush=True)
    sd = m.state_dict()
    rows = []
    for L in range(c.num_hidden_layers):
        p = f"model.layers.{L}."
        spec = {
            "q": (sd[p + "self_attn.q_proj.weight"], SH * hd, SD, nh, 0),
            "k": (sd[p + "self_attn.k_proj.weight"], SKV * hd, SD, nkv, 0),
            "v": (sd[p + "self_attn.v_proj.weight"], SKV * hd, SD, nkv, 0),
            "o": (sd[p + "self_attn.o_proj.weight"], SD, SH * hd, 0, nh),
            "gate": (sd[p + "mlp.gate_proj.weight"], SF, SD, 0, 0),
            "up": (sd[p + "mlp.up_proj.weight"], SF, SD, 0, 0),
            "down": (sd[p + "mlp.down_proj.weight"], SD, SF, 0, 0),
        }
        row = {"layer": L}
        for name, (W, ok, ik, og, ig) in spec.items():
            short = ok > W.shape[0] or ik > W.shape[1]                                   # the donor has FEWER rows/cols than Sham needs (Qwen's 2 kv heads for 4): a cut is impossible, it needs duplication
            row[name] = {"svd": round(svd_energy(W, min(ok, ik, *W.shape)), 4), "slice": 1.0 if short else round(slice_energy(W, ok, ik, og, ig), 4), "random_slice": 1.0 if short else round(ok / W.shape[0] * ik / W.shape[1], 4), "needs_duplication": bool(short)}
        rows.append(row)
        worst = min(row[n]["slice"] for n in spec)
        print(f"  layer {L:2d}: " + "  ".join(f"{n} svd {row[n]['svd']:.2f}/slice {row[n]['slice']:.2f}" for n in spec) + f"   min slice {worst:.2f}", flush=True)
    for name in ("q", "k", "v", "o", "gate", "up", "down"):
        sv = [r[name]["svd"] for r in rows]
        sl = [r[name]["slice"] for r in rows]
        print(f"SUMMARY {name:4s}: svd energy mean {sum(sv) / len(sv):.3f} (min {min(sv):.3f}); slice energy mean {sum(sl) / len(sl):.3f} (min {min(sl):.3f}, random expectation {rows[0][name]['random_slice']}); below 0.85: {sum(1 for x in sl if x < 0.85)}/{len(sl)} layers", flush=True)
    json.dump(rows, open("/tmp/donor_energy.json", "w"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
