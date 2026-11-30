"""
Decompose and measure READY-MADE weights before anything is merged (owner 2026-11-29: «take apart, measure, then merge»).

    python sham_weights_probe.py REF CANDIDATE [CANDIDATE ...] [--measure]      (Hugging Face repo ids; no token needed for public repos)

1. Decompose (cheap, no weights downloaded): the safetensors headers of REF and every CANDIDATE are read over HTTP; the tensors are compared name by name and shape by shape.
   Verdict per candidate:
     merge-compatible        every tensor has the same name and shape        -> weight merging (linear / TIES) is meaningful; measure it, then merge through the gate
     merge-compatible-layers the layers match, only the embedding / output rows differ (a different vocabulary) -> merge the layers, the rows need the repair stage
     distill-only            different architecture or sizes                 -> weights cannot be averaged; the only honest route is distillation (train on its outputs)
2. Measure (--measure, CPU, small models): the next-token loss of REF and of each candidate on the same fixed held-out text, and for a merge-compatible candidate the loss of the 50/50
   interpolation — the number the merge gate would look at. Nothing is published and nothing is written outside the runner's temp disk.

No Sham 1 file is read or written: Sham 1 is built from scratch and takes nothing foreign (owner's red line). This is for Sham Pro / Nova bodies (a donor family) and any future candidate.
Offline self-test (no network): python sham_weights_probe.py
"""
from __future__ import annotations

import sys

EMBED_KEYS = ("embed_tokens", "lm_head", "wte", "embedding", "output.weight")


def is_embed(name: str) -> bool:
    return any(k in name for k in EMBED_KEYS)


def compare(ref: dict[str, tuple], cand: dict[str, tuple]) -> dict:
    """ref / cand: {tensor name: shape tuple}. Pure function (tested offline)."""
    # tied embeddings: one model stores `lm_head.weight`, the other shares it with the input embedding (same shape): that is not a different architecture
    def tied_ok(a: dict, b: dict) -> set:
        return {n for n in a if n not in b and n.endswith("lm_head.weight") and any(k.endswith("embed_tokens.weight") and tuple(b[k]) == tuple(a[n]) for k in b)}
    tolerated = tied_ok(ref, cand) | tied_ok(cand, ref)
    ref = {k: v for k, v in ref.items() if k not in tolerated}
    cand = {k: v for k, v in cand.items() if k not in tolerated}
    same = [n for n in ref if n in cand and tuple(ref[n]) == tuple(cand[n])]
    diff = [n for n in ref if n in cand and tuple(ref[n]) != tuple(cand[n])]
    only_ref = [n for n in ref if n not in cand]
    only_cand = [n for n in cand if n not in ref]
    layer_diff = [n for n in diff if not is_embed(n)]
    embed_diff = [n for n in diff if is_embed(n)]
    frac = len(same) / max(len(ref), 1)
    if not diff and not only_ref and not only_cand:
        verdict = "merge-compatible"
    elif not layer_diff and not only_ref and not only_cand and embed_diff:
        verdict = "merge-compatible-layers"
    else:
        verdict = "distill-only"
    return {"verdict": verdict, "same": len(same), "ref": len(ref), "cand": len(cand), "frac_same": round(frac, 4), "shape_differs": len(diff),
            "only_in_ref": len(only_ref), "only_in_candidate": len(only_cand), "embed_shape_differs": embed_diff[:4], "layer_shape_differs": layer_diff[:4]}


def shapes_of(repo: str) -> dict[str, tuple]:
    from huggingface_hub import get_safetensors_metadata
    meta = get_safetensors_metadata(repo)
    out: dict[str, tuple] = {}
    for f in meta.files_metadata.values():
        for name, t in f.tensors.items():
            out[name] = tuple(t.shape)
    return out


def _text() -> str:
    try:
        sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent / "colab" / "sham_small"))
        import sham_v2_train as V
        return V.heldout_text()
    except Exception:  # noqa: BLE001 - the probe must work without the Sham code
        return ("القاهرة هي عاصمة مصر، ودمشق هي عاصمة سوريا. The capital of France is Paris. الماء يغلي عند مئة درجة مئوية. "
                "def add(a, b):\n    return a + b\n") * 40


