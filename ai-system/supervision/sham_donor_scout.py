"""Donor scout (read-only): which open models are worth decomposing into Sham 1, chosen by MEASUREMENT.

Owner 2026-11-30: choose the models to decompose carefully and professionally, so that Sham 1 gains several different experiences, not one model's. For every candidate this prints:
  * licence and size (from the model card; a licence outside the open list is flagged, not silently used) and the shape (width, layers, heads, head size, MLP) next to Sham 1's;
  * quality on held-out Arabic, English and code as BITS PER BYTE (comparable across tokenizers), next to Sham 1's own number: where the candidate beats Sham 1 is what it can add;
  * alignment: the held-out R^2 of the map from Sham 1's hidden state to the candidate's at 3/4 depth (the contextual probe), i.e. whether its layers can be expressed in Sham's coordinates.
The ranking asks for DIFFERENT strengths: the first pick is the best overall gain; each next pick maximises the gain on skills the earlier picks do not already cover.
Reads Sham 1's base from the Kaggle dataset sham-merged-checkpoint; publishes nothing.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import torch

OPEN_LICENCES = ("apache-2.0", "mit", "bsd-3-clause", "bsd-2-clause", "cc-by-4.0", "openrail", "cc0-1.0")
SKILLS = ("ar", "en", "code")


def bits_per_byte(total_nll_nats: float, total_bytes: int) -> float:
    return total_nll_nats / max(1, total_bytes) / math.log(2)


def gain(cand: dict, base: dict) -> dict:
    """Per skill: how many bits per byte the candidate saves against Sham 1 (positive = better than Sham 1)."""
    return {k: round(base[k] - cand[k], 4) for k in SKILLS if k in cand and k in base}


def pick_diverse(table: list[dict], k: int = 3, min_r2: float = 0.25) -> list[str]:
    """Greedy: the first pick has the largest total positive gain; each next pick the largest MARGINAL gain per skill over the best already picked. Only candidates with an open licence
    and alignment >= min_r2 qualify."""
    pool = [r for r in table if r.get("open") and r.get("r2_depth", 0) >= min_r2 and any(v > 0 for v in r["gain"].values())]
    covered: dict[str, float] = {s: 0.0 for s in SKILLS}
    picks: list[str] = []
    for _ in range(k):
        best, best_score = None, 0.0
        for r in pool:
            if r["id"] in picks:
                continue
            score = sum(max(0.0, g - covered[s]) for s, g in r["gain"].items())          # the MARGINAL gain over the best already picked, per skill
            if score > best_score:
                best, best_score = r, score
        if best is None:
            break
        picks.append(best["id"])
        for s, g in best["gain"].items():
            covered[s] = max(covered[s], g)
    return picks


def _self_test() -> None:
    assert abs(bits_per_byte(math.log(2) * 100, 100) - 1.0) < 1e-9
    base = {"ar": 2.0, "en": 1.5, "code": 1.2}
    assert gain({"ar": 1.8, "en": 1.6, "code": 0.9}, base) == {"ar": 0.2, "en": -0.1, "code": 0.3}
    table = [{"id": "A", "open": True, "r2_depth": 0.5, "gain": {"ar": 0.3, "en": 0.3, "code": 0.0}},
             {"id": "B", "open": True, "r2_depth": 0.5, "gain": {"ar": 0.3, "en": 0.3, "code": 0.1}},
             {"id": "C", "open": True, "r2_depth": 0.5, "gain": {"ar": 0.0, "en": 0.0, "code": 0.5}},
             {"id": "D", "open": False, "r2_depth": 0.9, "gain": {"ar": 9, "en": 9, "code": 9}},
             {"id": "E", "open": True, "r2_depth": 0.1, "gain": {"ar": 9, "en": 9, "code": 9}}]
    assert pick_diverse(table, 2) == ["B", "C"], pick_diverse(table, 2)          # D: not open; E: not alignable; C adds what B lacks
    print("sham_donor_scout self-test OK")


def main(argv: list[str]) -> int:
    cands = [a for a in argv if not a.startswith("--")]
    if not cands:
        _self_test()
        return 0
    root = Path(__file__).resolve().parent.parent / "colab" / "sham_small"
    sys.path.insert(0, str(root))
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from checkpoint import load_checkpoint
    from datasets import load_dataset
    from huggingface_hub import model_info
    from sham_inputs import fetch_dataset
    from text_tokenizer import ShamTextTokenizer
    from tokenizers import Tokenizer
    from transformers import AutoModelForCausalLM, AutoTokenizer
    import sham_decompose_probe as P

    base_dir = fetch_dataset("sham-merged-checkpoint")
    ckpt = sorted(Path(base_dir).rglob("final_merged.pt"))[0]
    tok_json = sorted(ckpt.parent.rglob("sham_small_tokenizer.json"))[0]
    base, _, _ = load_checkpoint(ckpt, map_location="cpu")
    base.train(False)
    stok = ShamTextTokenizer.load(str(tok_json))
    raw_sham = Tokenizer.from_file(str(tok_json))

    def docs(name: str, n: int) -> list[str]:
        out = []
        if name in ("ar", "en"):
            for r in load_dataset("wikimedia/wikipedia", f"20231101.{name}", split="train", streaming=True).skip(5000):
                t = " ".join((r.get("text") or "").split())
                if len(t) >= 900:
                    out.append(t[:900].rsplit(" ", 1)[0])
                if len(out) >= n:
                    break
        else:
            for r in load_dataset("iamtarun/python_code_instructions_18k_alpaca", split="train", streaming=True).skip(2000):
                t = (r.get("output") or "").strip()
                if len(t) >= 300:
                    out.append(t[:900])
                if len(out) >= n:
                    break
        return out

    held = {s: docs(s, 24) for s in SKILLS}
    nbytes = {s: sum(len(t.encode("utf-8")) for t in held[s]) for s in SKILLS}

    def sham_bpb(s: str) -> float:
        tot = 0.0
        for t in held[s]:
            ids = stok.encode(t)[:512]
            if len(ids) < 2:
                continue
            x = torch.tensor([ids])
            with torch.no_grad():
                loss = float(base(x, labels=x)[1])
            tot += loss * (len(ids) - 1) * (len(t.encode("utf-8")) / max(1, len(stok.decode(ids).encode("utf-8"))))   # scale to the whole document's bytes
        return bits_per_byte(tot, nbytes[s])

    base_row = {s: round(sham_bpb(s), 4) for s in SKILLS}
    print("Sham 1 bits/byte:", base_row, flush=True)
    texts = held["en"][:12] + held["ar"][:12]
    nl = base.cfg.n_layers
    ls = max(0, round(0.75 * nl) - 1)

    def sham_encode(t):
        e = raw_sham.encode(t)
        return list(e.ids), [b for _, b in e.offsets]

    def sham_layer(ids):
        got = []
        h = base.layers[ls].register_forward_hook(lambda m, i_, o: got.append((o[0] if isinstance(o, tuple) else o).detach()[0].float()))
        try:
            with torch.no_grad():
                base(torch.tensor([ids]))
        finally:
            h.remove()
        return got

    table = []
    for cid in cands:
        row: dict = {"id": cid}
        try:
            info = model_info(cid)
            lic = str((getattr(info.card_data, "license", None) if info.card_data else None) or "").lower()
            row.update(license=lic or "unknown", open=lic in OPEN_LICENCES)
            dtok = AutoTokenizer.from_pretrained(cid)
            dm = AutoModelForCausalLM.from_pretrained(cid, dtype=torch.float32).train(False)
            c = dm.config
            row["shape"] = {"d": c.hidden_size, "layers": c.num_hidden_layers, "heads": f"{c.num_attention_heads}/{getattr(c, 'num_key_value_heads', c.num_attention_heads)}", "mlp": getattr(c, "intermediate_size", None),
                            "head_dim": c.hidden_size // c.num_attention_heads, "params_M": round(sum(p.numel() for p in dm.parameters()) / 1e6)}
            bpb = {}
            for s in SKILLS:
                tot = 0.0
                for t in held[s]:
                    ids = dtok(t, add_special_tokens=False)["input_ids"][:512]
                    if len(ids) < 2:
                        continue
                    x = torch.tensor([ids])
                    with torch.no_grad():
                        loss = float(dm(x, labels=x).loss)
                    tot += loss * (len(ids) - 1) * (len(t.encode("utf-8")) / max(1, len(dtok.decode(ids).encode("utf-8"))))
                bpb[s] = round(bits_per_byte(tot, nbytes[s]), 4)
            row["bpb"], row["gain"] = bpb, gain(bpb, base_row)
            dl = max(1, round(0.75 * c.num_hidden_layers))

            def donor_encode(t):
                e = dtok(t, return_offsets_mapping=True, add_special_tokens=False)
                return list(e["input_ids"]), [b for _, b in e["offset_mapping"]]

            def donor_layer(ids):
                with torch.no_grad():
                    hs = dm(torch.tensor([ids]), output_hidden_states=True).hidden_states
                return [hs[dl].detach()[0].float()]
            pairs = P.contextual_pairs(texts, sham_encode, donor_encode, sham_layer, donor_layer)
            D, S, doc = pairs[0]
            tr, te = P.split_by_doc(doc)
            row["r2_depth"] = round(P.probe(D, S, split=(tr, te))["ridge"]["r2_heldout"], 4)
            del dm
        except Exception as exc:  # noqa: BLE001 - one bad candidate must not end the scout
            row["error"] = f"{type(exc).__name__}: {str(exc)[:140]}"
        table.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
    picks = pick_diverse([r for r in table if "error" not in r])
    print("DIVERSE PICKS (open licence, alignable, different strengths):", picks, flush=True)
    Path("/tmp/donor_scout.json").write_text(json.dumps({"sham1_bpb": base_row, "table": table, "picks": picks}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
