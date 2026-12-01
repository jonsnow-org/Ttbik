"""Nova's own node in the terminal mesh (owner t116u, 2026-12-02): Nova's Studio joins ONE mesh, its own (`nova1`, the same one Nova's users' devices join), with its OWN key.
Nothing is shared with any other model: another model's mesh has another name and another key; a lesson, a peer or a job of another mesh never reaches Nova.

What it gives Nova (all optional, all off with NOVA_MESH=0, and every failure leaves Nova working exactly as without it):
  * recall: a task that Nova (or a peer, re-vetted here) already solved with a command that really worked is answered with that command and ZERO model calls (the head is not even read);
  * knowledge out: a command that ran successfully for a task with nothing personal in it is published as a signed lesson (mesh_net does the secret/PII screen again);
  * experience: every finished head turn is written, redacted, to Nova's own log. `pending()` is what `nova_self_train.choose_work` reads to decide that Nova has enough verified runs to read alone;
  * idle compute: the node serves pure, verifiable jobs only (never a command for anybody, never proposals: the same weights serve the users).
A peer never runs anything here and nothing of Nova's files or outputs leaves the Studio. The command a lesson carries still goes through the owner's deny list and Nova's confirmations in the app.
"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
MESH_NAME = os.environ.get("NOVA_MESH_NAME", "nova1")
DEFAULT_URL = "https://sham-mesh.jonsnowx1r.workers.dev"          # the one relay (it runs nothing); meshes on it are separated by name and key
SCHEMA = "nova.session_experience.v1"
_STATE: dict = {"net": None, "error": "", "relay": ""}
_START = threading.Lock()
_LOG = threading.Lock()

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE = re.compile(r"(?<!\d)(?:\+?\d[\d\s().-]{7,}\d)")
IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
SECRET = re.compile(r"(?i)\b(api[_-]?key|token|secret|password|passwd|bearer|authorization)\b\s*[:=]\s*\S+")
TOKENISH = re.compile(r"\b(?:sk|ghp|gho|ghu|ghs|ghr|xox[baprs]|ya29|eyJ)[A-Za-z0-9_\-.=]{8,}\b")


def enabled() -> bool:
    return os.environ.get("NOVA_MESH", "1").strip() != "0"


def _root() -> Path:
    return Path("/mnt/workspace/nova_mesh") if Path("/mnt/workspace").is_dir() else HERE / "nova_mesh_data"


def experience_path() -> Path:
    raw = (os.environ.get("NOVA_TLDM_EXPERIENCE") or "").strip()
    if raw:
        return Path(raw)
    return Path("/mnt/workspace/nova_tldm_experience/sessions.jsonl") if Path("/mnt/workspace").is_dir() else HERE / "nova_tldm_experience" / "sessions.jsonl"


def redact(text: str, limit: int = 1500) -> str:
    s = (text or "").replace("\x00", "")
    for rx, to in ((SECRET, "[secret]"), (TOKENISH, "[token]"), (EMAIL, "[email]"), (IPV4, "[ip]"), (PHONE, "[phone]")):
        s = rx.sub(to, s)
    return s[:limit]


def record_experience(task: str, command: str, ok: bool, result: str = "", secs: float = 0.0, via: str = "model") -> bool:
    """One redacted JSON line per finished head turn: no user id, session id, name, e-mail, address or secret. Unverified rows carry verified=false so training skips them."""
    p = experience_path()
    row = {"schema": SCHEMA, "model": "nova", "verified": bool(ok), "success": bool(ok), "task": redact(task, 600), "ref_reply": redact(command, 600),
           "result_head": redact(result, 300), "secs": round(float(secs), 2), "via": via, "at": int(time.time())}
    try:
        with _LOG:
            p.parent.mkdir(parents=True, exist_ok=True)
            with p.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return True
    except OSError:
        return False


def pending(path: Path | None = None) -> int:
    """How many verified rows wait for Nova's next reading round (read by nova_self_train: state['reading_pending'])."""
    p = path or experience_path()
    try:
        with p.open(encoding="utf-8") as f:
            return sum(1 for line in f if '"verified": true' in line)
    except OSError:
        return 0


def _paths() -> None:
    for p in (HERE / "terminal", HERE.parent / "terminal"):
        if p.is_dir() and str(p) not in sys.path:
            sys.path.insert(0, str(p))


