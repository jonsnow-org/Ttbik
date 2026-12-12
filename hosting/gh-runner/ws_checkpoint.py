"""Workspace checkpoints of Sham Pro's computer hub (owner 2026-12-12, idea taken from LangBot's sandbox «checkpoint / hibernation»).

The hub runs on a GitHub runner that is replaced every ~6 hours, and every session's files (code Sham Pro wrote, repositories it cloned and edited) died with it. Here host.py (which holds the
secrets; the hub process itself has none) saves each CHANGED session folder every few minutes as an AES-GCM encrypted tar.gz release asset `ws__<session digest>.tgz.enc` of the release
`sham-pro-enc`, and restores them before the next hub starts. Nothing here can stop the hub: every failure is logged and skipped.

What is archived: regular files and folders of <box>/<digest>/home, minus caches / dependency folders (node_modules ...), files over 25 MB, and anything past 300 MB per session. Symlinks are never followed
or stored, except the checkout link the hub itself makes into its local-disk store (<fast>/<digest>), whose content is stored where the link was. Restore never trusts the archive: names with `..` or an absolute path,
links and special files are refused."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "hf-space"))

RELEASE = "sham-pro-enc"
PREFIX = "ws__"
SKIP_DIRS = {"node_modules", ".next", ".cache", ".npm", "__pycache__", ".venv", "venv", ".tmp", ".gradle", ".cargo", "target", ".pytest_cache"}
MAX_FILE = 25 * 2**20
MAX_TOTAL = 300 * 2**20
INTERVAL_S = 300
KEEP_RESTORE = 30


class TooBig(Exception):
    pass


def _walk(src: Path, rel: str, out: list, total: list, fast_link_root: Path | None) -> None:
    """Collect (path, arcname, is_dir) of regular files and folders under src; never follows a link except the hub's own checkout link."""
    try:
        entries = sorted(os.scandir(src), key=lambda e: e.name)
    except OSError:
        return
    for e in entries:
        arc = f"{rel}/{e.name}" if rel else e.name
        try:
            if e.is_symlink():
                target = Path(os.path.realpath(e.path))
                if fast_link_root is not None and e.is_dir(follow_symlinks=True) and (target == fast_link_root or fast_link_root in target.parents) and e.name not in SKIP_DIRS:
                    out.append((e.path, arc, True))
                    _walk(target, arc, out, total, None)       # the checkout store: stored under the link's name, no further links followed
                continue
            if e.is_dir(follow_symlinks=False):
                if e.name in SKIP_DIRS:
                    continue
                out.append((e.path, arc, True))
                _walk(Path(e.path), arc, out, total, fast_link_root)
            elif e.is_file(follow_symlinks=False):
                size = e.stat(follow_symlinks=False).st_size
                if size > MAX_FILE:
                    continue
                total[0] += size
                if total[0] > MAX_TOTAL:
                    raise TooBig()
                out.append((e.path, arc, False))
        except OSError:
            continue


def collect(home: Path, fast_home: Path | None = None) -> list:
    out: list = []
    _walk(home, "", out, [0], fast_home)
    return out


def signature(items: list) -> str:
    h = hashlib.sha256()
    for path, arc, is_dir in items:
        try:
            st = os.stat(path, follow_symlinks=False)
            h.update(f"{arc}|{int(is_dir)}|{st.st_size}|{st.st_mtime_ns}\n".encode())
        except OSError:
            continue
    return h.hexdigest()


def build_archive(items: list, dest: str) -> int:
    """tar.gz of the collected items; returns the archive size."""
    with tarfile.open(dest, "w:gz", compresslevel=6) as tar:
        for path, arc, is_dir in items:
            try:
                info = tar.gettarinfo(path, arcname=arc)
            except OSError:
                continue
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            if is_dir:
                info.mode = 0o755
                tar.addfile(info)
            else:
                info.mode = 0o755 if info.mode & 0o111 else 0o644
                try:
                    with open(path, "rb") as f:
                        tar.addfile(info, f)
                except OSError:
                    continue
    return os.path.getsize(dest)


def safe_extract(archive: str, home: Path) -> int:
    """Extract only plain files and folders whose names stay inside `home`. Returns the number of files written."""
    home.mkdir(parents=True, exist_ok=True)
    base = home.resolve()
    written = 0
    with tarfile.open(archive, "r:gz") as tar:
        for m in tar:
            name = m.name
            if not name or name.startswith("/") or ".." in Path(name).parts:
                continue
            target = (base / name).resolve()
            if target != base and base not in target.parents:
                continue
            if m.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif m.isreg():
                target.parent.mkdir(parents=True, exist_ok=True)
                f = tar.extractfile(m)
                if f is None:
                    continue
                with open(target, "wb") as out:
                    while True:
                        chunk = f.read(1 << 20)
                        if not chunk:
                            break
                        out.write(chunk)
                os.chmod(target, 0o755 if m.mode & 0o111 else 0o644)
                written += 1
    return written


