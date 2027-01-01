import datetime as dt
import json

from qalam.due import first_due, take_due

NOW = dt.datetime(2027, 1, 1, 9, 0)


def test_times_it_understands():
    assert first_due("2027-01-02 08:30", NOW) == dt.datetime(2027, 1, 2, 8, 30)
    assert first_due("08:30", NOW) == dt.datetime(2027, 1, 2, 8, 30)
    assert first_due("10:00", NOW) == dt.datetime(2027, 1, 1, 10, 0)
    assert first_due("كل صباح", NOW) is None and first_due("25:00", NOW) is None


def test_due_jobs_run_once_or_daily(tmp_path):
    f = tmp_path / "schedule.json"
    f.write_text(json.dumps({"s1": {"when": "2027-01-01 08:00", "task": "مرة", "repeat": ""}, "s2": {"when": "09:00", "task": "يومي", "repeat": "daily"},
                             "s3": {"when": "حين يتيسر", "task": "لا يُخمَّن"}}), encoding="utf-8")
    assert take_due(f, NOW) == ["مرة", "يومي"]
    assert take_due(f, NOW) == []
    assert take_due(f, NOW + dt.timedelta(days=3)) == ["يومي"]
    assert set(json.loads(f.read_text(encoding="utf-8"))) == {"s2", "s3"}


def test_no_file_is_nothing(tmp_path):
    assert take_due(tmp_path / "none.json", NOW) == []
