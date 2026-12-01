"""The FROZEN held-out metric for every Sham 1 transplant decision (engineer brief 2026-11-30, step 0).

Why: `sham_v2_train.heldout_text()` streams a mix from the network and silently falls back to a built-in sample when a source answers 429, so Sham 1 itself scored 4.4786, 4.2408, 4.5287, 3.8877,
3.5329 and 1.6958 on the same checkpoint in different runs. A comparison across runs was never valid, and 16 windows (4,096 tokens) cannot see a 0.01 difference.

What: 512 Wikipedia documents (256 English, 256 Arabic; wikimedia/wikipedia 20231101, skipped past every slice used for training and the old held-out), the first 1,024 Sham tokens of each, cut into
4 windows of 256 = 2,048 windows = 524,288 tokens, stored ONCE as token ids in `frozen_heldout.json.gz` next to this file with its sha256. Nothing is streamed at evaluation time.
How it is used: per-window losses of the base are computed once; a candidate is compared PAIRED (same windows): mean difference and its standard error, so a difference is judged against the measured spread
of the per-window differences, not an assumed one.

  python sham_frozen_eval.py build     # needs the network once; writes the file and prints the hash
  python sham_frozen_eval.py measure   # Sham 1 on the frozen windows + the paired spread of small perturbations (sigma_diff), SE and the smallest detectable difference
"""
from __future__ import annotations

import gzip
import hashlib
import json
import math
import sys
from pathlib import Path

import torch

FILE = Path(__file__).with_name("frozen_heldout.json.gz")
WIN = 256


def _sha(docs: list[list[int]]) -> str:
    return hashlib.sha256(json.dumps(docs, separators=(",", ":")).encode()).hexdigest()


def build(tok, per_lang_docs: int = 256, length: int = 1024) -> dict:
    from datasets import load_dataset
    docs: list[list[int]] = []
    langs: list[str] = []
    for lang in ("en", "ar"):
        got = 0
        for r in load_dataset("wikimedia/wikipedia", f"20231101.{lang}", split="train", streaming=True).skip(80000):
            t = (r.get("text") or "").strip()
            if len(t) < 5000:
                continue
            ids = list(tok.encode(t[:16000]))
            if len(ids) < length:
                continue
            docs.append([int(i) for i in ids[:length]])
            langs.append(lang)
            got += 1
            if got >= per_lang_docs:
                break
        print(f"  {lang}: {got} documents", flush=True)
    out = {"source": "wikimedia/wikipedia 20231101 en+ar, skip 80000", "doc_tokens": length, "window": WIN, "langs": langs, "docs": docs, "sha256": _sha(docs)}
    with gzip.open(FILE, "wt", encoding="utf-8") as f:
        json.dump(out, f, separators=(",", ":"))
    return out


def load(limit_windows: int | None = None, offset: int = 0) -> torch.Tensor:
    """-> (W, 256) token ids, the frozen windows in a fixed order (document by document); `limit_windows` takes the first W (an evenly interleaved en/ar subset when it is smaller than all); `offset` skips the first windows: a selection made on windows 0..W is CONFIRMED on a disjoint slice, never on the windows it was chosen on."""
    data = json.loads(gzip.open(FILE, "rt", encoding="utf-8").read())
    assert _sha(data["docs"]) == data["sha256"], "the frozen held-out file was changed"
    docs = data["docs"]
    order = [i for pair in zip(range(len(docs) // 2), range(len(docs) // 2, len(docs))) for i in pair]   # en, ar, en, ar ...
    rows = [docs[i][k * WIN:(k + 1) * WIN] for i in order for k in range(len(docs[i]) // WIN)]
    t = torch.tensor(rows)[offset:]
    return t if not limit_windows else t[:limit_windows]


@torch.no_grad()
def window_losses(model, windows: torch.Tensor, batch: int = 8) -> torch.Tensor:
    """Per-window mean next-token loss, (W,). The model is put in inference mode."""
    was = model.training
    model.train(False)
    out = []
    for i in range(0, len(windows), batch):
        x = windows[i:i + batch]
        logits = model(x)[0]
        lp = torch.nn.functional.cross_entropy(logits[:, :-1].reshape(-1, logits.shape[-1]).float(), x[:, 1:].reshape(-1), reduction="none").view(x.shape[0], -1)
        out.append(lp.mean(1))
    model.train(was)
    return torch.cat(out)


def paired(base: torch.Tensor, cand: torch.Tensor) -> dict:
    """Paired comparison on the same windows. diff > 0 means the candidate is WORSE."""
    d = cand - base
    se = float(d.std() / math.sqrt(len(d)))
    return {"mean_diff": round(float(d.mean()), 5), "sigma_diff": round(float(d.std()), 5), "se": round(se, 5), "detectable_95": round(1.96 * se, 5), "windows": int(len(d))}


def main(argv: list[str]) -> int:
    root = Path(__file__).resolve().parent.parent / "colab" / "sham_small"
    sys.path.insert(0, str(root))
    from checkpoint import load_checkpoint
    from sham_inputs import fetch_dataset
    from text_tokenizer import ShamTextTokenizer
    base_dir = fetch_dataset("sham-merged-checkpoint")
    ckpt = sorted(Path(base_dir).rglob("final_merged.pt"))[0]
    tok_json = sorted(ckpt.parent.rglob("sham_small_tokenizer.json"))[0]
    tok = ShamTextTokenizer.load(str(tok_json))
    if argv and argv[0] == "build":
        out = build(tok)
        print(f"frozen held-out written: {len(out['docs'])} documents, sha256 {out['sha256']}", flush=True)
        return 0
    base, _, _ = load_checkpoint(ckpt, map_location="cpu")
    base.train(False)
    wins = load()
    import time
    t0 = time.time()
    bl = window_losses(base, wins)
    print(f"Sham 1 on the frozen windows: mean {float(bl.mean()):.4f} over {len(bl)} windows ({len(bl) * WIN:,} tokens), {time.time() - t0:.0f}s; per-window std {float(bl.std()):.4f}; en {float(bl[0::2].mean()):.4f} ar {float(bl[1::2].mean()):.4f}", flush=True)
    torch.save(bl, "/tmp/frozen_base_losses.pt")
    # sigma_diff of SMALL perturbations (what a merge at alpha 0.02 is): scale one middle layer's MLP output by 0.98, and add 0.5% gaussian noise to it
    import copy
    for name, fn in (("MLP output of layer 11 scaled by 0.98", lambda m: m.layers[10].mlp.down_proj.weight.mul_(0.98)),
                     ("MLP output of layer 11 plus 0.5% noise", lambda m: m.layers[10].mlp.down_proj.weight.add_(torch.randn_like(m.layers[10].mlp.down_proj.weight) * 0.005 * float(m.layers[10].mlp.down_proj.weight.std())))):
        m = copy.deepcopy(base)
        torch.manual_seed(0)
        with torch.no_grad():
            fn(m)
        r = paired(bl, window_losses(m, wins))
        print(f"  perturbation [{name}]: {r}", flush=True)
        del m
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
