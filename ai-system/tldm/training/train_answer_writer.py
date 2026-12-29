#!/usr/bin/env python3
"""Sham 1's fast writer, taught to write ANSWERS (owner 2026-12-29: train it beside the main line).

The T-LDM heads so far only wrote shell commands. Here Sham1_TLDM (Mamba reader -> Compressor -> Latent Thinker -> parallel writer, BitNet) learns short answers in words, in
Sham 1's own token ids, from the same dialogue sources the line trains on. It serves nothing: every session ends by measuring it and Sham 1's served body on the SAME held-out
questions, and the numbers go into history.json beside the checkpoint. Runs on a free CPU, resumes where it stopped."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import sys
import time
from pathlib import Path

import torch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent.parent / "colab" / "sham_small"))
from sham_tldm import Sham1_TLDM  # noqa: E402

CFG = dict(d=384, layers=4, latents=16, think_steps=5, block=32, writer_layers=3, heads=4, bitnet=True, in_len=64)
NAME = "answer_writer.pt"


def held_out(question: str) -> bool:
    """Fixed by the question's own text, so a resumed session never trains on what an earlier one measured."""
    return hashlib.sha1(question.strip().encode("utf-8")).digest()[0] < 8          # about 3%


def rows_of(pairs, encode, cfg=CFG) -> tuple[list, list]:
    """(train, held) rows of (question ids, answer ids): only answers the writer's block can hold, one row per question."""
    train, held, seen = [], [], set()
    for q, a in pairs:
        q, a = (q or "").strip(), (a or "").strip()
        if not q or not a or q in seen:
            continue
        qi, ai = encode(q), encode(a)
        if not qi or not ai or len(qi) > cfg["in_len"] or len(ai) >= cfg["block"]:
            continue
        seen.add(q)
        (held if held_out(q) else train).append((qi, ai))
    return train, held


def tensors(rows, cfg=CFG):
    x = torch.zeros(len(rows), cfg["in_len"], dtype=torch.long)
    y = torch.zeros(len(rows), cfg["block"], dtype=torch.long)
    for i, (q, a) in enumerate(rows):
        x[i, : len(q)] = torch.tensor(q)
        y[i, : len(a)] = torch.tensor(a)
    return x, y


def score(outputs: list, rows: list) -> dict:
    """exact = the whole answer; overlap = F1 of the token bags (partial credit)."""
    exact, f1 = 0, 0.0
    for out, (_, want) in zip(outputs, rows):
        out = [t for t in out if t]
        exact += out == want
        common = sum(min(out.count(t), want.count(t)) for t in set(want))
        f1 += 2 * common / (len(out) + len(want)) if common else 0.0
    n = max(1, len(rows))
    return {"cases": len(rows), "exact": round(exact / n, 4), "overlap": round(f1 / n, 4)}


@torch.no_grad()
def writer_answers(model, rows, cfg=CFG) -> list:
    model.eval()
    x, _ = tensors(rows, cfg)
    out = []
    for i in range(0, len(rows), 32):
        got, _ = model.generate(x[i : i + 32], steps=8)
        out += [[t for t in row.tolist()] for row in got]
    model.train()
    return [row[: row.index(0)] if 0 in row else row for row in out]


@torch.no_grad()
def body_answers(path: Path, rows, limit_new: int = 32) -> list:
    """The served Sham 1 line, greedy, in its own chat layout."""
    from checkpoint import load_checkpoint
    from sham_chat import build_chat_example
    from sham_stream import iter_tokens
    from model import SpecialTokens
    from sham_decoding import TEXT_VOCAB_SIZE
    body, _, _ = load_checkpoint(path, map_location="cpu")
    body.train(False)
    out = []
    for q, _ in rows:
        ids, _ = build_chat_example(q, [], max_len=512)
        prompt = ids[:-1]                                    # everything before the answer (the builder closes an empty answer with EOS)
        got = []
        for t in iter_tokens(body, prompt, limit_new, temperature=0.0, text_vocab=TEXT_VOCAB_SIZE, eos_id=SpecialTokens.EOS, stop_ids={SpecialTokens.EOS}):
            if t == SpecialTokens.EOS or t >= TEXT_VOCAB_SIZE:
                break
            got.append(t)
        out.append(got)
    return out


