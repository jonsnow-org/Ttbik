import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "ops"))
import training_watch as W

NOW = datetime(2027, 1, 2, tzinfo=timezone.utc)


def run(conclusion="success", status="completed", at="2027-01-01T00:00:00Z"):
    return {"status": status, "conclusion": conclusion, "created_at": at}


def test_overdue_work_is_started_and_running_work_is_left_alone():
    assert W.due([run()], NOW, 7) and not W.due([run()], NOW, 30) and W.due([], NOW, 7)
    assert not W.due([run(status="in_progress", conclusion=None), run()], NOW, 7)


def test_three_failures_in_a_row_are_reported_and_one_success_clears_it():
    assert W.broken([run("failure"), run("skipped"), run("cancelled"), run("timed_out")])
    assert not W.broken([run("failure"), run("success"), run("failure"), run("failure")])
    assert not W.broken([run("failure")] * 2)


def test_every_watched_workflow_exists_and_can_be_dispatched():
    folder = Path(__file__).resolve().parents[2] / ".github" / "workflows"
    for name in (*W.WATCHED, *W.REPORT_ONLY):
        assert "workflow_dispatch" in (folder / name).read_text(encoding="utf-8"), name