# ---------------------------------------------------------------- release I/O (injectable for tests)
def _gh(args: list, repo: str, timeout: int = 600, out_path: str | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    if out_path:
        with open(out_path, "wb") as f:
            return subprocess.run(["gh", *args], stdout=f, stderr=subprocess.PIPE, timeout=timeout, env=env)
    return subprocess.run(["gh", *args], capture_output=True, text=True, timeout=timeout, env=env)


def list_assets(repo: str) -> list[dict]:
    r = _gh(["api", f"repos/{repo}/releases/tags/{RELEASE}", "--jq", "[.assets[]|{name:.name,id:.id,updated:.updated_at,size:.size}]"], repo, 60)
    try:
        return json.loads(r.stdout or "[]")
    except ValueError:
        return []


def download_asset(repo: str, asset_id: int, dest: str) -> bool:
    r = _gh(["api", "-H", "Accept: application/octet-stream", f"repos/{repo}/releases/assets/{asset_id}"], repo, 900, out_path=dest)
    return r.returncode == 0 and os.path.getsize(dest) > 0


def upload_asset(repo: str, path: str) -> bool:
    return _gh(["release", "upload", RELEASE, path, "--clobber", "-R", repo], repo, 900).returncode == 0


def _crypto():
    """(derive_key, encrypt_file, decrypt_file) of hosting/hf-space/assetcrypt.py; loaded lazily (tests replace this)."""
    from assetcrypt import decrypt_file, derive_key, encrypt_file
    return derive_key, encrypt_file, decrypt_file


def _key() -> bytes:
    return _crypto()[0](os.environ["CRON_SECRET"], "shampro-ws")


# ---------------------------------------------------------------- the two jobs
def restore_all(box_root: Path, repo: str, log=print, lister=list_assets, downloader=download_asset) -> int:
    """Before the hub starts: every saved session folder that is not on this runner yet comes back (the newest KEEP_RESTORE)."""
    decrypt_file = _crypto()[2]
    try:
        key = _key()
        assets = [a for a in lister(repo) if str(a.get("name", "")).startswith(PREFIX) and str(a.get("name", "")).endswith(".tgz.enc")]
    except Exception as exc:  # noqa: BLE001
        log(f"workspace checkpoints: not restored ({type(exc).__name__})")
        return 0
    assets.sort(key=lambda a: str(a.get("updated", "")), reverse=True)
    n = 0
    for a in assets[:KEEP_RESTORE]:
        digest = str(a["name"])[len(PREFIX):-len(".tgz.enc")]
        if len(digest) != 24 or not all(c in "0123456789abcdef" for c in digest):
            continue
        home = box_root / digest / "home"
        if home.is_dir() and any(home.iterdir()):
            continue
        try:
            with tempfile.TemporaryDirectory() as td:
                enc, plain = os.path.join(td, "a.enc"), os.path.join(td, "a.tgz")
                if not downloader(repo, int(a["id"]), enc):
                    continue
                decrypt_file(enc, plain, key, f"{PREFIX}{digest}.tgz")
                files = safe_extract(plain, home)
            n += 1
            log(f"workspace checkpoints: session {digest[:8]} restored ({files} files)")
        except Exception as exc:  # noqa: BLE001
            log(f"workspace checkpoints: session {digest[:8]} not restored ({type(exc).__name__})")
    return n


def save_changed(box_root: Path, fast_root: Path, repo: str, state: dict, log=print, uploader=upload_asset) -> int:
    """Every folder whose files changed since the last save is archived, encrypted and uploaded. Returns how many were saved."""
    encrypt_file = _crypto()[1]
    saved = 0
    try:
        key = _key()
        dirs = sorted(d for d in box_root.iterdir() if d.is_dir() and len(d.name) == 24 and (d / "home").is_dir())
    except Exception:  # noqa: BLE001
        return 0
    for d in dirs:
        digest = d.name
        try:
            items = collect(d / "home", fast_root / digest)
        except TooBig:
            if state.get(digest) != "too-big":
                log(f"workspace checkpoints: session {digest[:8]} over {MAX_TOTAL // 2**20} MB: not saved")
                state[digest] = "too-big"
            continue
        if not items:
            continue
        sig = signature(items)
        if state.get(digest) == sig:
            continue
        try:
            with tempfile.TemporaryDirectory() as td:
                plain = os.path.join(td, f"{PREFIX}{digest}.tgz")
                size = build_archive(items, plain)
                enc = os.path.join(td, f"{PREFIX}{digest}.tgz.enc")
                encrypt_file(plain, enc, key, f"{PREFIX}{digest}.tgz")
                if uploader(repo, enc):
                    state[digest] = sig
                    saved += 1
                    log(f"workspace checkpoints: session {digest[:8]} saved ({size // 1024} KB)")
        except Exception as exc:  # noqa: BLE001
            log(f"workspace checkpoints: session {digest[:8]} not saved ({type(exc).__name__}: {str(exc)[:80]})")
    return saved


def start_background(box_root: Path, fast_root: Path, repo: str, log=print, interval_s: int = INTERVAL_S) -> threading.Thread:
    state: dict = {}

    def loop():
        while True:
            time.sleep(interval_s)
            try:
                save_changed(box_root, fast_root, repo, state, log)
            except Exception as exc:  # noqa: BLE001
                log(f"workspace checkpoints: round failed ({type(exc).__name__})")
    t = threading.Thread(target=loop, daemon=True, name="ws-checkpoints")
    t.start()
    return t
