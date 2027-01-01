"""Files on the served Qalam: made in the user's own folder, returned with the answer, nothing outside it, no machine program for a user."""
import base64
import sys
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "serve"))

import server
from qalam import tools
from qalam.config import small_config


class Tok:
    def encode(self, t):
        return list(t.encode("utf-8"))[:40]

    def decode(self, ids):
        return bytes(i for i in ids if i < 256).decode("utf-8", "replace")


def _run(monkeypatch, tmp_path, calls):
    cfg = small_config()
    sp = cfg.special_id
    wrote = [[sp("TOOL_BEGIN"), tools.tool_id(cfg, name)] + list(body.encode()) + [sp("TOOL_END")] for name, body in (c.split(" ", 1) for c in calls)] + [list(b"done")]

    class Batcher:
        def generate(self, ids, n, **kw):
            return torch.tensor([wrote.pop(0)])

    engine = server.Engine()
    monkeypatch.setattr(engine, "_batcher", lambda m: Batcher())
    made: list = []
    engine._agent(type("M", (), {"cfg": cfg})(), Tok(), [5, 6], 400, 0.0, 0.9, 1, frozenset(), notes=tmp_path / "u", made=made)
    return made


def test_a_document_and_a_page_are_made_and_returned(monkeypatch, tmp_path):
    made = _run(monkeypatch, tmp_path, ['file_write {"path": "site/index.html", "content": "<h1>hi</h1>"}',
                                        'doc_create {"path": "r.docx", "blocks": [{"type": "paragraph", "text": "x"}]}'])
    names = {f["name"] for f in made}
    assert names == {"index.html", "r.docx"}
    assert base64.b64decode(next(f for f in made if f["name"] == "index.html")["b64"]) == b"<h1>hi</h1>"


def test_a_users_media_conversion_and_escape_are_refused(monkeypatch, tmp_path):
    made = _run(monkeypatch, tmp_path, ['file_write {"path": "../x.txt", "content": "no"}', 'file_write {"path": "a.mp4", "content": "no"}',
                                        'file_convert {"path": "a.mp4", "to": "mp3"}'])
    assert [f["name"] for f in made] == ["a.mp4"] and not (tmp_path / "u" / "x.txt").exists()