def train(model, rows, seconds: float, start: int, log=print, peak: float = 4e-4, batch: int = 32, save=None) -> tuple[int, float]:
    opt = torch.optim.AdamW(model.parameters(), lr=peak, weight_decay=0.01)
    x, y = tensors(rows)
    t0, step, loss_sum, n = time.time(), start, 0.0, 0
    model.train()
    last_save = t0
    while time.time() - t0 < seconds:
        pick = torch.randint(0, len(rows), (min(batch, len(rows)),))
        for g in opt.param_groups:
            g["lr"] = peak * min(1.0, (step - start + 1) / 200) * (1.0 if step < 20000 else max(0.2, math.sqrt(20000 / step)))
        opt.zero_grad(set_to_none=True)
        loss = model.loss(x[pick], y[pick])
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        opt.step()
        step += 1
        loss_sum += float(loss.detach())
        n += 1
        if n % 200 == 0:
            log(f"step {step} loss {loss_sum / n:.4f} ({time.time() - t0:.0f}s)")
            loss_sum, n = 0.0, 0
        if save and time.time() - last_save > 3600:
            save(step)
            last_save = time.time()
    return step, (loss_sum / n if n else float("nan"))


def gather_pairs(seed: int, log=print) -> list:
    """The line's own sources: the fixed small talk, worked arithmetic (its final number), and the Arabic/English/code dialogues."""
    from sham_chat import SMALLTALK, load_arabic_dialogues
    from sham_reasoning_data import make_problem
    pairs = [(q, fixed.get(q) or answers[i % len(answers)]) for questions, answers, fixed in SMALLTALK for i, q in enumerate(questions)]
    rng = random.Random(seed)
    for _ in range(20000):
        p = make_problem(rng)
        pairs.append((p["question"], p["solution"].rsplit(":", 1)[-1].strip().rstrip(".")))
    try:
        dialogues, _ = load_arabic_dialogues({}, 120000)
        pairs += dialogues
    except Exception as exc:  # noqa: BLE001
        log(f"dialogue sources skipped ({type(exc).__name__}: {str(exc)[:120]})")
    return pairs


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--tokenizer", required=True, help="Sham 1's sham_small_tokenizer.json")
    ap.add_argument("--body", default="", help="the served line (final_merged.pt) to compare with")
    ap.add_argument("--resume", default="", help=f"folder holding {NAME} and history.json of the last session")
    ap.add_argument("--out", required=True)
    ap.add_argument("--hours", type=float, default=8.0)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args(argv)
    from text_tokenizer import ShamTextTokenizer
    tok = ShamTextTokenizer.load(a.tokenizer)
    out_dir = Path(a.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    prev = Path(a.resume) if a.resume else out_dir
    history = json.loads((prev / "history.json").read_text()) if (prev / "history.json").exists() else []
    step = 0
    cfg = dict(CFG, vocab=tok.vocab_size)
    torch.manual_seed(a.seed)
    model = Sham1_TLDM(**cfg)
    if (prev / NAME).exists():
        payload = torch.load(prev / NAME, map_location="cpu", weights_only=True)
        model.load_state_dict(payload["model"])
        step = int(payload["step"])
    train_rows, held = rows_of(gather_pairs(a.seed + step), tok.encode)
    held = held[:300]
    print(f"params {model.count_params() / 1e6:.1f}M, rows: {len(train_rows):,} train, {len(held)} held-out, from step {step}", flush=True)

    def save(at: int):
        torch.save({"cfg": cfg, "model": model.state_dict(), "step": at}, out_dir / NAME)
        (out_dir / "history.json").write_text(json.dumps(history, ensure_ascii=False, indent=1))

    step, loss = train(model, train_rows, a.hours * 3600, step, save=save)
    entry = {"step": step, "loss": round(loss, 4), "rows": len(train_rows), "writer": score(writer_answers(model, held), held)}
    save(step)
    if a.body and Path(a.body).exists():
        try:
            entry["body"] = score(body_answers(Path(a.body), held), held)
        except Exception as exc:  # noqa: BLE001 - the writer's checkpoint is already saved
            entry["body_error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
    history.append(entry)
    save(step)
    print("RESULT", json.dumps(entry, ensure_ascii=False), flush=True)
    return entry


if __name__ == "__main__":
    main()
