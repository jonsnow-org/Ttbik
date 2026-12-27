"""A quick tunnel outlives a host restart on a box that stays up, and the next host adopts it instead of asking Cloudflare again (429s, 2026-12-27)."""
import os
import subprocess
import time

os.environ.setdefault("HOST_ONLY_IMPORT", "1")
import host  # noqa: E402


def _box(monkeypatch, tmp_path, port=7860):
    work = tmp_path / "work" / "shampro"
    work.mkdir(parents=True)
    monkeypatch.setattr(host, "WORK", work)
    monkeypatch.setattr(host, "PORT", port)
    monkeypatch.setattr(host, "KEEP_TUNNEL", True)
    fake = work / "cloudflared"
    fake.write_text("#!/bin/sh\nsleep 60\n")
    fake.chmod(0o755)
    return work, fake


def _start(fake, port=7860):
    p = subprocess.Popen([str(fake), "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"])
    time.sleep(0.3)
    return p


def test_a_live_tunnel_of_the_earlier_host_is_adopted(monkeypatch, tmp_path):
    work, fake = _box(monkeypatch, tmp_path)
    p = _start(fake)
    try:
        host.remember_tunnel(p.pid, "https://a-b-c.trycloudflare.com")
        got = host.adopt_tunnel()
        assert got and got[1] == "https://a-b-c.trycloudflare.com"
        assert got[0].poll() is None
        got[0].terminate()
        p.wait(timeout=5)
        assert got[0].poll() == 0
    finally:
        p.kill()


def test_a_dead_or_foreign_tunnel_is_not_adopted(monkeypatch, tmp_path):
    work, fake = _box(monkeypatch, tmp_path)
    p = _start(fake, port=7865)          # another model's port
    try:
        host.remember_tunnel(p.pid, "https://x.trycloudflare.com")
        assert host.adopt_tunnel() is None
        assert not (work / "tunnel.json").exists()
    finally:
        p.kill()
    host.remember_tunnel(999999, "https://x.trycloudflare.com")
    assert host.adopt_tunnel() is None


def test_strays_of_this_model_are_stopped_before_a_new_tunnel(monkeypatch, tmp_path):
    work, fake = _box(monkeypatch, tmp_path)
    mine, other = _start(fake), _start(fake, port=7865)
    try:
        assert host.stop_stray_tunnels() == 1
        mine.wait(timeout=5)
        assert other.poll() is None
    finally:
        mine.kill(); other.kill()


def test_off_the_persistent_box_nothing_is_kept(monkeypatch, tmp_path):
    work, fake = _box(monkeypatch, tmp_path)
    monkeypatch.setattr(host, "KEEP_TUNNEL", False)
    host.remember_tunnel(os.getpid(), "https://x.trycloudflare.com")
    assert not (work / "tunnel.json").exists() and host.adopt_tunnel() is None


def test_the_studio_id_can_come_from_the_file(monkeypatch, tmp_path):
    work, _ = _box(monkeypatch, tmp_path)
    monkeypatch.delenv("LIGHTNING_CLOUD_SPACE_ID", raising=False)
    assert host.studio_space_id() == ""
    (work.parent / "space_id").write_text("01m8abc\n")
    assert host.studio_space_id() == "01m8abc"
    (work.parent / "space_id").write_text("../etc")
    assert host.studio_space_id() == ""
