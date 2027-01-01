"""Abilities open by themselves when the loaded weights pass their exam, and only then."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "serve"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))

import agent_exam
import server
from qalam import self_exam
from qalam.config import tiny_config


def test_only_a_pass_on_these_very_weights_opens_an_ability(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "STATE", tmp_path)
    monkeypatch.delenv("QALAM_AGENT", raising=False)
    engine = server.Engine()
    engine.side = {"sha256": "a"}
    assert not engine.can("agent") and not engine.can("sight")
    engine.exam = {"sha": "a", "agent": {"passed": 15, "total": 20}, "sight": {"passed": 2, "total": 6}}
    assert engine.can("agent") and not engine.can("sight")
    engine.side = {"sha256": "b"}                       # newer weights: examined again before anything is open
    assert not engine.can("agent")


def test_a_model_that_cannot_pass_is_not_examined_to_the_end():
    cfg = tiny_config()
    asked = []
    model = type("M", (), {"cfg": cfg})()

    def generate(stream, n):
        asked.append(1)
        return [cfg.special_id("EOS")]

    r = agent_exam.run(model, lambda t: [1], lambda ids: "", generate=generate, need=self_exam.NEED)
    assert r["total"] == 26 and not self_exam.passed(r) and len(asked) <= 10


def test_newly_published_weights_are_examined_without_a_message(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "STATE", tmp_path)
    engine = server.Engine()
    engine.examines, engine.exam = True, {"sha": "old"}
    loaded = []
    monkeypatch.setattr(engine, "_get", lambda *a, **kw: b'{"sha256": "new"}')
    monkeypatch.setattr(engine, "ensure", lambda: loaded.append(1))
    monkeypatch.setattr(engine, "examine_if_new", lambda: loaded.append(2))
    assert engine.examine_published() and loaded == [1, 2]
    assert not engine.examine_published()               # not asked again within CHECK_S


def test_the_drawing_exam_runs_on_a_real_model_with_its_picture_ids():
    import torch
    from qalam.model import Qalam
    torch.manual_seed(0)
    cfg = tiny_config()
    r = self_exam.draw(Qalam(cfg), lambda t: [1, 2], lambda name: None)          # a set of allowed ids used to raise here
    assert r["total"] == 6 and r["passed"] == 0
