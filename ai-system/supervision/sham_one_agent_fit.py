"""Read-only: is Sham 1 ready to work as an agent when its training completes? (owner 2026-12-30: nothing may turn out to be missing afterwards.)

  1. how many tokens do its tool-training examples really take with ITS tokenizer, and what share fits its window (longer ones are dropped from training);
  2. does stretching the served line's context to 2048 (position tables only, no weight) leave its outputs as they were, and what does one long training step cost.
Nothing is published or changed.
"""
from __future__ import annotations

import random
import resource
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "colab" / "sham_small"))

import torch  # noqa: E402

from checkpoint import load_checkpoint  # noqa: E402
from sham_inputs import fetch_dataset  # noqa: E402
from sham_tools_data import tool_examples  # noqa: E402
from text_tokenizer import ShamTextTokenizer  # noqa: E402


def find(root, name: str) -> Path:
    hits = sorted(Path(root).rglob(name)) if root else []
    if not hits:
        raise SystemExit(f"sham-one-checkpoint: no {name}")
    return hits[0]


def main() -> int:
    root = fetch_dataset("sham-one-checkpoint", fresh=True)
    tok = ShamTextTokenizer.load(find(root, "sham_small_tokenizer.json"))

    lengths = sorted(len(ids) for ids, _ in tool_examples(tok.encode, random.Random(1), 900, max_len=100_000))
    n = len(lengths)
    print(f"TOOLFIT examples={n} median={lengths[n // 2]} p90={lengths[int(n * .9)]} max={lengths[-1]} tokens", flush=True)
    for window in (512, 1024, 2048):
        print(f"TOOLFIT fits {window}: {sum(x <= window for x in lengths) / n:.0%}", flush=True)

    model, step, _ = load_checkpoint(find(root, "final_merged.pt"))
    model.eval()
    window = model.cfg.max_seq_len
    torch.manual_seed(0)
    x = torch.randint(5, tok.vocab_size, (1, min(window, 256)))
    with torch.no_grad():
        before = model(x)[0]
        model.resize_max_seq_len(2048)
        after = model(x)[0]
    print(f"CONTEXT line step {step:,}: window {window} -> {model.cfg.max_seq_len}; largest change in any output {float((before - after).abs().max()):.2e}", flush=True)

    model.train()
    for length in (512, 1024, 1536):
        ids = torch.randint(5, tok.vocab_size, (1, length))
        t = time.time()
        _, loss = model(ids, labels=ids)
        loss.backward()
        model.zero_grad(set_to_none=True)
        print(f"CONTEXT one training step at {length} tokens: {time.time() - t:.1f} s, peak memory {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024} MB", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
