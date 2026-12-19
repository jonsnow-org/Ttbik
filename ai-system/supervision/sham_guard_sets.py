"""Guard sets for the self-update gate (built once, then frozen): code, math and Arabic web text as 256-token windows in Sham's own tokenizer.

A blend that lowers the Wikipedia loss but raises the loss on code, math or web Arabic is not an improvement of Sham: the compose step (sham_decompose_layer.compose_main) measures the composed
copy against the head on every set in frozen_guard.json.gz and refuses to apply it when any set gets WORSE beyond its own 95% band. Sources are open datasets read as plain text only (no model output,
no distillation): codeparrot/codeparrot-clean-valid (code), openai/gsm8k (math), HuggingFaceFW/fineweb-2 arb_Arab (Arabic web). A source that cannot be read is skipped and named in `source`.
Usage: python sham_guard_sets.py build   (reads the tokenizer from the Kaggle dataset sham-merged-checkpoint; writes frozen_guard.json.gz next to this file)
"""
from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

WIN = 256
PER_SET = 192
FILE = Path(__file__).resolve().parent / "frozen_guard.json.gz"


def windows(ids: list, win: int = WIN, take: int = 2) -> list:
    """Up to `take` non-overlapping full windows per document (so one long document cannot dominate a set)."""
    return [[int(i) for i in ids[k * win:(k + 1) * win]] for k in range(min(take, len(ids) // win))]


def sources():
    from datasets import load_dataset
    yield "code", lambda: (r.get("content") or "" for r in load_dataset("codeparrot/codeparrot-clean-valid", split="train", streaming=True)), 2
    yield "math", lambda: (f"Question: {r['question']}\nAnswer: {r['answer']}" for r in load_dataset("openai/gsm8k", "main", split="train", streaming=True)), 1
    yield "arabic_web", lambda: (r.get("text") or "" for r in load_dataset("parquet", data_files="hf://datasets/HuggingFaceFW/fineweb-2/data/arb_Arab/train/*.parquet", split="train", streaming=True)), 2


def build(tok) -> dict:
    sets, used = {}, []
    for name, make, take in sources():
        rows = []
        try:
            for text in make():
                if len(text) < (300 if name == "math" else 1200):
                    continue
                rows.extend(windows(list(tok.encode(text[:12000])), WIN, take))
                if len(rows) >= PER_SET:
                    break
        except Exception as e:                                                       # noqa: BLE001
            print(f"  {name}: skipped ({str(e)[:160]})", flush=True)
        rows = rows[:PER_SET]
        print(f"  {name}: {len(rows)} windows", flush=True)
        if len(rows) >= 16:
            sets[name] = rows
            used.append(name)
    return {"source": "open datasets, plain text: " + ", ".join(used), "window": WIN, "sets": sets}


def main(argv: list) -> int:
    root = Path(__file__).resolve().parent.parent / "colab" / "sham_small"
    sys.path.insert(0, str(root))
    from sham_inputs import fetch_dataset
    from text_tokenizer import ShamTextTokenizer
    d = fetch_dataset("sham-merged-checkpoint")
    tok = ShamTextTokenizer.load(str(sorted(Path(d).rglob("sham_small_tokenizer.json"))[0]))
    out = build(tok)
    with gzip.open(FILE, "wt", encoding="utf-8") as f:
        json.dump(out, f, separators=(",", ":"))
    print(f"wrote {FILE.name}: {', '.join(f'{k} {len(v)}' for k, v in out['sets'].items())}", flush=True)
    import os
    os._exit(0 if out["sets"] else 1)         # datasets' streaming threads abort the interpreter at normal exit (PyGILState_Release, exit 134) after the file is already written


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
