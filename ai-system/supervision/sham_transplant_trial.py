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

import os
import sys
import tempfile
import time
from pathlib import Path


def summarize(name: str, params_m: float, loss: float, base_loss: float) -> str:
    verdict = "better than Sham 1" if loss < base_loss else "worse than Sham 1 (needs repair)"
    return f"{name}: {params_m:.0f}M params | held-out loss {loss:.4f} | Sham 1 base {base_loss:.4f} | {verdict}"


def windows_from(ids: list[int], length: int = 256) -> list[list[int]]:
    """Consecutive full windows of `length` token ids (the rest is dropped)."""
    return [ids[i:i + length] for i in range(0, len(ids) - length + 1, length)]


def training_windows(tok, per_lang_docs: int = int(os.environ.get("REPAIR_DOCS", "800")), length: int = 256) -> dict[str, list[list[int]]]:
    """Arabic and English Wikipedia windows far from the held-out slice (the held-out ones are the first documents after skip(5000); these start at skip(40000))."""
    from datasets import load_dataset
    out: dict[str, list[list[int]]] = {}
    for lang in ("ar", "en"):
        wins: list[list[int]] = []
        got = 0
        for r in load_dataset("wikimedia/wikipedia", f"20231101.{lang}", split="train", streaming=True).skip(40000):
            t = (r.get("text") or "").strip()
            if len(t) < 1500:
                continue
            wins.extend(windows_from(tok.encode(t[:4000]), length))
            got += 1
            if got >= per_lang_docs:
                break
        out[lang] = wins
    return out


def repair_embeddings(m, tok, per_lang: dict, base_lang: dict, minutes: float, lr: float | None = None, warmup: int = 15) -> None:
    """The repair stage's first measurement: the donor body stays FROZEN and only the (tied) embedding table learns, on Arabic and English text, for `minutes` of CPU time; then the held-out loss
    per language is printed again, next to Sham 1's. A body that is good needs only its new embeddings to speak the new tokenizer."""
    import torch
    from sham_base_select import text_loss
    for p in m.parameters():
        p.requires_grad_(False)
    w = m.token_embedding.weight
    w.requires_grad_(True)
    m.cfg.use_gradient_checkpointing = True
    data = training_windows(tok)
    print(f"   repair: {len(data['ar'])} Arabic and {len(data['en'])} English training windows; body frozen, embeddings train for {minutes:.0f} min")
    lr = float(os.environ.get("REPAIR_LR", "3e-4")) if lr is None else lr      # 3e-3 (first run, 2026-11-30) blew the embeddings up: loss 6.4 -> 10.1, held-out ar 6.08 -> 7.58
    opt = torch.optim.AdamW([w], lr=lr, weight_decay=0.0, betas=(0.9, 0.95))
    print(f"   repair lr {lr:g} with {warmup} warm-up steps")
    # 2026-11-30 (first 1008-step run): 40 documents (~120 windows a language) were cycled ~15 times, so the table memorised them: train loss 0.1-0.6, held-out ar 6.49 / en 6.80, WORSE than the
    # un-repaired 4.85. Now: a wide corpus read once (no cycling), the held-out loss is measured every `every` steps, the best embedding table is kept, and the run stops after `patience` checks with no gain.
    every, patience = int(os.environ.get("REPAIR_EVAL_EVERY", "20")), int(os.environ.get("REPAIR_PATIENCE", "4"))
    langs = [k for k in ("ar", "ar", "en") if data.get(k)]
    order = {k: torch.randperm(len(data[k])).tolist() for k in langs}
    used = {k: 0 for k in langs}
    def held() -> dict:
        m.train(False)
        r = {lang: float(text_loss(m, tok, t, "cpu", windows=8)) for lang, t in per_lang.items()}
        m.train(True)
        return r
    start = held()
    best_sum, best_step, best_w = sum(start.values()), 0, w.detach().clone()
    print(f"   held-out before repair (8 windows): " + " | ".join(f"{k} {v:.4f}" for k, v in start.items()))
    m.train(True)
    deadline = time.time() + minutes * 60
    step, bad = 0, 0
    while time.time() < deadline and langs and bad < patience:
        lang = langs[step % len(langs)]
        pool = data[lang]
        idx = [order[lang][(used[lang] + j) % len(pool)] for j in range(4)]
        used[lang] += 4
        batch = torch.tensor([pool[i] for i in idx])
        loss = m(batch, labels=batch)[1]
        loss.backward()
        for g in opt.param_groups:
            g["lr"] = lr * min(1.0, (step + 1) / warmup)
        opt.step()
        opt.zero_grad(set_to_none=True)
        step += 1
        if step % 5 == 0 or step == 1:
            print(f"   repair step {step} [{lang}] train loss {float(loss):.4f}", flush=True)
        if step % every == 0:
            cur = held()
            tot = sum(cur.values())
            print(f"   check at step {step}: " + " | ".join(f"{k} {v:.4f}" for k, v in cur.items()) + (" (best so far)" if tot < best_sum else ""), flush=True)
            if tot < best_sum - 1e-3:
                best_sum, best_step, best_w, bad = tot, step, w.detach().clone(), 0
            else:
                bad += 1
    with torch.no_grad():
        w.copy_(best_w)                                     # the best table, not the last one
    m.train(False)
    after = {lang: float(text_loss(m, tok, t, "cpu", windows=24)) for lang, t in per_lang.items()}
    print(f"   best table from step {best_step} of {step}")
    print(f"   after {step} repair steps: " + " | ".join(f"{k} {v:.4f} (Sham 1 {base_lang[k]:.4f})" for k, v in after.items()))


def main(argv: list[str]) -> int:
    donors = [a for a in argv if not a.startswith("--")]
    if not donors:
        assert summarize("x", 100.0, 3.0, 4.0).endswith("better than Sham 1")
        assert "needs repair" in summarize("x", 100.0, 5.0, 4.0)
        assert windows_from(list(range(10)), 4) == [[0, 1, 2, 3], [4, 5, 6, 7]]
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
            minutes = float(os.environ.get("REPAIR_MIN", "0") or 0)
            if minutes > 0:
                repair_embeddings(m, tok, per_lang, base_lang, minutes)
            del m
        except Exception as exc:  # noqa: BLE001 - one donor must not hide the others
            print(f"{donor}: could not be transplanted ({type(exc).__name__}: {str(exc)[:200]})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
