import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "serve"))

import server


def test_the_host_runs_a_due_task_and_says_the_result_once(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "STATE", tmp_path)
    engine = server.Engine()
    asked = []
    monkeypatch.setattr(engine, "chat", lambda text, *a, **kw: asked.append(text) or {"ok": True, "reply": "تم"})
    folder = engine._user_dir("hands", "u") / ".qalam"
    folder.mkdir(parents=True)
    (folder / "schedule.json").write_text(json.dumps({"s1": {"when": "2027-01-01 08:00", "task": "راجع الطلبات", "repeat": ""}}), encoding="utf-8")
    assert engine.run_due(dt.datetime(2027, 1, 1, 9, 0)) == 1 and asked == ["راجع الطلبات"]
    assert engine.run_due(dt.datetime(2027, 1, 1, 9, 1)) == 0
    said = engine.take_results("u")
    assert "راجع الطلبات" in said and "تم" in said and engine.take_results("u") == ""
    assert engine.take_results("other") == ""
