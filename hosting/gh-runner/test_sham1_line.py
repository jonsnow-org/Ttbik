"""The host serves a newer published Sham 1 step (2026-12-27: it kept the old file because it downloaded only when nothing was on disk)."""
import importlib.util
import os
import sys
from pathlib import Path

os.environ.setdefault("HOST_MODEL", "sham1")
_argv = sys.argv
sys.argv = ["host.py", "sham1"]
_spec = importlib.util.spec_from_file_location("host_line", Path(__file__).with_name("host.py"))
host = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(host)
sys.argv = _argv


def test_a_newer_step_is_fetched_and_the_same_one_is_not(tmp_path):
    assert host.sham1_line_is_newer(tmp_path, 139184)              # nothing recorded yet
    (tmp_path / "LINE_STEP").write_text("139184")
    assert not host.sham1_line_is_newer(tmp_path, 139184)
    assert host.sham1_line_is_newer(tmp_path, 141000)
    assert not host.sham1_line_is_newer(tmp_path, 0)               # the report could not be read: keep what serves


def test_the_downloaded_report_names_the_step(tmp_path):
    assert host.downloaded_step(tmp_path) == 0
    (tmp_path / "line_report.json").write_text('{"step": 139184, "round": {}}')
    assert host.downloaded_step(tmp_path) == 139184
