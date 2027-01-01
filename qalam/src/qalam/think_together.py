"""Qalam thinks with its children, only when it is solving something (owner 2027-01-01: adaptive, and the parent and children take part in thinking).

Qalam's worked solutions end with «ANSWER: …» (think_data.py). An ordinary reply carries no such line and is sent as it is: no extra cost. When the parent's
first answer does carry one, child drafts solve the question again, together in the batcher's one pass, and the result most of them reach wins. It opens only
for weights where this gets more problems right than answering once (`exam`), and closes again otherwise.
"""
from __future__ import annotations

import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

_MARK = re.compile(r"(?:ANSWER|Answer|الناتج)\s*:\s*([^\n]+)")
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
CHILDREN = 3            # besides the parent
NEED_GAIN = 2           # more problems right than one answer alone, out of the exam's


def final(text: str) -> str | None:
    found = _MARK.findall(str(text or "").translate(_DIGITS))
    if not found:
        return None
    return found[-1].strip().rstrip(".。!؟?،, ").strip() or None


def solve(first: str, write, children: int = CHILDREN) -> str:
    """`first` is the parent's answer; `write(temperature) -> str` solves the same question once more."""
    mine = final(first)
    if mine is None:
        return first

    def child(i: int) -> str:
        try:
            return write(0.5 + 0.2 * i) or ""
        except Exception:  # noqa: BLE001 - one child failing does not lose the others
            return ""

    with ThreadPoolExecutor(max(1, children)) as pool:
        drafts = [first, *pool.map(child, range(children))]
    votes = Counter(f for f in map(final, drafts) if f is not None)
    best, agreed = votes.most_common(1)[0]
    if agreed < 2 or best == mine:
        return first
    return next(d for d in drafts if final(d) == best)


def exam(write, problems: list[tuple[str, str]]) -> dict:
    """write(question, temperature) -> str. Right answers when thinking together against right answers alone, on the same problems."""
    alone = together = 0
    for question, truth in problems:
        try:
            first = write(question, 0.0)
            alone += final(first) == truth
            together += final(solve(first, lambda t: write(question, t))) == truth
        except Exception:  # noqa: BLE001 - a problem that breaks is a wrong answer
            pass
    return {"direct": alone, "passed": together, "total": len(problems)}


def passed(result: dict | None) -> bool:
    return bool(result) and result.get("passed", 0) >= result.get("direct", 0) + NEED_GAIN


def problems(n: int = 20, seed: str = "think-exam") -> list[tuple[str, str]]:
    import random

    import think_data  # from train/
    rng = random.Random(seed)
    out = []
    for i in range(n):
        question, worked = think_data.reasoning_pair(rng, i % 2 == 0)
        out.append((question, final(worked) or ""))
    return out
