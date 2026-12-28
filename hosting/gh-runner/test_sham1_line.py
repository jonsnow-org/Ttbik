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


def test_the_mirror_round_trip_uses_the_hosts_own_token(tmp_path, monkeypatch):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ai-system/supervision"))
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hf-space"))
    import assetcrypt
    import hashlib
    import hmac
    import sham1_line_mirror as M
    monkeypatch.setenv("HOST_TOKEN_SHAM1", hmac.new(b"s3cret", b"model-token:sham1", hashlib.sha256).hexdigest())
    store = tmp_path / "release"
    store.mkdir()
    for name in ("final_merged.pt", "sham_small_tokenizer.json"):
        (tmp_path / name).write_bytes(name.encode() * 100)
        assetcrypt.encrypt_file(str(tmp_path / name), str(store / f"7__{name}.enc"), M.line_key("s3cret"), name)
    monkeypatch.setattr(host.urllib.request, "urlretrieve", lambda url, to: Path(to).write_bytes((store / url.rsplit("/", 1)[1]).read_bytes()))
    out = tmp_path / "out"
    out.mkdir()
    assert host.fetch_mirror(out, {"step": 7, "files": ["final_merged.pt", "sham_small_tokenizer.json"]})
    assert (out / "final_merged.pt").read_bytes() == b"final_merged.pt" * 100 and host.downloaded_step(out) == 7
    monkeypatch.setenv("HOST_TOKEN_SHAM1", "another")
    bad = tmp_path / "bad"
    bad.mkdir()
    assert not host.fetch_mirror(bad, {"step": 7, "files": ["final_merged.pt"]}) and not list(bad.iterdir())