class _LessonTerm:
    """The node's 'terminal' for vetting lessons only (strict book policy). It never runs anything."""

    def __init__(self, folder: Path):
        from sandbox_terminal import SandboxTerminal
        folder.mkdir(parents=True, exist_ok=True)
        self._v = SandboxTerminal(workdir=str(folder))
        self.dir, self.task, self.log_path = str(folder), "", None

    def vet(self, command: str):
        return self._v.vet(command)

    def run(self, command: str, confirm: bool = False):
        from sandbox_terminal import Result
        return Result(command, False, "", 126, refused="Nova's mesh node never runs commands itself")


def _relay_url(MN) -> str:
    for url in [u for u in (os.environ.get("NOVA_MESH_URL"), DEFAULT_URL, os.environ.get("NOVA_MESH_FALLBACK_URL") or "https://89-168-89-15.sslip.io/api/mesh") if u]:
        try:
            import urllib.request
            with urllib.request.urlopen(urllib.request.Request(url.rstrip("/") + f"/m/{MESH_NAME}/health", headers=MN.UA), timeout=12) as r:
                if r.status == 200:
                    _STATE["relay"] = url
                    return url
        except Exception:
            continue
    return os.environ.get("NOVA_MESH_URL") or DEFAULT_URL


def _net():
    with _START:
        if _STATE.get("net") is not None:
            return _STATE["net"]
        _paths()
        from mesh import Node
        from mesh_crypto import Identity
        import mesh_net as MN
        ident = Identity.load_or_create(str(_root() / "node.key"))
        node = Node(ident.id, _LessonTerm(_root() / "vet"), lambda task: None, slots=1)
        relay = MN.RelayClient(_relay_url(MN), MESH_NAME, ident)
        net = MN.NetMesh(node, ident, relay, serve_peers=False, serve_jobs=True, propose_timeout=12.0).start()
        _STATE.update(net=net, error="")
        return net


def start_presence() -> bool:
    """Join at Studio start-up in a daemon thread (never blocks, never raises). NOVA_MESH=0 or NOVA_MESH_PRESENCE=0 turns it off."""
    if not enabled() or os.environ.get("NOVA_MESH_PRESENCE", "1").strip() == "0":
        return False

    def go():
        try:
            _net()
        except Exception as exc:  # noqa: BLE001
            _STATE["error"] = f"{type(exc).__name__}: {exc}"[:200]
    threading.Thread(target=go, daemon=True, name="nova-mesh-presence").start()
    return True


def recall(task: str):
    """-> the command of a verified lesson for this task (own or the mesh's, re-vetted), or None. Never raises; None when the node is not up."""
    net = _STATE.get("net")
    if net is None or not enabled():
        return None
    try:
        first = (task or "").split("\n", 1)[0].strip()
        ls = net.me.recall(first) or net._mesh_recall(net.me, first)
        return ls.command if ls is not None else None
    except Exception:  # noqa: BLE001
        return None


def publish(task: str, command: str) -> None:
    """Signed lesson, only after a successful run, only when the task has nothing personal in it. Never raises."""
    net = _STATE.get("net")
    if net is None or not enabled() or not task or not command:
        return
    try:
        net._publish((task or "").split("\n", 1)[0].strip(), command)
    except Exception:  # noqa: BLE001
        pass


def wrap_writer(writer):
    """The head's writer with recall in front: on a fresh turn (no history) a known lesson answers at once; every other call goes to the head unchanged."""
    def w(message, hist):
        if not hist:
            cmd = recall(message)
            if cmd:
                _STATE["last_via"] = "recall"
                return "$ " + cmd
        _STATE["last_via"] = "model"
        return writer(message, hist)
    for attr in ("hints", "mode"):
        if hasattr(writer, attr):
            setattr(w, attr, getattr(writer, attr))
    return w


def status() -> dict:
    net = _STATE.get("net")
    if net is None:
        return {"enabled": enabled(), "online": False, "error": _STATE.get("error", ""), "experience_pending": pending()}
    return {"enabled": True, "online": bool(net.online), "mesh": MESH_NAME, "node": net.ident.id[:12], "peers": len(net.nodes) - 1, "lessons": len(net.pool),
            "stats": dict(net.stats), "experience_pending": pending()}