def _loss(model, tok, text: str, window: int = 512, max_windows: int = 6) -> float:
    import torch
    ids = tok(text, return_tensors="pt").input_ids[0]
    losses = []
    model.eval()
    with torch.no_grad():
        for i in list(range(0, max(len(ids) - window, 1), window))[:max_windows]:
            chunk = ids[i:i + window].unsqueeze(0)
            if chunk.shape[1] < 8:
                continue
            losses.append(float(model(chunk, labels=chunk).loss))
    return sum(losses) / max(len(losses), 1)


def measure(ref: str, cands: list[str], verdicts: dict[str, str]) -> None:
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer
    text = _text()
    tok = AutoTokenizer.from_pretrained(ref)
    base = AutoModelForCausalLM.from_pretrained(ref, torch_dtype=torch.bfloat16)
    print(f"loss {ref}: {_loss(base, tok, text):.4f}")
    base_sd = {k: v.clone() for k, v in base.state_dict().items()}
    for c in cands:
        m = AutoModelForCausalLM.from_pretrained(c, torch_dtype=torch.bfloat16)
        print(f"loss {c}: {_loss(m, tok, text):.4f}  ({verdicts.get(c)})")
        if verdicts.get(c) == "merge-compatible":
            sd = m.state_dict()
            m.load_state_dict({k: (base_sd[k].float() * 0.5 + sd[k].float() * 0.5).to(sd[k].dtype) for k in sd})
            print(f"loss 50/50 merge of {ref} + {c}: {_loss(m, tok, text):.4f}")
        del m


def selftest() -> None:
    ref = {"embed_tokens.weight": (100, 8), "layers.0.q.weight": (8, 8), "layers.0.k.weight": (4, 8), "lm_head.weight": (100, 8)}
    assert compare(ref, dict(ref))["verdict"] == "merge-compatible"
    other_vocab = {**ref, "embed_tokens.weight": (120, 8), "lm_head.weight": (120, 8)}
    r = compare(ref, other_vocab)
    assert r["verdict"] == "merge-compatible-layers" and r["embed_shape_differs"], r
    wider = {**ref, "layers.0.q.weight": (16, 16)}
    assert compare(ref, wider)["verdict"] == "distill-only"
    extra = {**ref, "layers.1.q.weight": (8, 8)}
    assert compare(ref, extra)["verdict"] == "distill-only"
    assert compare(ref, {})["frac_same"] == 0.0
    tied = {k: v for k, v in ref.items() if k != "lm_head.weight"}
    assert compare(ref, tied)["verdict"] == "merge-compatible" and compare(tied, ref)["verdict"] == "merge-compatible"      # tied embeddings are not a different architecture
    print("sham_weights_probe self-test OK")


def main(argv: list[str]) -> int:
    args = [a for a in argv if not a.startswith("--")]
    if len(args) < 2:
        selftest()
        return 0
    ref, cands = args[0], args[1:]
    ref_shapes = shapes_of(ref)
    print(f"reference {ref}: {len(ref_shapes)} tensors")
    verdicts: dict[str, str] = {}
    for c in cands:
        try:
            r = compare(ref_shapes, shapes_of(c))
        except Exception as exc:  # noqa: BLE001
            print(f"candidate {c}: could not read ({type(exc).__name__}: {str(exc)[:160]})")
            continue
        verdicts[c] = r["verdict"]
        print(f"candidate {c}: {r['verdict']} | same {r['same']}/{r['ref']} | shape differs {r['shape_differs']} | only in ref {r['only_in_ref']} | only in candidate {r['only_in_candidate']}")
        if r["embed_shape_differs"] or r["layer_shape_differs"]:
            print("   e.g. embed:", r["embed_shape_differs"], "layers:", r["layer_shape_differs"])
    if "--measure" in argv:
        measure(ref, [c for c in cands if c in verdicts], verdicts)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
