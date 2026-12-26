import io
import os

os.environ.setdefault("HOST_ONLY_IMPORT", "1")
import host  # noqa: E402


def _answer(body: bytes):
    return lambda req, timeout=0: io.BytesIO(body)


def _lightning(monkeypatch, model):
    monkeypatch.setattr(host, "HOST_KIND", "lightning")
    monkeypatch.setattr(host, "MODEL", model)
    monkeypatch.setattr(host, "PORT", 7860)
    monkeypatch.setenv("LIGHTNING_CLOUD_SPACE_ID", "01abc")
    monkeypatch.delenv("HOST_TUNNEL", raising=False)


def test_a_public_port_where_the_model_answers_is_used(monkeypatch):
    _lightning(monkeypatch, "shampro")
    assert host.lightning_public_url("t", _answer(b'{"event_id": "e1"}')) == "https://7860-01abc.cloudspaces.litng.ai"
    _lightning(monkeypatch, "qalam")
    assert host.lightning_public_url("t", _answer(b'{"ok": true, "model": "qalam"}')).startswith("https://7860-01abc")


def test_a_sign_in_page_or_no_studio_falls_back_to_the_tunnel(monkeypatch):
    _lightning(monkeypatch, "shampro")
    assert host.lightning_public_url("t", _answer(b"<html>sign in</html>")) == ""
    monkeypatch.delenv("LIGHTNING_CLOUD_SPACE_ID")
    assert host.lightning_public_url("t", _answer(b'{"event_id": "e1"}')) == ""
