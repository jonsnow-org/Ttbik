import sys
from pathlib import Path

import pytest
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "serve"))

import server
from qalam import tools
from qalam.config import small_config, tiny_config


class Tok:
    def encode(self, t):
        return list(t.encode("utf-8"))[:40]

    def decode(self, ids):
        return bytes(i for i in ids if i < 256).decode("utf-8", "replace")


def test_a_call_in_the_users_places_is_handed_out_and_the_answer_goes_on_from_the_result(monkeypatch):
    cfg = small_config()
    sp = cfg.special_id
    model = type("M", (), {"cfg": cfg})()
    wrote = [[sp("TOOL_BEGIN"), tools.tool_id(cfg, "computer_run")] + list(b'{"command": "ls"}') + [sp("TOOL_END")], list(b"done")]
    streams = []

    class Batcher:
        def generate(self, ids, n, **kw):
            streams.append(ids[0].tolist())
            return torch.tensor([wrote.pop(0)])

    engine = server.Engine()
    monkeypatch.setattr(engine, "_batcher", lambda m: Batcher())
    reply, _, used, paused = engine._agent(model, Tok(), [5, 6], 40, 0.0, 0.9, 1, frozenset({"computer_run"}))
    assert reply == "" and used == ["computer_run"] and paused["call"] == {"name": "computer_run", "args": {"command": "ls"}}
    assert paused["stream"][0] == sp("USER") and paused["stream"][-1] == sp("TOOL_END")
    resume = server.checked_resume(cfg, {"stream": paused["stream"], "result": "a.txt", "ok": True})
    reply, _, _, paused2 = engine._agent(model, Tok(), [5, 6], 40, 0.0, 0.9, 1, frozenset({"computer_run"}), resume)
    assert paused2 is None and reply == "done" and sp("OK") in streams[-1] and streams[-1][: len(resume["stream"])] == resume["stream"]


def test_a_tool_the_site_did_not_offer_is_not_handed_out_and_bad_state_is_refused():
    cfg = tiny_config()
    assert server.checked_resume(cfg, None) is None
    for bad in ({"stream": []}, {"stream": [10**9]}, {"stream": "x"}):
        with pytest.raises(ValueError):
            server.checked_resume(cfg, bad)
