import random
import sys
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))

import self_practice as P
from qalam.config import tiny_config
from qalam.model import Qalam


def test_only_attempts_the_checker_accepts_become_rows(monkeypatch):
    cfg = tiny_config()
    torch.manual_seed(0)
    model = Qalam(cfg)
    encode = lambda t: list(t.encode("utf-8"))[:60]                  # byte ids are real ids in every config
    nothing, stats = P.practise(model, cfg, encode, lambda ids: "لا أعرف", random.Random(1), tasks=3, attempts=2, max_new=4)
    assert nothing == [] and stats == {"tasks": 3, "solved": 0, "pass_at_1": 0.0, "pass_at_n": 0.0}
    monkeypatch.setattr(P.think_data, "reasoning_pair", lambda r, ar: (f"task {r.randrange(10**9)}", "[plan] x\nANSWER: 7"))
    rows, stats = P.practise(model, cfg, encode, lambda ids: "2+5\nANSWER: 7", random.Random(1), tasks=3, attempts=2, max_new=4)
    assert stats["solved"] == 3 and len(rows) == 3 and all(len(ids) == len(mask) and sum(mask) > 0 for ids, mask in rows)
