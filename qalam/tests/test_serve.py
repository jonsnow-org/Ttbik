"""Qalam's inference server (serve/server.py): lazy, key-guarded, serves the newest published checkpoint, refuses a second caller politely."""
import hashlib
import hmac
import importlib.util
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import torch

from qalam.checkpoint import save_checkpoint
from qalam.config import tiny_config
from qalam.model import Qalam
from qalam.tokenizer import QalamTokenizer

SERVE = Path(__file__).resolve().parents[1] / "serve" / "server.py"


def _load_server(tmp_path, seed="s3cret"):
    rel = tmp_path / "release"
    rel.mkdir()
    torch.manual_seed(0)
    cfg = tiny_config()
    model = Qalam(cfg)
    save_checkpoint(rel / "ckpt.pt", model, 7, meta={"why": "test"})
    QalamTokenizer.train(["hello world qalam"] * 20, vocab_size=300).save(rel / "tokenizer.json")
    spec = importlib.util.spec_from_file_location("qalam_server_under_test", SERVE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.BASE = rel.as_uri()
    mod.STATE = tmp_path / "state"
    mod.SEED = seed
    mod.ENGINE = mod.Engine()
    return mod, rel


def _serve(mod):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), mod.H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def _post(url, body, key=None):
    req = urllib.request.Request(url + "/chat", data=json.dumps(body).encode(), headers={"content-type": "application/json", **({"authorization": f"Bearer {key}"} if key else {})})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_lazy_guarded_and_answers_from_the_published_checkpoint(tmp_path):
    mod, _ = _load_server(tmp_path)
    srv, url = _serve(mod)
    try:
        h = json.loads(urllib.request.urlopen(url + "/health", timeout=10).read())
        assert h["phase"] == "idle" and h["loaded"] is False and h["step"] is None       # nothing loaded or downloaded until somebody asks
        assert not (tmp_path / "state").exists()
        key = hmac.new(b"s3cret", b"model-token:qalam", hashlib.sha256).hexdigest()
        assert _post(url, {"text": "hello"})[0] == 401
        assert _post(url, {"text": "hello"}, key="wrong")[0] == 401
        assert _post(url, {"text": "  "}, key=key)[0] == 400
        code, r = _post(url, {"text": "hello", "max_new": 5, "temperature": 0}, key=key)
        assert code == 200 and r["ok"] and r["step"] == 7 and r["new_tokens"] >= 1 and isinstance(r["reply"], str)
        h = json.loads(urllib.request.urlopen(url + "/health", timeout=10).read())
        assert h["phase"] == "ready" and h["loaded"] and h["step"] == 7
        assert (tmp_path / "state" / "ckpt.pt").exists()
    finally:
        srv.shutdown()


def test_a_newer_round_replaces_the_model_and_a_busy_host_says_so(tmp_path):
    mod, rel = _load_server(tmp_path)
    mod.CHECK_S = 0
    key = hmac.new(b"s3cret", b"model-token:qalam", hashlib.sha256).hexdigest()
    srv, url = _serve(mod)
    try:
        assert _post(url, {"text": "hello", "max_new": 2}, key=key)[1]["step"] == 7
        torch.manual_seed(1)
        save_checkpoint(rel / "ckpt.pt", Qalam(tiny_config()), 9, meta={"why": "round 2"})      # the next training round publishes
        assert _post(url, {"text": "hello", "max_new": 2}, key=key)[1]["step"] == 9
        taken = [mod.ENGINE.slots.acquire() for _ in range(mod.SLOTS)]                           # every slot is writing an answer for somebody else
        try:
            code, r = _post(url, {"text": "hello"}, key=key)
        finally:
            for _ in taken:
                mod.ENGINE.slots.release()
        assert code == 429 and "busy" in r["error"]
    finally:
        srv.shutdown()


def test_no_key_configured_refuses_chat(tmp_path):
    mod, _ = _load_server(tmp_path, seed="")
    srv, url = _serve(mod)
    try:
        assert _post(url, {"text": "hello"}, key="anything")[0] == 503
    finally:
        srv.shutdown()


def test_several_users_are_answered_at_the_same_time_by_one_server(tmp_path):
    """The owner's rule: many users on ONE server. Three requests overlap in time (a slow fake generate proves it); a fourth waits for a free slot."""
    import time
    mod, _ = _load_server(tmp_path)
    key = hmac.new(b"s3cret", b"model-token:qalam", hashlib.sha256).hexdigest()
    srv, url = _serve(mod)
    try:
        assert _post(url, {"text": "hello", "max_new": 2}, key=key)[0] == 200          # loads the weights once
        batcher = mod.ENGINE._batcher(mod.ENGINE.model)      # the shared decode step all answers go through
        real = batcher.generate
        seen = {"now": 0, "max": 0}
        guard = threading.Lock()

        def slow(*a, **k):
            with guard:
                seen["now"] += 1
                seen["max"] = max(seen["max"], seen["now"])
            time.sleep(0.6)
            try:
                return real(*a, **k)
            finally:
                with guard:
                    seen["now"] -= 1
        batcher.generate = slow
        out = []
        ts = [threading.Thread(target=lambda: out.append(_post(url, {"text": "hello", "max_new": 2}, key=key)[0])) for _ in range(mod.SLOTS)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        assert out == [200] * mod.SLOTS
        assert seen["max"] == mod.SLOTS            # they really overlapped
    finally:
        srv.shutdown()


def test_the_served_agent_delegates_to_a_child_and_refuses_commands(tmp_path):
    mod, _ = _load_server(tmp_path)
    eng = mod.ENGINE
    eng.ensure()
    cfg, tok = eng.model.cfg, eng.tok
    sp = cfg.special_id
    call = lambda body: [sp("TOOL_BEGIN")] + tok.encode(body) + [sp("TOOL_END")]
    # parent delegates, child answers, parent tries a command (not offered), parent answers
    script = [call('delegate {"task": "say hello", "tools": ["think"], "budget": 2}'), tok.encode("hello world") + [sp("EOS")],
              call('computer_run {"command": "ls"}'), tok.encode("qalam") + [sp("EOS")]]
    seen = []

    class Scripted:
        def generate(self, prefix, max_new, **kw):
            seen.append(prefix[0].tolist())
            return torch.tensor([script[len(seen) - 1]])

    eng._batcher = lambda model: Scripted()
    reply, written, used, paused = eng._agent(eng.model, tok, tok.encode("hi"), 16, 0.0, 0.9, None)
    assert seen[0][0] == sp("USER") and seen[0][-1] == sp("ASSISTANT")          # the trained chat layout
    assert used == ["delegate"] and reply == "qalam" and len(seen) == 4
    assert written == sum(len(x) for x in script)
