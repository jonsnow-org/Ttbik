"""
First measurement of the owner's plan (2026-11-29): take the weights of a free model APART (its body: attention, MLP and norm weights of every layer), rebuild the embeddings for Sham's own
tokenizer, and MEASURE the result against Sham 1 on the same fixed held-out text — before any repair or merge is decided.

    python sham_transplant_trial.py DONOR [DONOR ...]        (Hugging Face ids; Sham code on PYTHONPATH; KAGGLE_USERNAME / KAGGLE_API_TOKEN for the Sham 1 base)

For each donor this prints: parameters, the held-out loss right after the transplant (no repair), and the same number for Sham 1's current base (sham-merged-checkpoint/final_merged.pt).
It uses sham_transplant.run (the engineer's tested body transplant, exact against the donor's own logits in its self-test); nothing is published, nothing is written outside the runner's temp disk.
Reading the numbers: a loss BELOW Sham 1's means the donor's body already knows more than Sham 1 does on this text, so repair training (not training from scratch) is the cheaper road; a loss far
ABOVE means the donor's body needs the repair stage first, which the next step measures. Sham 1 keeps its own tokenizer, class, data and gate; the donor contributes weights only after they are
taken apart and rebuilt. Offline self-test: python sham_transplant_trial.py
"""
from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path


def summarize(name: str, params_m: float, loss: float, base_loss: float) -> str:
    verdict = "better than Sham 1" if loss < base_loss else "worse than Sham 1 (needs repair)"
    return f"{name}: {params_m:.0f}M params | held-out loss {loss:.4f} | Sham 1 base {base_loss:.4f} | {verdict}"


def main(argv: list[str]) -> int:
    donors = [a for a in argv if not a.startswith("--")]
    if not donors:
        assert summarize("x", 100.0, 3.0, 4.0).endswith("better than Sham 1")
        assert "needs repair" in summarize("x", 100.0, 5.0, 4.0)
        print("sham_transplant_trial self-test OK")
        return 0
    root = Path(__file__).resolve().parent.parent / "colab" / "sham_small"
    sys.path.insert(0, str(root))
    from checkpoint import load_checkpoint
    from sham_base_select import text_loss
    from sham_inputs import fetch_dataset
    from sham_transplant import run as transplant
    from text_tokenizer import ShamTextTokenizer
    import sham_v2_train as V

    base_dir = fetch_dataset("sham-merged-checkpoint")
    assert base_dir, "could not fetch sham-merged-checkpoint (Kaggle credentials?)"
    ckpt = sorted(Path(base_dir).rglob("final_merged.pt"))[0]
    tok_json = sorted(ckpt.parent.rglob("sham_small_tokenizer.json"))[0]
    tok = ShamTextTokenizer.load(str(tok_json))
    text = V.heldout_text()
    print(f"held-out text: {len(text):,} characters")
    base, base_step, _ = load_checkpoint(ckpt, map_location="cpu")
    cfg = base.cfg
    print(f"Sham 1 base: step {base_step:,} | d_model {cfg.d_model} layers {cfg.n_layers} heads {cfg.n_heads}/{cfg.n_kv_heads} mlp {cfg.mlp_hidden} vocab {cfg.vocab_size} | "
          f"{sum(p.numel() for p in base.parameters()) / 1e6:.0f}M params")
    base_loss = float(text_loss(base, tok, text, "cpu"))
    print(f"Sham 1 base held-out loss: {base_loss:.4f}")
    docs = V.heldout_docs()
    per_lang = {lang: "\n".join(d) for lang, d in docs.items() if d}
    base_lang = {lang: float(text_loss(base, tok, t, "cpu", windows=24)) for lang, t in per_lang.items()}
    print("Sham 1 base per language: " + " | ".join(f"{k} {v:.4f}" for k, v in base_lang.items()))
    del base
    for donor in donors:
        t0 = time.time()
        try:
            out = Path(tempfile.mkdtemp(prefix="transplant_"))
            transplant(donor, out, tok_json)
            m, _, _ = load_checkpoint(sorted(out.rglob("step_000000.pt"))[0], map_location="cpu")
            loss = float(text_loss(m, tok, text, "cpu"))
            print(summarize(donor, sum(p.numel() for p in m.parameters()) / 1e6, loss, base_loss) + f" ({time.time() - t0:.0f}s)")
            lang_loss = {lang: float(text_loss(m, tok, t, "cpu", windows=24)) for lang, t in per_lang.items()}
            print(f"   per language: " + " | ".join(f"{k} {v:.4f} (Sham 1 {base_lang[k]:.4f})" for k, v in lang_loss.items()))
            del m
        except Exception as exc:  # noqa: BLE001 - one donor must not hide the others
            print(f"{donor}: could not be transplanted ({type(exc).__name__}: {str(exc)[:200]})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
