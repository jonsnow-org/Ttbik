"""The training round moves on through Wikipedia instead of re-reading the first articles every time."""
import importlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load(monkeypatch, tmp_path, **env):
    monkeypatch.setenv("QALAM_STATE", str(tmp_path))
    for k in ("QALAM_OFFSET", "QALAM_ARTICLES"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    sys.path.insert(0, str(ROOT / "train"))
    sys.modules.pop("selfimprove", None)
    return importlib.import_module("selfimprove")


def test_offset_advances_with_the_ledger(monkeypatch, tmp_path):
    si = _load(monkeypatch, tmp_path)
    assert si.data_offset() == 1500                              # no ledger yet: the first round after the pre-training slices' articles 0..1500
    (tmp_path / "selfimprove_ledger.jsonl").write_text("\n".join(json.dumps({"i": i}) for i in range(6)) + "\n", encoding="utf-8")
    assert si.data_offset() == 1500 * 7                          # six rounds done: the seventh reads the next block
    assert si.data_offset() != 0


def test_offset_can_be_fixed(monkeypatch, tmp_path):
    si = _load(monkeypatch, tmp_path, QALAM_OFFSET="12345")
    assert si.data_offset() == 12345
