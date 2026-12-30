"""Qalam practises on problems whose answer can be CHECKED (qalam/star.py, built and never called by any training until 2026-12-30): it writes several attempts at each,
a checker that is not the model keeps the ones that end in the right answer, and those attempts, in its own words, join this round's reasoning rows. A model that solves
nothing adds nothing (the pass rate is written down either way); the round's own gate still judges what training on them does."""
from __future__ import annotations

import random
import re

import torch

import think_data
from qalam.data import chat_example
from qalam.star import rejection_round

_ANSWER = re.compile(r"ANSWER:\s*(-?\d+(?:\.\d+)?)")


def answer_of(text: str) -> str | None:
    found = _ANSWER.findall(text)
    return found[-1] if found else None


def practise(model, cfg, encode, decode, rng: random.Random, tasks: int = 8, attempts: int = 4, max_new: int = 120) -> tuple[list, dict]:
    """-> ([(ids, loss_mask)] of the verified attempts, {"tasks", "solved", "pass_at_1", "pass_at_n"})."""
    wanted: dict[str, str] = {}
    for i in range(tasks):
        task, ideal = think_data.reasoning_pair(rng, i % 2 == 0)
        right = answer_of(ideal)
        if right is not None:
            wanted[task] = right
    device = next(model.parameters()).device
    end = cfg.special_id("EOS")

    def write(task: str, i: int) -> str:
        ids = chat_example(cfg, encode, "", [("user", task)])[0] + [cfg.special_id("ASSISTANT")]
        if len(ids) + 2 >= cfg.max_seq:
            return ""
        out = model.generate(torch.tensor([ids], device=device), max_new, temperature=0.4 + 0.2 * i, top_p=0.95, seed=rng.randrange(1 << 30),
                             allowed=cfg.text_and_end_ids(), stop_id=end)[0].tolist()
        return decode([t for t in out if t < cfg.text_vocab])

    got = rejection_round(write, lambda task, text: answer_of(text) == wanted[task], list(wanted), n=attempts)
    rows = [chat_example(cfg, encode, "", [("user", t), ("assistant", a)]) for t, a in got["pairs"]]
    return rows, {"tasks": got["tasks"], "solved": len(got["pairs"]), "pass_at_1": round(got["pass_at_1"], 3), "pass_at_n": round(got["pass_at_n"], 3)}
