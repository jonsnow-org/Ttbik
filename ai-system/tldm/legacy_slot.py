"""The slot every EXISTING weight-writing method of a model takes (owner t125u): `with legacy_slot(root, "legacy:head-train"): ...`. Same file protocol as the model's evolution coordinator
(`<root>/evolve.lock`, one JSON holder with a heartbeat; nova_evolve.Slot / sham_pro_evolve.Slot read and write the same file), so a head training, a LoRA/adapter write, an evolution round and a
donor/reading cycle can never write the same model's weights at once. Dependency-free on purpose (no model code imported); the root is the MODEL'S OWN folder, so two models never share a lock.
Re-entrant inside one thread (evolve_round -> registry.accept). A holder that stopped heartbeating for `ttl` is dead and its slot is taken over. `wait_s` > 0 polls for a busy slot."""
from __future__ import annotations

import contextlib
import json
import os
import socket
import sys
import threading
import time
import uuid

TTL = 6 * 3600
_local = threading.local()


class SlotBusy(RuntimeError):
    pass


def root_for(default: str) -> str:
    """The model's slot root: TLDM_SLOT_ROOT (set by the model's Studio / trainer) else the given folder."""
    return os.environ.get("TLDM_SLOT_ROOT") or default


def _read(path: str):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


@contextlib.contextmanager
def legacy_slot(root: str, name: str, wait_s: float = 0.0, ttl: float = TTL):
    depth = getattr(_local, "held", None)
    if depth is None:
        depth = _local.held = {}
    key = os.path.abspath(root)
    if depth.get(key):
        depth[key] += 1                                            # already ours in this thread
        try:
            yield
        finally:
            depth[key] -= 1
        return
    os.makedirs(root, exist_ok=True)
    path, token = os.path.join(root, "evolve.lock"), uuid.uuid4().hex
    deadline = time.time() + wait_s
    while True:
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"name": name, "token": token, "pid": os.getpid(), "host": socket.gethostname(), "beat": time.time()}, f)
            break
        except FileExistsError:
            cur = _read(path)
            if cur and time.time() - cur.get("beat", 0) >= ttl:
                with contextlib.suppress(OSError):
                    os.remove(path)
                continue
            if time.time() >= deadline:
                raise SlotBusy(f"{(cur or {}).get('name', 'another method')} holds this model's weight slot")
            time.sleep(0.5)
    depth[key] = 1
    stop = threading.Event()

    def beat():
        while not stop.wait(60):
            cur = _read(path)
            if cur and cur.get("token") == token:
                cur["beat"] = time.time()
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(cur, f)

    t = threading.Thread(target=beat, daemon=True)
    t.start()
    try:
        yield
    finally:
        stop.set()
        depth[key] = 0
        cur = _read(path)
        if cur and cur.get("token") == token:
            with contextlib.suppress(OSError):
                os.remove(path)


def root_from_argv(argv, default_dir: str) -> str:
    """For the training scripts: TLDM_SLOT_ROOT, else the folder of their --out file (the model's own artifact folder)."""
    a = list(sys.argv[1:] if argv is None else argv)
    out = next((a[i + 1] for i, x in enumerate(a[:-1]) if x == "--out" and a[i + 1]), "")
    return root_for(os.path.dirname(os.path.abspath(out)) if out else default_dir)
