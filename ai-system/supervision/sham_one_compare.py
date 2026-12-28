"""Read-only: Sham 1's served line against another of OUR OWN checkpoints (default: sham-merged-checkpoint) on the frozen sets, the identity answers and the same
questions. 2026-12-28: the merge gate measured the old merged weights better than the served line on chat and media; this asks on sets neither was chosen by,
and shows what each one actually writes. Publishes nothing."""
from __future__ import annotations

import datetime
import os
import sys
from pathlib import Path

import torch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "colab" / "sham_small"))
os.environ["SHAM_INTERNAL_COMPUTER"] = "0"
os.environ["SHAM_STUDIO_SEARCH"] = "0"

from checkpoint import load_checkpoint  # noqa: E402
from sham_one_line import load_frozen_sets, set_losses  # noqa: E402
from sham_one_measure import find  # noqa: E402

QUESTIONS = ["مرحبا، كيف حالك؟", "من أنت؟", "ما عاصمة فرنسا؟", "عاصمة مصر هي", "كم يساوي 17 × 23؟", "ماهو تاريخ اليوم", "اكتب دالة بايثون تجمع رقمين.",
             "What is the capital of Japan?", "ما الفرق بين الطقس والمناخ؟", "أعطني نصيحة لتعلم البرمجة."]


def main() -> int:
    from tokenizers import Tokenizer
    from sham_studio_chat import studio_generate
    other = os.environ.get("OTHER_DATASET", "sham-merged-checkpoint")
    tok_path = find("sham-one-checkpoint", "sham_small_tokenizer.json")
    tok = Tokenizer.from_file(str(tok_path))

    class Enc:                     # the shape the chat path expects
        vocab_size = tok.get_vocab_size()
        encode = staticmethod(lambda t: tok.encode(t).ids)
        decode = staticmethod(lambda ids: tok.decode(list(ids)))

    sets = load_frozen_sets(HERE, scan=8, confirm=8, final=64, encode=Enc.encode)
    names = ["final"] + sorted(g for g in sets if g.startswith(("guard:", "target:")))
    today = datetime.date.today()
    for label, dataset in (("LINE", "sham-one-checkpoint"), ("OTHER", other)):
        model, step, _ = load_checkpoint(find(dataset, "final_merged.pt"))
        model.eval()
        vals = []
        for n in names:
            sub = sets[n] if sets[n]["kind"] == "ragged" else {"kind": "fixed", "windows": sets[n]["windows"][: 64 if n == "final" else 32]}
            vals.append(f"{n}={float(set_losses(model, sub).mean()):.4f}")
        print(f"COMPARE {label} {dataset} step {step:,} | " + " ".join(vals), flush=True)
        torch.manual_seed(0)
        for q in QUESTIONS:
            a = studio_generate(model, Enc, f"[[sham temp=0.30 text=1]]\n{q}", 48, today=today, search_fn=None)
            print(f"ANSWER {label} | {q} | {' '.join(str(a).split())[:220]}", flush=True)
        del model
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
