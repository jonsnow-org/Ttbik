"""A persistent Linux computer hub with a private namespace for every user+model session.

The host is a dedicated private 2-vCPU / 16-GB ModelScope Studio. All models use
this one computer-only host; each still gets a distinct home directory,
unprivileged UID, browser context and session key. No model weights are loaded
on this host. So a "computer" is:
  - a home folder per session (a session = one user of one model) under /mnt/workspace/computer, kept between chats and Studio restarts;
  - commands run as a private unprivileged user of that session (uid derived from the session id): no root, no capabilities (no_new_privs), memory (a watcher stops a process group above 3 GB) / process / file-size
    limits, a clean environment (the Studio's tokens and secrets are NOT passed), low CPU priority so the model's own work is not starved;
  - another session's home is unreadable (mode 0700, different uid);
  - long work runs as background jobs (start / log / stop) that outlive the call;
  - best effort: the host's private network ranges and the Alibaba metadata address are blocked for these users with iptables when the Studio allows it, and the result is
    reported in `status` (never assumed).
Nothing here is shared between models: every model's Studio runs its own copy and its own folders.
"""
from __future__ import annotations

import difflib
import fcntl
import hashlib
import ipaddress
import json
import importlib.util
import os
import re
import resource
import shutil
import socket
import socketserver
import subprocess
import threading
import time
import urllib.parse
from pathlib import Path

ROOT = Path(os.environ.get("BOX_STORE", "/mnt/workspace/computer"))
MAX_OUT = 12000                     # characters returned from one command
HEAD_OUT = 3000
DEFAULT_TIMEOUT = 60
MAX_TIMEOUT = 300                   # total life of one command; only the first FG_SECONDS are waited for in the call (see run_command)
# MEASURED 2026-11-14 (computer_latency_probe on the live hub): a call whose answer takes longer than ~20 s comes back EMPTY (null) through the Studio gateway
# (sleep 15 ok, sleep 22/28/40 all failed), whatever the hub's own timeout says. So a command that is still running after FG_SECONDS is not waited for and not
# killed: it becomes a background job and the call answers at once with `running: true` and the job id.
FG_SECONDS = max(3, int(os.environ.get("COMPUTER_FG_SECONDS", "15")))
MAX_READ = 60000
MAX_WRITE = 1_000_000
MAX_JOBS = 4                       # per-session ceiling
MAX_DESKTOPS = max(1, int(os.environ.get("COMPUTER_MAX_DESKTOPS", "3")))   # graphical desktops at the same time, one per user+model session (the free-memory gate still applies to each)
MAX_GLOBAL_JOBS = max(1, int(os.environ.get("COMPUTER_MAX_GLOBAL_JOBS", "6")))  # users run at the same time, each in a private session; the free-memory gate below is what protects the Studio
MIN_AVAILABLE_MB = max(512, int(os.environ.get("COMPUTER_MIN_AVAILABLE_MB", "2048")))
TASK_HEADROOM_MB = max(0, int(os.environ.get("COMPUTER_TASK_HEADROOM_MB", "512")))   # memory an already-admitted task is still expected to grow by (review note #1198 §4.5: MemAvailable alone over-admits)
QUOTA_BYTES = max(1, min(64, int(os.environ.get("COMPUTER_QUOTA_GB", "3")))) * 1024 ** 3
MEMORY_KILL = max(512, int(os.environ.get("COMPUTER_MEMORY_KILL_MB", "1536"))) * 1024 ** 2
LIMITS = {                          # applied to every command and job
    "nproc": 512,                   # fork bombs
    "fsize": 1024 ** 3,
    "nofile": 2048,
}
# Allocate unique persistent UIDs instead of hashing into a small modulo range.
# UID mappings survive Studio restarts and are stored by a one-way session digest.
UID_BASE = 100000
UID_SPAN = 400000

_LOCK = threading.RLock()
_LIVE_ENTRY: dict[int, dict] = {}          # thread -> the activity entry of the command it is running
_RUN_LOCKS: dict[str, threading.Lock] = {}
_JOBS: dict[str, dict[str, dict]] = {}
_ACTIVE_COMMANDS: set[str] = set()
_ACTIVE_DESKTOPS: set[str] = set()  # one graphical desktop per Studio; it does not consume the model's shell-task slot
STATE: dict = {"egress": "not checked", "toolchain": "not checked", "apt_sources": {}, "apps": "not started"}
_APT_INDEX_UPDATED_AT = 0.0


def rewrite_ubuntu_apt_sources_text(text: str, architecture: str | None = None) -> str:
    """Use the canonical Ubuntu archive when the Studio image points at Aliyun's stale mirror.

    Only Ubuntu mirror URLs are rewritten; PPAs and unrelated package sources remain
    exactly as configured. ARM and other non-x86 architectures use Ubuntu Ports.
    """
    machine = (architecture or (os.uname().machine if hasattr(os, "uname") else "x86_64")).lower()
    is_x86 = machine in ("x86_64", "amd64", "i386", "i486", "i586", "i686")
    ubuntu_uri = "https://archive.ubuntu.com/ubuntu" if is_x86 else "https://ports.ubuntu.com/ubuntu-ports"
    rewritten = str(text)
    for scheme in ("http", "https"):
        for suffix in ("ubuntu-ports", "ubuntu"):
            pattern = rf"{scheme}://mirrors\.aliyun\.com/{suffix}(?=$|[/\s,])"
            rewritten = re.sub(pattern, ubuntu_uri, rewritten, flags=re.IGNORECASE)
    return rewritten


def prepare_ubuntu_apt_sources(sources_root: str | Path | None = None, architecture: str | None = None) -> dict:
    """Repair only stale Aliyun Ubuntu entries in apt's standard source files."""
    root = Path(sources_root or "/etc/apt")
    candidates = [root / "sources.list"]
    parts = root / "sources.list.d"
    if parts.is_dir():
        candidates.extend(sorted(parts.glob("*.list")))
        candidates.extend(sorted(parts.glob("*.sources")))
    changed = []
    for path in candidates:
        if path.is_symlink() or not path.is_file():
            continue
        original = path.read_text(encoding="utf-8", errors="replace")
        updated = rewrite_ubuntu_apt_sources_text(original, architecture)
        if updated == original:
            continue
        mode = path.stat().st_mode & 0o777
        temporary = path.with_name(path.name + ".computer-apt.tmp")
        try:
            temporary.write_text(updated, encoding="utf-8")
            os.chmod(temporary, mode)
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
        changed.append(str(path))
    machine = (architecture or (os.uname().machine if hasattr(os, "uname") else "x86_64")).lower()
    is_x86 = machine in ("x86_64", "amd64", "i386", "i486", "i586", "i686")
    result = {
        "changed": changed,
        "ubuntu_archive": "https://archive.ubuntu.com/ubuntu" if is_x86 else "https://ports.ubuntu.com/ubuntu-ports",
    }
    STATE["apt_sources"] = result
    if changed:
        print("Updated stale Ubuntu APT mirror entries: " + ", ".join(changed), flush=True)
    return dict(result)


def apt_environment() -> dict[str, str]:
    """Minimal system package-manager environment; never use a model session's HOME/TMPDIR."""
    env = {
        "PATH": ":".join(filter(None, ["/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", os.environ.get("SHAM_TOOLS_BIN", "")])),
        "HOME": "/root" if is_root() else os.environ.get("HOME", "/tmp"),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "TERM": "xterm",
        "TMPDIR": "/tmp",
        "DEBIAN_FRONTEND": "noninteractive",
    }
    for key in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "no_proxy", "NO_PROXY"):
        if os.environ.get(key):
            env[key] = os.environ[key]
    return env


def apt_update(timeout: int = 420) -> subprocess.CompletedProcess:
    """Refresh Ubuntu indexes once per Studio boot, using its repaired source configuration."""
    global _APT_INDEX_UPDATED_AT
    if _APT_INDEX_UPDATED_AT and time.monotonic() - _APT_INDEX_UPDATED_AT < 900:
        return subprocess.CompletedProcess(["apt-get", "update"], 0, "reused fresh APT indexes", "")
    if not can_root() or not shutil.which("apt-get"):
        raise RuntimeError("APT update requires root (or passwordless sudo) and apt-get in this Studio.")
    if is_root():
        prepare_ubuntu_apt_sources()
    # Short network timeouts, IPv4 and a lock wait: after a redeploy the toolchain installer holds the dpkg/apt locks and the mirror can be slow;
    # a bare `apt-get update` then sat for the whole 420 s and the desktop never started (tap probe 2026-11-10: "apt-get update timed out").
    command = ["apt-get", "-o", "Acquire::ForceIPv4=true", "-o", "Acquire::http::Timeout=25", "-o", "Acquire::https::Timeout=25",
               "-o", "Acquire::Retries=2", "-o", "DPkg::Lock::Timeout=120", "update"]
    cmd, cenv = as_root(command, apt_environment())
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=cenv)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(command, 124, "", f"apt-get update timed out after {timeout} s")
    if result.returncode == 0:
        _APT_INDEX_UPDATED_AT = time.monotonic()
    return result


def apt_repair_dpkg(timeout: int = 420) -> subprocess.CompletedProcess:
    """Finish a package installation that was cut off. Live 2026-12-12 (hub desktop probe): every apt call answered «E: dpkg was interrupted, you must manually run 'dpkg --configure -a'»
    (an earlier install had been killed by its timeout), so the desktop could never install and failed after minutes each time the owner pressed «تشغيل»."""
    env = apt_environment()
    env["DEBIAN_FRONTEND"] = "noninteractive"
    c1, e1 = as_root(["dpkg", "--configure", "-a", "--force-confdef", "--force-confold"], env)
    first = subprocess.run(c1, capture_output=True, text=True, timeout=timeout, env=e1)
    if first.returncode != 0:
        return first
    c2, e2 = as_root(["apt-get", "-o", "DPkg::Lock::Timeout=120", "-f", "install", "-y", "--no-install-recommends"], env)
    return subprocess.run(c2, capture_output=True, text=True, timeout=timeout, env=e2)


def _dpkg_interrupted(result: subprocess.CompletedProcess) -> bool:
    return "dpkg --configure -a" in ((result.stderr or "") + (result.stdout or "")) or "dpkg was interrupted" in ((result.stderr or "") + (result.stdout or ""))


def apt_install(packages: list[str], timeout: int = 900) -> subprocess.CompletedProcess:
    """Install trusted OS packages with a clean system environment, not a session sandbox."""
    if not can_root() or not shutil.which("apt-get"):
        raise RuntimeError("APT install requires root (or passwordless sudo) and apt-get in this Studio.")
    if not packages:
        return subprocess.CompletedProcess(["apt-get", "install"], 0, "", "")
    # lowest CPU / disk priority: after every restart the tools are installed again, and at normal priority that starved the 2 vCPUs for many minutes (users' calls answered slowly or with nothing)
    prefix = ["nice", "-n", "19"] + (["ionice", "-c3"] if shutil.which("ionice") else []) if shutil.which("nice") else []
    command = [*prefix, "apt-get", "-o", "DPkg::Lock::Timeout=600", *apt_cache_options(), "install", "-y", "--no-install-recommends", *packages]
    cmd, cenv = as_root(command, apt_environment())
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=cenv)
    if result.returncode != 0 and _dpkg_interrupted(result):
        # an earlier install was cut off: finish it once, then try again (never in a loop)
        try:
            repaired = apt_repair_dpkg()
        except subprocess.TimeoutExpired:
            return result
        if repaired.returncode == 0:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=cenv)
    return result


def apt_cache_dir() -> Path:
    """Downloaded .deb files live on the persistent disk (2026-11-04): a Studio restart reinstalls the toolchain from this cache instead of
    downloading ~1 GB again, so the computer is fully equipped minutes sooner and the 2 vCPUs are not tied up by downloads."""
    return Path(os.environ.get("BOX_APT_CACHE", str(ROOT.parent / "apt-archives")))


def apt_cache_options() -> list[str]:
    cache = apt_cache_dir()
    try:
        (cache / "partial").mkdir(parents=True, exist_ok=True)
    except OSError:
        return []
    return [f"-oDir::Cache::Archives={cache}", "-oAPT::Keep-Downloaded-Packages=true", "-oBinary::apt::APT::Keep-Downloaded-Packages=true"]


PLAYBOOK = """YOUR COMPUTER - how to work fast
1. Start every task with computer_read "." and ~/NOTES.md: your files and notes from earlier chats are still here. Keep NOTES.md up to date (plan, findings, next step).
2. To read a GitHub repository: ONE computer_repo call, then computer_search / computer_read / rg. Do not make dozens of GitHub API calls.
3. Anything longer than about 60 s (install, build, test suite, download, server): computer_job action=start, do other work, then action=log. Poll rarely.
4. Independent work in parallel: start a job, then browse or write code while it runs.
5. Install into your home (pip install --target ~/pylib, npm in ~/proj). Your files and caches stay between chats.
6. Pages that need JavaScript: the browser. Plain pages: web_fetch is faster.
7. Output is cut at 12 KB: send big output to a file and read parts of it.
8. Change a file with computer_edit (exact text) or computer_patch (a unified diff for many changes at once) and send ONLY the changed lines (generating text is the slowest thing you do): never rewrite a whole file for a small change.
10. Tests: computer_test finds the runner (npm / pytest / go / cargo / make) and runs it as a job; read it with computer_job action=log.
11. Tools here: git gh rg fd jq patch ffmpeg imagemagick pandoc pdftotext sqlite3 python node (computer_tools lists what is installed now).
12. Several small steps (read + search + run + write): ONE computer_batch call with up to 8 steps; every separate call costs about 2 s of network time.
9. When your work is done and tested: computer_publish sends ALL your changes to GitHub in ONE commit without re-sending any content; then open the pull request.
"""

# ---------------------------------------------------------------- pure helpers (unit-tested)
def digest(session: str) -> str:
    return hashlib.sha256(str(session).encode("utf-8")).hexdigest()


def session_root(session: str) -> Path:
    """One folder per session id; the id is hashed so nothing the caller sends can escape the store."""
    return ROOT / digest(session)[:24]


def session_home(session: str) -> Path:
    return session_root(session) / "home"


FAST_ROOT = Path(os.environ.get("BOX_FAST", "/tmp/computer-fast"))     # LOCAL disk: the persistent mount costs ~25-50 ms per file, so a checkout lives here and the home folder holds a symlink to it


def fast_home(session: str) -> Path:
    return FAST_ROOT / digest(session)[:24]


def session_uid(session: str) -> int:
    """Return a collision-free, persistent unprivileged UID for this session.

    A per-session hashed directory is not sufficient isolation when Unix UIDs
    collide: mode 0700 grants access to every process running under the same UID.
    This allocator serializes reservations with flock and uses linear probing.
    Only a SHA-256 digest is stored; raw Telegram/session identifiers are not.
    """
    ROOT.mkdir(parents=True, exist_ok=True)
    lock_path = ROOT / ".session-uids.lock"
    map_path = ROOT / ".session-uids.json"
    key = digest(session)
    with lock_path.open("a+", encoding="utf-8") as lock_file:
        os.chmod(lock_path, 0o600)
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            try:
                mapping = json.loads(map_path.read_text(encoding="utf-8")) if map_path.exists() else {}
                if not isinstance(mapping, dict):
                    mapping = {}
            except (OSError, ValueError):
                mapping = {}
            saved = mapping.get(key)
            if isinstance(saved, int) and UID_BASE <= saved < UID_BASE + UID_SPAN:
                return saved
            used = {v for v in mapping.values() if isinstance(v, int) and UID_BASE <= v < UID_BASE + UID_SPAN}
            start = int(key[:16], 16) % UID_SPAN
            allocated = None
            for offset in range(UID_SPAN):
                candidate = UID_BASE + ((start + offset) % UID_SPAN)
                if candidate not in used:
                    allocated = candidate
                    break
            if allocated is None:
                raise RuntimeError("the private computer UID allocation range is full")
            mapping[key] = allocated
            tmp = ROOT / f".session-uids.{os.getpid()}.{threading.get_ident()}.tmp"
            with tmp.open("w", encoding="utf-8") as out:
                json.dump(mapping, out, separators=(",", ":"))
                out.flush()
                os.fsync(out.fileno())
            os.chmod(tmp, 0o600)
            os.replace(tmp, map_path)
            os.chmod(map_path, 0o600)
            return allocated
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


HOME_ALIASES = ("/home/sham", "/home/user", "/workspace")      # names a model gives its own home (live 2026-12-27: cwd="/home/sham" wrote into home/home/sham)
_ABSOLUTE = re.compile(r"(?<![\w.~$\-/:])(?:/tmp/[^\s'\"`;|&<>()$]+|(?:/home/sham|/home/user|/workspace)(?:/[^\s'\"`;|&<>()$]*)?)")


def in_home_command(session: str, command: str) -> str:
    """The file tools put an absolute path inside the home; a command read it from the server's root (live 2026-12-27: computer_write /tmp/sum.py, then
    `python3 /tmp/sum.py` -> No such file). A path in a command that does not exist on the server is pointed at the same home file the file tools use."""
    def swap(m):
        path = m.group(0)
        if os.path.exists(path):
            return path
        try:
            target = safe_path(session, path)
        except ValueError:
            return path
        return str(target) if target.exists() or not os.path.isdir(os.path.dirname(path)) else path
    return _ABSOLUTE.sub(swap, command)


def safe_path(session: str, rel: str) -> Path:
    """A path inside the session's home. Absolute paths are taken relative to the home; `..` and symlinks that leave the home are refused."""
    home = session_home(session)
    text = str(rel or ".").replace("\\", "/").strip()
    if "\x00" in text:
        raise ValueError("bad path")
    if text.startswith("~/"):
        text = text[2:]
    for alias in (str(home), os.path.realpath(home), *HOME_ALIASES):
        if text == alias or text.startswith(alias + "/"):
            text = text[len(alias):].lstrip("/") or "."
            break
    target = (home / text.lstrip("/")) if text.startswith("/") else (home / text)
    real_home = Path(os.path.realpath(home))
    real_fast = Path(os.path.realpath(fast_home(session)))          # the session's own local-disk folder (checkouts are symlinked here)
    real = Path(os.path.realpath(target))
    if all(real != base and base not in real.parents for base in (real_home, real_fast)):
        raise ValueError("path leaves your computer's home folder")
    return target


_CALL = threading.local()          # per-call extras: the OWNER's GitHub credentials, handed over by the app for the length of one request
_SECRETS: dict = {}                # session -> values to hide in everything that session's commands print


def owner_env(raw) -> dict:
    """Owner order 2026-11-14 ("full control, no restriction on the token"): the app may hand GH_TOKEN / GITHUB_TOKEN for ONE call; git and gh then work
    from the shell. Only those two names, token-shaped values; git is wired through an extra header so `git clone/push https://github.com/...` just works."""
    out: dict = {}
    if not isinstance(raw, dict):
        return out
    for k in ("GH_TOKEN", "GITHUB_TOKEN"):
        v = str(raw.get(k) or "").strip()
        if re.fullmatch(r"[A-Za-z0-9_\-]{20,300}", v):
            out[k] = v
    if out:
        tok = next(iter(out.values()))
        import base64
        b64 = base64.b64encode(f"x-access-token:{tok}".encode()).decode()
        out.update({"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader", "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {b64}", "GIT_TERMINAL_PROMPT": "0"})
    return out


def mask_secrets(session: str, text: str) -> str:
    for v in _SECRETS.get(session, ()):
        if v and v in text:
            text = text.replace(v, "***")
    return text


def clean_env(session: str) -> dict:
    """Only what a shell needs. The Studio's own environment (tokens, secrets, API keys) never reaches a command."""
    home = str(session_home(session))
    env = {
        "PATH": ":".join(filter(None, ["/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", os.environ.get("SHAM_TOOLS_BIN", "")])),
        "HOME": home, "USER": "model", "LOGNAME": "model", "SHELL": "/bin/bash",
        "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "TERM": "xterm", "TMPDIR": home + "/.tmp",
        "PYTHONUNBUFFERED": "1", "PIP_DISABLE_PIP_VERSION_CHECK": "1", "PIP_NO_INPUT": "1", "npm_config_cache": home + "/.npm",
        "DEBIAN_FRONTEND": "noninteractive",
        # the Studio runs in China: package mirrors there are fast, pypi.org / registry.npmjs.org can hang (a live probe: pip install stopped after 90 s with no output)
        "PIP_INDEX_URL": os.environ.get("COMPUTER_PIP_INDEX", "https://mirrors.aliyun.com/pypi/simple/"),
        "PIP_TRUSTED_HOST": "mirrors.aliyun.com", "PIP_DEFAULT_TIMEOUT": "20",
        "npm_config_registry": os.environ.get("COMPUTER_NPM_REGISTRY", "https://registry.npmmirror.com"),
    }
    env.update(egress_proxy_env())              # see egress_gate(): a fallback filter when the kernel firewall above cannot block private ranges here
    extra = getattr(_CALL, "env", None)
    if extra:
        env.update(extra)
    return env


def clip(text: str, limit: int = MAX_OUT) -> str:
    text = str(text or "")
    if len(text) <= limit:
        return text
    head = min(HEAD_OUT, limit // 4)
    tail = limit - head
    return text[:head] + f"\n…(cut {len(text) - limit} characters; redirect to a file and read part of it)…\n" + text[-tail:]


def valid_job_id(value: str) -> bool:
    return bool(re.fullmatch(r"[a-z0-9]{6,12}", str(value or "")))


def _walk_size(path: Path, cap_files: int = 200000, deadline: float | None = None) -> tuple[int, bool]:
    """(bytes under path, finished). `deadline` is a time.monotonic() value: the walk stops there and says it did not finish."""
    total = 0
    seen = 0
    stack = [str(path)]
    while stack:
        if deadline is not None and time.monotonic() > deadline:
            return total, False
        try:
            with os.scandir(stack.pop()) as it:
                for entry in it:
                    seen += 1
                    if seen > cap_files:
                        return total, True
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        pass
        except OSError:
            pass
    return total, True


def dir_size(path: Path, cap_files: int = 200000) -> int:
    return _walk_size(path, cap_files)[0]


# MEASURED 2026-11-14: the session folder lives on the persistent mount, where each file costs ~25-50 ms. The disk-quota check walked the WHOLE folder before every
# run, write and job start (and in `status`), so a session holding a cloned repository (thousands of files) spent 25-30 s per call and then lost the answer at the
# ~20 s gateway limit (workflow check: status 27 s, repo 28 s, search 33 s, changes 30 s, all empty). The size is now cached per session folder, measured within a
# short time box, and refreshed by a background walk; writes add their own bytes to the cached value.
QUOTA_TTL = 90.0
QUOTA_BUDGET = 1.5
_QUOTA: dict[str, dict] = {}


def session_size(home: Path) -> int:
    key = str(home)
    now = time.time()
    with _LOCK:
        entry = _QUOTA.get(key)
        if entry and now - entry["t"] < QUOTA_TTL:
            return entry["size"]
        previous = entry["size"] if entry else 0
    size, finished = _walk_size(home, deadline=time.monotonic() + QUOTA_BUDGET)
    size = max(size, previous) if not finished else size           # an unfinished walk only knows a lower bound
    with _LOCK:
        _QUOTA[key] = {"t": time.time(), "size": size, "refreshing": False}
        start = not finished
        if start:
            _QUOTA[key]["refreshing"] = True
    if start:
        def refresh() -> None:
            full, _ = _walk_size(home)
            with _LOCK:
                _QUOTA[key] = {"t": time.time(), "size": full, "refreshing": False}
        threading.Thread(target=refresh, daemon=True, name="quota-refresh").start()
    return size


def note_written(home: Path, delta: int) -> None:
    with _LOCK:
        entry = _QUOTA.get(str(home))
        if entry:
            entry["size"] += max(0, int(delta))


# ---------------------------------------------------------------- running as the session's own user
def is_root() -> bool:
    return hasattr(os, "geteuid") and os.geteuid() == 0


_SUDO_OK: bool | None = None


def can_root() -> bool:
    """Root, or a user whose `sudo -n` works without a password. Live 2026-12-24 (owner's screenshot): Sham Pro's computer on the Lightning Studio, which runs as a normal user with sudo,
    answered «This Studio image has no X11 desktop packages and cannot install them without root»: the check looked at the user id only, never at sudo."""
    global _SUDO_OK
    if is_root():
        return True
    if _SUDO_OK is None:
        try:
            _SUDO_OK = bool(shutil.which("sudo")) and subprocess.run(["sudo", "-n", "true"], capture_output=True, timeout=10).returncode == 0
        except Exception:  # noqa: BLE001
            _SUDO_OK = False
    return _SUDO_OK


def as_root(command: list[str], env: dict[str, str]) -> tuple[list[str], dict[str, str]]:
    """The command (and the environment it needs) to run it as root: itself when already root, else through `sudo -n env K=V ...` (sudo resets the environment)."""
    if is_root():
        return command, env
    return ["sudo", "-n", "env", *[f"{k}={v}" for k, v in env.items()], *command], os.environ.copy()


def _child_setup(uid: int, drop: bool, cpu_seconds: int):
    def setup() -> None:
        os.setsid()
        try:
            os.nice(10)
        except OSError:
            pass
        for name, value in (("RLIMIT_NPROC", LIMITS["nproc"]), ("RLIMIT_FSIZE", LIMITS["fsize"]),
                            ("RLIMIT_NOFILE", LIMITS["nofile"]), ("RLIMIT_CPU", cpu_seconds)):
            try:
                resource.setrlimit(getattr(resource, name), (value, value))
            except (ValueError, OSError):
                pass
        if drop:
            os.setgroups([])
            os.setgid(uid)
            os.setuid(uid)
            try:                                           # no setuid binary can give it privileges back
                import ctypes
                ctypes.CDLL(None).prctl(38, 1, 0, 0, 0)    # PR_SET_NO_NEW_PRIVS
            except Exception:                              # noqa: BLE001
                pass
    return setup


def welcome(session: str) -> str:
    """The first call of a session gets the playbook once (and README.md/NOTES.md exist from then on); later calls get nothing extra."""
    home = session_home(session)
    marker = home / ".welcomed"
    if marker.exists():
        return ""
    try:
        (home / "README.md").write_text(PLAYBOOK, encoding="utf-8")
        notes = home / "NOTES.md"
        if not notes.exists():
            notes.write_text("# Notes\n(plan, findings, next step - read this first in every new chat)\n", encoding="utf-8")
        marker.write_text("1", encoding="utf-8")
        if is_root():
            uid = session_uid(session)
            for item in (home / "README.md", notes, marker):
                os.chown(item, uid, uid)
    except OSError:
        return ""
    return PLAYBOOK


# MEASURED 2026-11-14 (server_ms + setup_ms of the live probe): `ensure_home` cost 8-13 s on EVERY call (quota 0 ms, egress 0 ms after the quota cache). It ran
# mkdir x4, chmod x2 and a full os.walk with a stat per entry over the session folder on the persistent mount (~2 ms per entry), although it says "cheap after the
# first call". A session's files stay owned by its own user (commands run as that user; server-side writes chown what they write), so the repair walk is done once per
# session per process (again every HOME_RECHECK seconds), time-boxed, and an unfinished walk continues in the background.
HOME_RECHECK = 1800.0
HOME_BUDGET = 2.0
_HOME_READY: dict[str, float] = {}


def _fix_owner(home: Path, uid: int, deadline: float | None = None) -> bool:
    """Gives everything under home to the session's user. True when the walk finished (False: the deadline came first)."""
    try:
        for base, dirs, files in os.walk(home):
            if deadline is not None and time.monotonic() > deadline:
                return False
            if os.stat(base).st_uid != uid:
                os.chown(base, uid, uid)
            for name in dirs + files:
                p = os.path.join(base, name)
                if os.lstat(p).st_uid != uid:
                    os.chown(p, uid, uid, follow_symlinks=False)
            if base == str(home):
                os.chmod(home, 0o700)
            if len(files) > 5000:
                break
    except OSError:
        pass
    return True


def ensure_home(session: str) -> Path:
    home = session_home(session)
    key = str(home)
    with _LOCK:
        last = _HOME_READY.get(key)
    if last is not None and time.time() - last < HOME_RECHECK and home.is_dir():
        return home
    for sub in ("", ".tmp", ".jobs", "repos"):
        (home / sub).mkdir(parents=True, exist_ok=True)
    if is_root():
        uid = session_uid(session)
        try:
            os.chmod(ROOT, 0o711)
            os.chmod(session_root(session), 0o711)         # others may traverse to their own home, nothing more
        except OSError:
            pass
        try:
            FAST_ROOT.mkdir(parents=True, exist_ok=True)
            os.chmod(FAST_ROOT, 0o1777)                    # each session makes its own 0700 folder inside
        except OSError:
            pass
        if not _fix_owner(home, uid, time.monotonic() + HOME_BUDGET):
            threading.Thread(target=_fix_owner, args=(home, uid), daemon=True, name="home-owner").start()
    with _LOCK:
        _HOME_READY[key] = time.time()
    return home


def install_egress_rules() -> str:
    """Best-effort firewall for private, link-local, and cloud metadata destinations.

    Rules are scoped to the UID range allocated to computer sessions. The Studio
    application itself and model/media services run under different UIDs.
    Existing rules are detected so app restarts do not append duplicates.
    """
    with _LOCK:
        if STATE["egress"] != "not checked":
            return STATE["egress"]
        if not is_root() or not shutil.which("iptables"):
            STATE["egress"] = "not available (no iptables or not root): commands can reach the host's private network"
            return STATE["egress"]

        owner = f"{UID_BASE}-{UID_BASE + UID_SPAN}"
        destinations = {
            "iptables": (
                "100.100.100.200",
                "10.0.0.0/8",
                "172.16.0.0/12",
                "192.168.0.0/16",
                "169.254.0.0/16",
                "100.64.0.0/10",
            ),
            "ip6tables": ("::1/128", "fc00::/7", "fe80::/10"),
        }
        failed = 0
        unavailable = []
        for binary, ranges in destinations.items():
            if not shutil.which(binary):
                if binary == "ip6tables":
                    unavailable.append("IPv6 firewall command unavailable")
                    continue
                failed += len(ranges)
                continue
            for dest in ranges:
                rule = [binary, "-w", "-m", "owner", "--uid-owner", owner, "-d", dest, "-j", "REJECT"]
                check = subprocess.run(
                    [binary, "-w", "-C", "OUTPUT", *rule[2:]],
                    capture_output=True, text=True, timeout=15,
                )
                if check.returncode == 0:
                    continue
                added = subprocess.run(
                    [binary, "-w", "-A", "OUTPUT", *rule[2:]],
                    capture_output=True, text=True, timeout=15,
                )
                failed += 1 if added.returncode else 0

        if failed or unavailable:
            reasons = []
            if failed:
                reasons.append(f"{failed} firewall rules refused by the host")
            reasons.extend(unavailable)
            STATE["egress"] = "partly blocked (" + "; ".join(reasons) + ")"
        else:
            STATE["egress"] = "private IPv4/IPv6 ranges and metadata addresses blocked for computer sessions"
        return STATE["egress"]


def egress_secure() -> bool:
    """True only when the private/metadata ranges are blocked for computer sessions (IPv4 and IPv6)."""
    return str(STATE.get("egress", "")).startswith("private IPv4/IPv6 ranges")


def egress_gate() -> dict | None:
    """Review note #1198 (P0): with COMPUTER_EGRESS_STRICT=1 a command is REFUSED while the host's private network is reachable (fail closed). Off by default so an
    existing computer on a host without iptables is not switched off by a deploy; the state is always visible in /status (`egress_secure`) so the owner flips it knowingly."""
    install_egress_rules()
    if os.environ.get("COMPUTER_EGRESS_STRICT", "0").strip() == "1" and not egress_secure():
        return {"ok": False, "error": "egress_not_secure: the computer cannot block the host's private network here, so it refuses to run commands (COMPUTER_EGRESS_STRICT=1). " + str(STATE.get("egress", ""))}
    return None


# ---------------------------------------------------------------- egress proxy (fallback when the kernel firewall refuses every rule; live 2026-11-28:
# ModelScope's own container has no CAP_NET_ADMIN, so install_egress_rules() above always reports "9 firewall rules refused by the host" there and
# egress_secure() is False forever on that host. iptables genuinely cannot help without that capability, so commands get a second line of defense
# instead: a tiny local HTTP(S) forward proxy that resolves every destination itself and refuses to connect anywhere not globally routable (private
# ranges, loopback, link-local, multicast, cloud metadata addresses), set as http_proxy/https_proxy for the session. This is NOT equivalent to the
# kernel block: a command that opens its own raw socket instead of going through the proxy env vars still reaches past it (egress_secure() keeps
# reporting the real, weaker state; COMPUTER_EGRESS_STRICT is unaffected). It stops the common, realistic case -- curl/wget/pip/npm/git/requests/fetch
# all honour these variables by default -- which is what a model session actually runs.
_EGRESS_PROXY_PORT = 8897
_EGRESS_PROXY_STARTED = False
_EGRESS_PROXY_NAMES = ("localhost", "metadata.google.internal", "metadata", "instance-data")
_EGRESS_PROXY_SUFFIXES = (".local", ".localhost", ".internal", ".lan", ".home", ".corp", ".intranet")


def _egress_ip_public(addr: str) -> bool:
    try:
        ip = ipaddress.ip_address(addr.split("%")[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return bool(ip.is_global) and not ip.is_multicast


def egress_resolve_public(host: str, port: int) -> str:
    """The address `host` connects to, after checking EVERY address the name resolves to is public (a name that resolves to even one private
    address alongside a public one is refused outright, so DNS cannot pick the safe-looking answer for the check and the private one for the
    connection). Raises ValueError with a readable reason otherwise. The caller connects to THIS address, never re-resolving (no second DNS lookup
    for an attacker to flip between check and connect)."""
    h = host.strip("[]").rstrip(".").lower()
    if not h or h in _EGRESS_PROXY_NAMES or h.endswith(_EGRESS_PROXY_SUFFIXES):
        raise ValueError(f"{host} is not a public host")
    try:
        infos = socket.getaddrinfo(h, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValueError(f"cannot resolve {host}: {exc}") from None
    addrs = sorted({i[4][0] for i in infos})
    if not addrs:
        raise ValueError(f"{host} has no address")
    bad = [a for a in addrs if not _egress_ip_public(a)]
    if bad:
        raise ValueError(f"{host} resolves to a non-public address ({bad[0]}): refused")
    return addrs[0]


def _egress_relay(a: socket.socket, b: socket.socket) -> None:
    try:
        while True:
            data = a.recv(65536)
            if not data:
                break
            b.sendall(data)
    except OSError:
        pass
    finally:
        for s in (a, b):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


class _EgressProxyHandler(socketserver.StreamRequestHandler):
    """CONNECT (the path almost everything uses for https) tunnels only to a resolved PUBLIC address; a plain absolute-form HTTP request is
    rewritten to origin-form and forwarded the same way. Anything unparsable is dropped, never passed through unchecked."""

    def handle(self) -> None:
        try:
            line = self.rfile.readline(8192).decode("latin-1", "replace").rstrip("\r\n")
            parts = line.split(" ")
            if len(parts) < 3:
                return
            method, target = parts[0], parts[1]
            headers: dict[str, str] = {}
            while True:
                h = self.rfile.readline(8192).decode("latin-1", "replace").rstrip("\r\n")
                if not h:
                    break
                if ":" in h:
                    k, v = h.split(":", 1)
                    headers[k.strip().lower()] = v.strip()
            if method == "CONNECT":
                host, _, port_s = target.partition(":")
                port = int(port_s or 443)
            else:
                u = urllib.parse.urlsplit(target if "://" in target else "http://" + headers.get("host", "") + target)
                host = u.hostname or headers.get("host", "").split(":")[0]
                port = u.port or 80
            try:
                addr = egress_resolve_public(host, port)
            except ValueError as exc:
                self.wfile.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n" + str(exc).encode("latin-1", "replace"))
                return
            try:
                upstream = socket.create_connection((addr, port), timeout=15)
            except OSError as exc:
                self.wfile.write(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n" + str(exc).encode("latin-1", "replace"))
                return
            if method == "CONNECT":
                self.wfile.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            else:
                origin = u.path or "/"
                if u.query:
                    origin += "?" + u.query
                req = f"{method} {origin} HTTP/1.1\r\n"
                for k, v in headers.items():
                    if k != "proxy-connection":
                        req += f"{k}: {v}\r\n"
                upstream.sendall((req + "\r\n").encode("latin-1", "replace"))
            t = threading.Thread(target=_egress_relay, args=(upstream, self.connection), daemon=True)
            t.start()
            _egress_relay(self.connection, upstream)
        except Exception:
            pass


def start_egress_proxy() -> bool:
    """Idempotent. -> True once the proxy is listening on 127.0.0.1:_EGRESS_PROXY_PORT (already running counts as success)."""
    global _EGRESS_PROXY_STARTED
    with _LOCK:
        if _EGRESS_PROXY_STARTED:
            return True
        try:
            server = socketserver.ThreadingTCPServer(("127.0.0.1", _EGRESS_PROXY_PORT), _EgressProxyHandler)
            server.daemon_threads = True
            threading.Thread(target=server.serve_forever, daemon=True, name="egress-proxy").start()
            _EGRESS_PROXY_STARTED = True
            return True
        except OSError:
            return False  # a port already bound by an earlier boot of this same process counts as running, not failed


def egress_proxy_env() -> dict[str, str]:
    """{} when the kernel already blocks private ranges (egress_secure()) or COMPUTER_EGRESS_PROXY=0; otherwise the proxy env vars a session's
    clean_env() adds, starting the proxy on first use. Honoured by anything that reads http_proxy/https_proxy (most real tools); see the module note
    above for what it does not cover."""
    install_egress_rules()                      # safe to call before every clean_env(): a no-op once STATE["egress"] is known
    if egress_secure() or os.environ.get("COMPUTER_EGRESS_PROXY", "1").strip() == "0":
        return {}
    if not start_egress_proxy():
        return {}
    base = f"http://127.0.0.1:{_EGRESS_PROXY_PORT}"
    return {"http_proxy": base, "https_proxy": base, "HTTP_PROXY": base, "HTTPS_PROXY": base,
            "no_proxy": "127.0.0.1,localhost", "NO_PROXY": "127.0.0.1,localhost"}


# ---------------------------------------------------------------- memory watcher (rlimits cannot cap real memory)
_WATCHED: dict[int, str] = {}                  # process-group id -> what it is, for the message
_WATCH_THREAD: threading.Thread | None = None


def group_rss(pgid: int) -> int:
    """Real memory (bytes) of every process in the group, read from /proc."""
    total = 0
    page = os.sysconf("SC_PAGE_SIZE") if hasattr(os, "sysconf") else 4096
    try:
        names = os.listdir("/proc")
    except OSError:
        return 0
    for name in names:
        if not name.isdigit():
            continue
        try:
            with open(f"/proc/{name}/stat", "rb") as fh:
                stat = fh.read().decode("utf-8", "replace")
            fields = stat[stat.rindex(")") + 2:].split()
            if int(fields[2]) != pgid:                       # field 5 of stat = pgrp (index 2 after the command)
                continue
            with open(f"/proc/{name}/statm", "rb") as fh:
                total += int(fh.read().split()[1]) * page
        except (OSError, ValueError, IndexError):
            continue
    return total


def _watch_loop() -> None:
    while True:
        time.sleep(2)
        for pgid in list(_WATCHED):
            try:
                os.killpg(pgid, 0)
            except (ProcessLookupError, PermissionError):
                _WATCHED.pop(pgid, None)
                continue
            if group_rss(pgid) > MEMORY_KILL:
                _kill_group(pgid)
                _WATCHED.pop(pgid, None)


def watch(pgid: int, what: str) -> None:
    global _WATCH_THREAD
    with _LOCK:
        _WATCHED[pgid] = what
        if _WATCH_THREAD is None or not _WATCH_THREAD.is_alive():
            _WATCH_THREAD = threading.Thread(target=_watch_loop, daemon=True, name="box-memory-watch")
            _WATCH_THREAD.start()


def _run_lock(session: str) -> threading.Lock:
    with _LOCK:
        return _RUN_LOCKS.setdefault(session, threading.Lock())


def over_quota(session: str) -> bool:
    return session_size(session_home(session)) > QUOTA_BYTES


def _mem_available_mb() -> int | None:
    try:
        for line in Path("/proc/meminfo").read_text(encoding="ascii").splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        pass
    return None


def _global_counts_locked() -> tuple[int, int, int]:
    active_jobs = 0
    for jobs in _JOBS.values():
        for job in jobs.values():
            _refresh(job)
            if job.get("exit_code") is None:
                active_jobs += 1
    return active_jobs, len(_ACTIVE_COMMANDS), len(_ACTIVE_DESKTOPS)


def reserve_desktop(session: str, min_available_mb: int = 3072) -> dict:
    """Reserve one private GUI per Studio without blocking its model-owned shell tools.

    A desktop is a long-lived base process, not a queued computer task. It may
    coexist with one model command/job; each new task still passes the global
    single-task admission check and a fresh memory check. A second GUI is never
    admitted on the same Studio.
    """
    ensure_home(session)
    key = digest(session)[:24]
    required = max(MIN_AVAILABLE_MB, min(6000, int(min_available_mb)))
    with _LOCK:
        if key in _ACTIVE_DESKTOPS:
            return {"ok": True, "already_reserved": True, "available_mb": _mem_available_mb()}
        active_jobs, active_commands, active_desktops = _global_counts_locked()
        if active_desktops >= MAX_DESKTOPS:
            return {"ok": False, "error": f"all {MAX_DESKTOPS} graphical desktop slots of this Studio are in use"}
        active = active_jobs + active_commands
        if active >= MAX_GLOBAL_JOBS:
            return {"ok": False, "error": f"this model's Studio is busy ({active}/{MAX_GLOBAL_JOBS} shell-task slot)"}
        available = _mem_available_mb()
        if available is None:
            return {"ok": False, "error": "the Studio could not report available memory; graphical desktop start was refused"}
        if available < required:
            return {"ok": False, "error": f"only {available} MB of Studio memory is available; the graphical desktop requires {required} MB"}
        _ACTIVE_DESKTOPS.add(key)
        return {"ok": True, "available_mb": available, "reserved": True}


def release_desktop(session: str) -> None:
    key = digest(session)[:24]
    with _LOCK:
        _ACTIVE_DESKTOPS.discard(key)


def _capacity_reason_locked(session: str) -> str:
    active_jobs, active_commands, active_desktops = _global_counts_locked()
    # The desktop is assigned to one user/model session. Only that exact
    # session may use the shell while the display is open; another user cannot
    # borrow the newly available shell slot.
    desktop_key = digest(session)[:24]
    # The long-lived display is not a shell task. Keep the one-task limit for
    # commands/jobs and check current free memory on each admission.
    active = active_jobs + active_commands
    if active >= MAX_GLOBAL_JOBS:
        return f"this model's Studio is busy ({active}/{MAX_GLOBAL_JOBS} shell-task slot); retry after the active task finishes"
    available = _mem_available_mb()
    if available is None:
        return "the Studio could not report available memory; refusing a new task rather than risk the model process"
    committed = TASK_HEADROOM_MB * active
    if available - committed < MIN_AVAILABLE_MB:
        return f"the Studio has {available} MB available but {active} running task(s) may still grow by {committed} MB; a new task requires {MIN_AVAILABLE_MB} MB left over"
    return ""


def _promote_to_job(session: str, home: Path, proc, chunks: list, reader, command: str, started: float, timeout: int, workdir: Path,
                    max_output: int) -> dict:
    """A command that outlived the foreground wait keeps running as a background job (same table as job_start): the call answers now with what it printed so
    far and the job id; the model reads the rest with computer_job action=log. The process is stopped `timeout` seconds after it started, like before."""
    job_id = hashlib.sha256(f"{time.time()}{command}".encode()).hexdigest()[:8]
    jobs_dir = home / ".jobs"
    jobs_dir.mkdir(parents=True, exist_ok=True)
    log = jobs_dir / f"{job_id}.log"
    done = threading.Event()

    def pump() -> None:
        index = 0
        stopped = False
        try:
            with open(log, "wb") as fh:
                while True:
                    count = len(chunks)
                    if count > index:
                        fh.write(b"".join(chunks[index:count]))
                        fh.flush()
                        index = count
                    if proc.poll() is not None and not reader.is_alive():
                        break
                    if not stopped and time.time() - started > timeout:
                        stopped = True
                        _kill_group(proc.pid)
                        fh.write(f"\n[stopped after {timeout} s]\n".encode())
                        fh.flush()
                    time.sleep(0.2)
                count = len(chunks)
                if count > index:
                    fh.write(b"".join(chunks[index:count]))
        except Exception:                                      # noqa: BLE001
            pass
        finally:
            try:
                proc.stdout.close()
            except Exception:                                  # noqa: BLE001
                pass
            done.set()

    thread = threading.Thread(target=pump, daemon=True)
    with _LOCK:
        _jobs(session)[job_id] = {"proc": proc, "log": log, "command": command[:300], "name": "auto: " + command[:50], "started": started,
                                  "exit_code": None, "pump": thread, "done": done}
    thread.start()
    partial = b"".join(chunks[-64:]).decode("utf-8", "replace")
    reply = {"ok": True, "running": True, "id": job_id, "job": job_id, "exit_code": None, "output": clip(partial, max_output),
             "seconds": round(time.time() - started, 1), "cwd": str(workdir.relative_to(home)) if workdir != home else ".",
             "hint": f"still running after {FG_SECONDS} s (an answer that takes longer than ~20 s is lost): it continues in the background and is stopped "
                     f"{timeout} s after it started. Read the rest with computer_job action=log id={job_id}"}
    _log_activity(home, command, reply)
    return reply


def run_command(session: str, command: str, cwd: str = ".", timeout: int = DEFAULT_TIMEOUT, max_output: int = MAX_OUT, promote: bool = True) -> dict:
    command = str(command or "").strip()
    if not command:
        return {"ok": False, "error": "empty command"}
    timeout = max(1, min(MAX_TIMEOUT, int(timeout or DEFAULT_TIMEOUT)))
    t0 = time.monotonic()
    home = ensure_home(session)
    t1 = time.monotonic()
    if over_quota(session):
        return {"ok": False, "error": f"your computer's disk is full ({QUOTA_BYTES // 1024 ** 3} GB); delete files first"}
    t2 = time.monotonic()
    blocked = egress_gate()
    if blocked:
        return blocked
    t3 = time.monotonic()
    try:
        workdir = safe_path(session, cwd)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    workdir.mkdir(parents=True, exist_ok=True)
    drop = is_root()
    uid = session_uid(session)
    if drop and workdir.stat().st_uid != uid:
        os.chown(workdir, uid, uid)
    started = time.time()
    reservation = f"{digest(session)[:12]}:{threading.get_ident()}:{time.monotonic_ns()}"
    with _LOCK:
        reason = _capacity_reason_locked(session)
        if reason:
            return {"ok": False, "error": reason}
        _ACTIVE_COMMANDS.add(reservation)
    try:
        with _run_lock(session):
            proc = subprocess.Popen(["/bin/bash", "-c", in_home_command(session, command)], cwd=str(workdir), env=clean_env(session), stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, preexec_fn=_child_setup(uid, drop, timeout + 15))
            timed_out = False
            watch(proc.pid, "command")
            # read the output while it runs (not only at the end): the live activity entry of this command shows it in the Mini App's terminal panel
            chunks: list[bytes] = []
            live = _LIVE_ENTRY.get(threading.get_ident())
            def _reader() -> None:
                try:
                    for chunk in iter(lambda: proc.stdout.read1(8192), b""):
                        chunks.append(chunk)
                        if live is not None:
                            live["live"] = True
                            live["output"] = b"".join(chunks[-8:]).decode("utf-8", "replace")[-ACTIVITY_OUT:]
                except Exception:                              # noqa: BLE001
                    pass
            reader = threading.Thread(target=_reader, daemon=True)
            reader.start()
            foreground = min(timeout, FG_SECONDS)
            try:
                proc.wait(timeout=foreground)
            except subprocess.TimeoutExpired:
                if promote and timeout > foreground:
                    # still running after the foreground wait: keep it alive as a background job (answers over ~20 s are lost at the gateway)
                    return _promote_to_job(session, home, proc, chunks, reader, command, started, timeout, workdir, max_output)
                timed_out = True
                _kill_group(proc.pid)
                try:
                    proc.wait(timeout=5)
                except Exception:                              # noqa: BLE001
                    pass
            reader.join(timeout=5)                             # a background child that keeps the pipe open must not hold the answer
            raw = b"".join(chunks)
            try:
                proc.stdout.close()                            # never leak the pipe (a long-lived Studio runs thousands of commands)
            except Exception:                                  # noqa: BLE001
                pass
    finally:
        with _LOCK:
            _ACTIVE_COMMANDS.discard(reservation)
    out = raw.decode("utf-8", "replace") if raw else ""
    reply = {"ok": True, "exit_code": proc.returncode, "output": clip(out, max_output), "seconds": round(time.time() - started, 1), "cwd": str(workdir.relative_to(home)) if workdir != home else ".",
             "setup_ms": {"home": round((t1 - t0) * 1000), "quota": round((t2 - t1) * 1000), "egress": round((t3 - t2) * 1000)}}
    if timed_out:
        reply["timed_out"] = True
        reply["hint"] = f"stopped after {timeout} s: run long work with computer_job (it keeps running between calls)"
    _log_activity(home, command, reply)
    return reply


def _log_activity(home: Path, command: str, reply: dict) -> None:
    """What the model ran, readable live in its graphical desktop terminal (tail -F of ~/.activity.log). Never fails the command."""
    try:
        path = home / ".activity.log"
        if path.exists() and path.stat().st_size > 300_000:
            path.write_text("", encoding="utf-8")
        text = f"\n$ {command[:600]}\n{str(reply.get('output', ''))[-1500:]}\n[exit {reply.get('exit_code')} · {reply.get('seconds')} s]\n"
        with path.open("a", encoding="utf-8") as handle:
            handle.write(text)
    except Exception:                                          # noqa: BLE001
        pass


# --- live activity feed: what each session's model (or user) is doing right now, read by the Mini App's live computer screen ---
# One bounded ring per session (never across sessions). A running command's entry grows with its output while it runs (live terminal).
ACTIVITY_MAX = 60
ACTIVITY_OUT = 4000
_ACTIVITY: dict[str, list] = {}
_ACT_SEQ = [0]
_QUIET_ACTIONS = {"status", "activity", "job_list"}


def _act_detail(action: str, job: dict) -> str:
    for key in ("command", "path", "source_path", "name", "bank", "item_id", "url", "pattern", "repo", "id", "app", "key"):
        value = job.get(key)
        if value:
            return str(value)[:240]
    return ""


def note_activity(session: str, source: str, action: str, detail: str = "", state: str = "start") -> dict:
    """Adds one entry (state start) and returns it; the caller updates state/output in place. Never raises."""
    try:
        with _LOCK:
            _ACT_SEQ[0] += 1
            entry = {"seq": _ACT_SEQ[0], "t": round(time.time(), 2), "source": source, "action": action[:40], "detail": detail[:240], "state": state, "output": ""}
            ring = _ACTIVITY.setdefault(digest(session), [])
            ring.append(entry)
            del ring[:-ACTIVITY_MAX]
            return entry
    except Exception:  # noqa: BLE001
        return {}


def finish_activity(entry: dict, out: dict | None) -> None:
    if not entry:
        return
    try:
        with _LOCK:
            out = out or {}
            entry["state"] = "done" if out.get("ok") and out.get("exit_code") in (None, 0) else "failed"
            text = out.get("output") if isinstance(out.get("output"), str) else (out.get("error") or out.get("summary") or out.get("message") or "")
            if text:
                entry["output"] = str(text)[-ACTIVITY_OUT:]
            entry.pop("live", None)
            if out.get("exit_code") is not None:
                entry["exit_code"] = out.get("exit_code")
            entry["seq_done"] = _ACT_SEQ[0] = _ACT_SEQ[0] + 1
    except Exception:  # noqa: BLE001
        pass


def activity_since(session: str, since: int = 0, limit: int = 20) -> dict:
    """Entries started or changed after `since` (an entry whose output grew counts as changed), plus live tails of running jobs."""
    with _LOCK:
        ring = list(_ACTIVITY.get(digest(session), []))
        latest = _ACT_SEQ[0]
    since = int(since or 0)
    rows = [dict(e) for e in ring if e.get("seq", 0) > since or e.get("seq_done", 0) > since or (e.get("state") == "start" and e.get("live"))][-max(1, min(40, int(limit or 20))):]
    jobs = []
    try:
        for job_id, job in list(_jobs(session).items())[-4:]:
            _refresh(job)
            if job.get("exit_code") is None:
                jobs.append({"id": job_id, "name": job.get("name", "") or job.get("command", "")[:60], "tail": _tail(Path(job["log"]), 25)[-ACTIVITY_OUT:] if job.get("log") else ""})
    except Exception:  # noqa: BLE001
        pass
    return {"ok": True, "seq": latest, "activity": rows, "running_jobs": jobs}


def _kill_group(pid: int) -> None:
    import signal
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(os.getpgid(pid), sig)
        except (ProcessLookupError, PermissionError, OSError):
            return
        time.sleep(0.4)


# ---------------------------------------------------------------- the toolchain (installed once, in the background, when we are root)
WANTED_TOOLS = {"git": "git", "rg": "ripgrep", "jq": "jq", "unzip": "unzip", "curl": "curl", "iptables": "iptables", "gh": "gh"}


def ensure_toolchain() -> str:
    missing = list(dict.fromkeys(pkg for exe, pkg in WANTED_TOOLS.items() if not shutil.which(exe)))
    if not missing:
        STATE["toolchain"] = "ready"
        return "ready"
    if not is_root():
        STATE["toolchain"] = "missing without root: " + ", ".join(missing)
        return STATE["toolchain"]
    try:
        update = apt_update(timeout=420)
        if update.returncode != 0:
            detail = (update.stderr or update.stdout or "APT returned no diagnostic").strip()
            STATE["toolchain"] = f"apt update failed rc={update.returncode}: {detail[-900:]}"
            return STATE["toolchain"]
        install = apt_install(missing, timeout=900)
        left = [pkg for exe, pkg in WANTED_TOOLS.items() if not shutil.which(exe)]
        if not left:
            STATE["toolchain"] = "ready"
        else:
            detail = (install.stderr or install.stdout or "APT returned no diagnostic").strip()
            STATE["toolchain"] = (
                f"missing after apt ({', '.join(left)}): install rc={install.returncode}: {detail[-900:]}"
            )
    except Exception as exc:  # noqa: BLE001
        STATE["toolchain"] = f"failed: {type(exc).__name__}: {str(exc)[:240]}"
    return STATE["toolchain"]


# Everything a programmer reaches for, installed in the background AFTER the computer is already usable (the required toolchain above stays small so a full disk can never keep the
# computer down). Tiers are installed in order; a tier is skipped when free disk is short, and a package that does not exist is skipped, never fatal.
DEV_TIERS = [
    ("core", ["build-essential", "cmake", "pkg-config", "make", "python3-pip", "python3-venv", "python3-dev", "python3-pytest", "nodejs", "npm", "sqlite3", "vim", "nano", "tmux", "htop", "tree",
              "less", "procps", "wget", "zip", "p7zip-full", "rsync", "openssh-client", "patch", "file", "bc", "git-lfs", "iputils-ping", "dnsutils", "net-tools", "netcat-openbsd",
              "traceroute", "lsof", "strace", "man-db", "locales", "ca-certificates"]),
    ("tools", ["clang", "gdb", "valgrind", "ninja-build", "shellcheck", "fd-find", "fzf", "httpie", "postgresql-client", "redis-tools", "default-mysql-client", "universal-ctags",
               "silversearcher-ag", "bat", "ffmpeg", "imagemagick", "pandoc", "graphviz", "poppler-utils", "sqlite3", "moreutils", "entr"]),
    ("languages", ["golang-go", "default-jdk-headless", "ruby", "php-cli", "lua5.4", "perl", "rustc", "cargo"]),
]
DEV_MIN_FREE_GB = {"core": 1.5, "languages": 3.0, "tools": 3.0}

# Optional workstation applications are installed only after the core computer is ready.
# A short disk gate keeps the computer responsive and never makes the main toolchain depend on these packages.
APP_PACKAGE_BUNDLES = {
    "documents": ["libreoffice-writer", "libreoffice-calc", "libreoffice-impress", "libreoffice-draw", "tesseract-ocr", "tesseract-ocr-ara", "ocrmypdf", "qpdf"],
    "data": ["python3-pandas", "python3-openpyxl", "python3-matplotlib", "python3-jupyterlab"],
    "visual": ["inkscape", "gimp", "audacity"],
}
APP_MIN_FREE_GB = {"documents": 3.5, "data": 4.5, "visual": 7.0}


def workspace_apps_status() -> dict:
    def has_tesseract_arabic() -> bool:
        roots = (Path("/usr/share/tesseract-ocr"), Path("/usr/share/tessdata"))
        return any(p.exists() for root in roots for p in root.rglob("ara.traineddata"))
    return {
        "writer": bool(shutil.which("libreoffice") or shutil.which("soffice")),
        "calc": bool(shutil.which("libreoffice") or shutil.which("soffice")),
        "impress": bool(shutil.which("libreoffice") or shutil.which("soffice")),
        "draw": bool(shutil.which("libreoffice") or shutil.which("soffice")),
        "tesseract": bool(shutil.which("tesseract")),
        "tesseract_arabic": has_tesseract_arabic(),
        "ocrmypdf": bool(shutil.which("ocrmypdf")),
        "qpdf": bool(shutil.which("qpdf")),
        "pdftotext": bool(shutil.which("pdftotext")),
        "inkscape": bool(shutil.which("inkscape")),
        "gimp": bool(shutil.which("gimp")),
        "audacity": bool(shutil.which("audacity")),
        "jupyterlab": bool(shutil.which("jupyter") or shutil.which("jupyter-lab")),
        "pandas": importlib.util.find_spec("pandas") is not None,
        "openpyxl": importlib.util.find_spec("openpyxl") is not None,
        "matplotlib": importlib.util.find_spec("matplotlib") is not None,
        "duckdb": importlib.util.find_spec("duckdb") is not None,
        "devtools_status": STATE.get("apps", "not started"),
    }


def ensure_workspace_apps() -> str:
    if not is_root():
        STATE["apps"] = "skipped: not root"
        return STATE["apps"]
    installed: list[str] = []
    skipped: list[str] = []
    try:
        STATE["apps"] = "installing optional workstation apps"
        for tier, packages in APP_PACKAGE_BUNDLES.items():
            minimum = APP_MIN_FREE_GB.get(tier, 4.0)
            if _free_gb() < minimum:
                skipped.append(f"{tier}: only {_free_gb():.1f} GB free")
                continue
            for package in packages:
                if _free_gb() < max(1.5, minimum - 1.5):
                    skipped.append(f"{package}: disk reserve reached")
                    continue
                result = apt_install([package], timeout=900)
                (installed if result.returncode == 0 else skipped).append(package if result.returncode == 0 else f"{package}: not installable")
        if _free_gb() >= APP_MIN_FREE_GB["data"]:
            try:
                pip_result = subprocess.run(["python3", "-m", "pip", "install", "--disable-pip-version-check", "--no-cache-dir", "--break-system-packages", "duckdb"], capture_output=True, text=True, timeout=900, check=False)
                (installed if pip_result.returncode == 0 else skipped).append("duckdb (pip)" if pip_result.returncode == 0 else "duckdb (pip): not installable")
            except Exception as exc:
                skipped.append(f"duckdb (pip): {type(exc).__name__}")
        STATE["apps"] = f"done: {len(installed)} installed, {len(skipped)} skipped" + (f" ({'; '.join(skipped)[:500]})" if skipped else "")
    except Exception as exc:  # optional packages must never break the base computer
        STATE["apps"] = f"failed: {type(exc).__name__}: {str(exc)[:200]}"
    return STATE["apps"]


def _free_gb() -> float:
    return shutil.disk_usage("/").free / 1024 ** 3


def ensure_dev_tools() -> str:
    """Install the programmer's tools tier by tier; records what was installed and what was skipped in STATE["devtools"]."""
    if not is_root():
        STATE["devtools"] = "skipped: not root"
        return STATE["devtools"]
    installed: list[str] = []
    skipped: list[str] = []
    try:
        STATE["devtools"] = "installing"
        for tier, packages in DEV_TIERS:
            if _free_gb() < DEV_MIN_FREE_GB.get(tier, 3.0):
                skipped.append(f"{tier}: only {_free_gb():.1f} GB of disk left")
                continue
            result = apt_install(packages, timeout=1800)
            if result.returncode == 0:
                installed.extend(packages)
                continue
            for package in packages:                                  # one unknown package must not cancel the others
                if _free_gb() < 1.0:
                    skipped.append(f"{package}: disk full")
                    break
                single = apt_install([package], timeout=900)
                (installed if single.returncode == 0 else skipped).append(package if single.returncode == 0 else f"{package}: not installable")
        STATE["devtools"] = f"done: {len(installed)} installed, {len(skipped)} skipped" + (f" ({'; '.join(skipped)[:300]})" if skipped else "")
    except Exception as exc:  # noqa: BLE001
        STATE["devtools"] = f"failed: {type(exc).__name__}: {str(exc)[:200]}"
    threading.Thread(target=ensure_workspace_apps, daemon=True, name="computer-apps-install").start()
    return STATE["devtools"]


# ---------------------------------------------------------------- files
def write_file(session: str, path: str, content: str) -> dict:
    data = str(content or "")
    if len(data.encode("utf-8")) > MAX_WRITE:
        return {"ok": False, "error": f"a file written in one call is limited to {MAX_WRITE // 1000} KB; write it in parts with `cat >>`"}
    ensure_home(session)
    if over_quota(session):
        return {"ok": False, "error": "your computer's disk is full; delete files first"}
    try:
        target = safe_path(session, path)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    if target.is_symlink() or target.is_dir():
        return {"ok": False, "error": "that path is a directory or a link"}
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(data, encoding="utf-8")
    note_written(session_home(session), len(data.encode("utf-8")))
    if is_root():
        uid = session_uid(session)
        for p in (target.parent, target):
            try:
                os.chown(p, uid, uid, follow_symlinks=False)
            except OSError:
                pass
    return {"ok": True, "path": str(target.relative_to(session_home(session))), "bytes": len(data.encode("utf-8"))}


READ_PROMPT = 4500   # a model reads CPU-slow: a big file arrives in parts, each part is one prefill


def read_path(session: str, path: str, start_line=None, max_lines=None) -> dict:
    ensure_home(session)
    try:
        target = safe_path(session, path)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    if not target.exists():
        return {"ok": False, "error": "no such file or folder"}
    home = session_home(session)
    if target.is_dir():
        entries = []
        for child in sorted(target.iterdir(), key=lambda c: (not c.is_dir(), c.name))[:200]:
            if child.name in (".tmp", ".jobs") and target == home:
                continue
            entries.append(("d " if child.is_dir() else "f ") + child.name + ("" if child.is_dir() else f" ({child.stat().st_size} B)"))
        return {"ok": True, "kind": "folder", "path": str(target.relative_to(home)) if target != home else ".", "entries": entries}
    data = target.read_bytes()[:MAX_READ * 4]
    text = data.decode("utf-8", "replace")
    reply = {"ok": True, "kind": "file", "path": str(target.relative_to(home)), "bytes": target.stat().st_size, "text": text[:MAX_READ]}
    if len(text) > MAX_READ or target.stat().st_size > len(data):
        reply["cut"] = True
    if start_line or max_lines or len(text) > READ_PROMPT:
        lines = text.split("\n")
        try:
            first = max(1, int(start_line or 1))
            count = max(1, min(int(max_lines or 400), 400))
        except (TypeError, ValueError):
            first, count = 1, 400
        picked, size, i = [], 0, first - 1
        while i < len(lines) and len(picked) < count and size + len(lines[i]) + 1 <= READ_PROMPT:
            picked.append(lines[i]); size += len(lines[i]) + 1; i += 1
        if not picked and i < len(lines):
            picked = [lines[i][:READ_PROMPT]]; i += 1
        reply["text"] = "\n".join(picked)
        reply["lines"] = f"{first}-{first + len(picked) - 1} of {len(lines)}"
        if i < len(lines):
            reply["next_start_line"] = i + 1
            reply["cut"] = True
        else:
            reply.pop("cut", None) if target.stat().st_size <= len(data) else None
    return reply


# ---------------------------------------------------------------- background jobs
def _jobs(session: str) -> dict:
    return _JOBS.setdefault(session, {})


def _write_manifest(job: dict) -> None:
    """Review note #1198 §4.6: a job's state lives on disk next to its log, so a Studio restart yields a truthful answer (finished with its exit code / interrupted) instead of "no such job"."""
    try:
        path = Path(job["log"]).with_suffix(".json")
        path.write_text(json.dumps({"command": job.get("command", ""), "name": job.get("name", ""), "started": job.get("started"), "exit_code": job.get("exit_code"),
                                    "ended": job.get("ended")}), encoding="utf-8")
    except (OSError, KeyError, TypeError, ValueError):
        pass


def _read_manifest(session: str, job_id: str) -> dict | None:
    try:
        return json.loads((session_home(session) / ".jobs" / f"{job_id}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _refresh(job: dict) -> None:
    if job.get("exit_code") is None:
        code = job["proc"].poll()
        if code is not None:
            job["exit_code"] = code
            job["ended"] = time.time()
            _write_manifest(job)


def job_start(session: str, command: str, name: str = "") -> dict:
    command = str(command or "").strip()
    if not command:
        return {"ok": False, "error": "empty command"}
    home = ensure_home(session)
    if over_quota(session):
        return {"ok": False, "error": "your computer's disk is full; delete files first"}
    blocked = egress_gate()
    if blocked:
        return blocked
    with _LOCK:
        jobs = _jobs(session)
        for job in jobs.values():
            _refresh(job)
        if sum(1 for j in jobs.values() if j.get("exit_code") is None) >= MAX_JOBS:
            return {"ok": False, "error": f"{MAX_JOBS} jobs are already running in this session; stop one first (computer_job action=stop)"}
        reason = _capacity_reason_locked(session)
        if reason:
            return {"ok": False, "error": reason}
        job_id = hashlib.sha256(f"{time.time()}{command}".encode()).hexdigest()[:8]
        log = home / ".jobs" / f"{job_id}.log"
        drop = is_root()
        uid = session_uid(session)
        handle = open(log, "wb")
        try:
            if drop:
                os.chown(log, uid, uid)
            proc = subprocess.Popen(["/bin/bash", "-c", command], cwd=str(home), env=clean_env(session), stdin=subprocess.DEVNULL,
                                    stdout=handle, stderr=subprocess.STDOUT, preexec_fn=_child_setup(uid, drop, 6 * 3600))
        finally:
            handle.close()
        watch(proc.pid, "job")
        jobs[job_id] = {"proc": proc, "log": log, "command": command[:300], "name": str(name or "")[:60], "started": time.time(), "exit_code": None}
        _write_manifest(jobs[job_id])
    return {"ok": True, "id": job_id, "message": "running in the background; read it with computer_job action=log"}


def _tail(path: Path, lines: int) -> str:
    try:
        size = path.stat().st_size
        with open(path, "rb") as fh:
            fh.seek(max(0, size - 60000))
            data = fh.read().decode("utf-8", "replace")
    except OSError:
        return ""
    return "\n".join(data.splitlines()[-max(1, min(400, lines)):])


def job_log(session: str, job_id: str, tail: int = 60) -> dict:
    if not valid_job_id(job_id):
        return {"ok": False, "error": "bad job id"}
    with _LOCK:
        job = _jobs(session).get(job_id)
        if not job:
            saved = _read_manifest(session, job_id)
            if saved:
                code = saved.get("exit_code")
                text = clip(_tail(session_home(session) / ".jobs" / f"{job_id}.log", tail))
                if code is not None:
                    return {"ok": True, "id": job_id, "running": False, "exit_code": code, "seconds": round((saved.get("ended") or saved.get("started") or 0) - (saved.get("started") or 0), 1), "output": text}
                return {"ok": True, "id": job_id, "running": False, "exit_code": None, "interrupted": True, "output": text,
                        "note": "the Studio restarted before this job finished: it was interrupted (its output so far is above); start it again if you still need it"}
            return {"ok": False, "error": "no such job (a restart of the Studio ends running jobs)"}
        _refresh(job)
    if job.get("done") is not None and job["exit_code"] is not None:
        job["done"].wait(timeout=3)                            # a promoted command: let its log writer finish so the last lines are there
    return {"ok": True, "id": job_id, "running": job["exit_code"] is None, "exit_code": job["exit_code"],
            "seconds": round((job.get("ended") or time.time()) - job["started"], 1), "output": clip(_tail(job["log"], tail))}


def job_stop(session: str, job_id: str) -> dict:
    if not valid_job_id(job_id):
        return {"ok": False, "error": "bad job id"}
    with _LOCK:
        job = _jobs(session).get(job_id)
        if not job:
            return {"ok": False, "error": "no such job"}
        _refresh(job)
        if job["exit_code"] is None:
            _kill_group(job["proc"].pid)
            _refresh(job)
    return {"ok": True, "id": job_id, "running": job["exit_code"] is None, "exit_code": job["exit_code"]}


def job_list(session: str) -> dict:
    with _LOCK:
        rows = []
        for job_id, job in _jobs(session).items():
            _refresh(job)
            rows.append({"id": job_id, "name": job["name"], "command": job["command"][:80], "running": job["exit_code"] is None, "exit_code": job["exit_code"]})
        known = {r["id"] for r in rows}
        try:                                                    # jobs of an earlier Studio run, from their manifests
            for path in sorted((session_home(session) / ".jobs").glob("*.json"))[-20:]:
                if path.stem in known:
                    continue
                saved = json.loads(path.read_text(encoding="utf-8"))
                rows.append({"id": path.stem, "name": saved.get("name", ""), "command": str(saved.get("command", ""))[:80], "running": False, "exit_code": saved.get("exit_code"),
                             **({} if saved.get("exit_code") is not None else {"interrupted": True})})
        except (OSError, ValueError):
            pass
    return {"ok": True, "jobs": rows}


# ---------------------------------------------------------------- writing: edit in place, publish in one commit
NEAR_WHOLE = 3000   # a file this small is shown whole when an edit's `old` text is not in it


def nearby_lines(text: str, old: str) -> str:
    """What the file really says where the edit was aimed, so the next call can copy it (live 2026-12-30: a model invented `await sendReminder(message);`, got only
    «not found», read the file again and again, and never made the edit)."""
    if len(text) <= NEAR_WHOLE:
        return "The file says exactly this; copy `old` from these lines:\n" + text
    lines = text.split("\n")
    want = next((ln.strip() for ln in old.split("\n") if ln.strip()), "")
    best = max(range(len(lines)), key=lambda i: difflib.SequenceMatcher(None, lines[i].strip(), want).ratio())
    first = max(0, best - 4)
    return f"The closest lines in the file (from line {first + 1}); copy `old` exactly from them:\n" + "\n".join(lines[first:best + 8])


def edit_file(session: str, path: str, old: str = "", new: str = "", replace_all: bool = False, edits: list | None = None) -> dict:
    """Replace exact text in a file. Only the changed lines travel (the model's output speed is the slowest part of any task). All edits apply or none."""
    ensure_home(session)
    pairs = []
    if isinstance(edits, list) and edits:
        for item in edits[:40]:
            if isinstance(item, dict):
                pairs.append((str(item.get("old", "")), str(item.get("new", "")), bool(item.get("replace_all"))))
    else:
        pairs.append((str(old or ""), str(new or ""), bool(replace_all)))
    if not pairs or any(not o for o, _n, _a in pairs):
        return {"ok": False, "error": "give `old` (the exact text to replace) and `new`"}
    try:
        target = safe_path(session, path)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    if target.is_symlink() or not target.is_file():
        return {"ok": False, "error": "no such file"}
    try:
        text = target.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return {"ok": False, "error": "not a UTF-8 text file"}
    first_line = 0
    for index, (o, n, every) in enumerate(pairs, 1):
        count = text.count(o)
        if count == 0:
            return {"ok": False, "error": f"edit {index}: the text to replace was not found; nothing was changed. {nearby_lines(text, o)}"}
        if count > 1 and not every:
            return {"ok": False, "error": f"edit {index}: the text occurs {count} times; add more surrounding lines to make it unique, or set replace_all; nothing was changed"}
        if not first_line:
            first_line = text[:text.index(o)].count("\n") + 1
        text = text.replace(o, n) if every else text.replace(o, n, 1)
    if len(text.encode("utf-8")) > MAX_WRITE * 4:
        return {"ok": False, "error": "the file would become too large"}
    target.write_text(text, encoding="utf-8")
    if is_root():
        uid = session_uid(session)
        try:
            os.chown(target, uid, uid, follow_symlinks=False)
        except OSError:
            pass
    return {"ok": True, "path": str(target.relative_to(session_home(session))), "edits": len(pairs), "first_line": first_line}


# Run INSIDE the session's own account (it can read only what that account can): the files git sees as changed, as text, with binary / huge / linked files reported, not read.
COLLECT_SCRIPT = r"""
import base64, json, os, re, subprocess
MAX_FILE, MAX_TOTAL = 1000000, 2500000
def git(*a):
    return subprocess.run(["git", *a], capture_output=True, text=True)
st = git("status", "--porcelain=v1", "-z", "--untracked-files=all")
parts = st.stdout.split("\0")
files, deleted, skipped, total, i = [], [], [], 0, 0
while i < len(parts):
    entry = parts[i]; i += 1
    if len(entry) < 4:
        continue
    code, path = entry[:2], entry[3:]
    if code[0] in "RC":
        old = parts[i] if i < len(parts) else ""; i += 1
        if old: deleted.append(old)
    if "D" in code:
        deleted.append(path); continue
    if os.path.islink(path) or not os.path.isfile(path):
        skipped.append({"path": path, "why": "link or not a file"}); continue
    size = os.path.getsize(path)
    if size > MAX_FILE or total + size > MAX_TOTAL:
        skipped.append({"path": path, "why": "too large for one publish"}); continue
    data = open(path, "rb").read()
    if b"\0" in data[:8000]:
        skipped.append({"path": path, "why": "binary"}); continue
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        skipped.append({"path": path, "why": "not UTF-8"}); continue
    total += size
    files.append({"path": path, "content": text})
remote = git("remote", "get-url", "origin").stdout.strip()
head = git("rev-parse", "HEAD").stdout.strip()
print("@@CHANGES@@" + json.dumps({"remote": remote, "base": head, "files": files, "deleted": deleted, "skipped": skipped}))
"""


def collect_changes(session: str, repo: str, folder: str = "") -> dict:
    """What `computer_publish` sends: the changed files of a checkout made by computer_repo. The GitHub token never comes here; the app commits them."""
    parsed = re.fullmatch(r"([A-Za-z0-9_.-]{1,100})/([A-Za-z0-9_.-]{1,100})", str(repo or ""))
    if not parsed:
        return {"ok": False, "error": "repo must be owner/name"}
    owner, name = parsed.group(1), parsed.group(2)
    folder = str(folder or "").strip() or f"repos/{owner}-{name}"
    try:
        safe_path(session, folder)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    out = run_command(session, "python3 -c " + shell_quote(COLLECT_SCRIPT), folder, 60, 6_000_000, promote=False)
    if not out.get("ok") or out.get("exit_code") != 0:
        return {"ok": False, "error": "could not read the changes: " + str(out.get("error") or out.get("output") or "")[:300]}
    try:                                             # stderr is merged into the output: read only what follows the marker
        data = json.loads(str(out["output"]).split("@@CHANGES@@", 1)[1])
    except (ValueError, IndexError):
        return {"ok": False, "error": "could not read the changes (is that folder a checkout from computer_repo?)"}
    if not re.search(rf"github\.com[/:]{re.escape(owner)}/{re.escape(name)}(\.git)?/?$", str(data.get("remote", "")), re.I):
        return {"ok": False, "error": f"that folder is not a checkout of {owner}/{name}"}
    return {"ok": True, "repo": f"{owner}/{name}", "base": data.get("base", ""), "files": data.get("files", []), "deleted": data.get("deleted", []), "skipped": data.get("skipped", [])}


# ---------------------------------------------------------------- the two shortcuts that replace dozens of API calls
GITHUB_URL = re.compile(r"^https://github\.com/([A-Za-z0-9_.-]{1,100})/([A-Za-z0-9_.-]{1,100}?)(?:\.git)?/?$")


def parse_repo_url(url: str) -> tuple[str, str] | None:
    m = GITHUB_URL.match(str(url or "").strip())
    if not m or m.group(1) in (".", "..") or m.group(2) in (".", ".."):
        return None
    return m.group(1), m.group(2)


def shell_quote(value: str) -> str:
    import shlex
    return shlex.quote(str(value))


def repo_summary_command(folder: str) -> str:
    """One shell snippet that describes a checkout: size, files, languages, top level."""
    return (
        f"cd {shell_quote(folder)} && echo \"commit: $(git log -1 --format='%h %s' 2>/dev/null | cut -c1-100)\" && "
        "echo \"files: $(git ls-files 2>/dev/null | wc -l)  size: $(du -sh . 2>/dev/null | cut -f1)\" && "
        "echo \"languages: $(git ls-files 2>/dev/null | sed -n 's/.*\\.\\([A-Za-z0-9]\\{1,6\\}\\)$/\\1/p' | sort | uniq -c | sort -rn | head -6 | awk '{printf \"%s(%s) \", $2, $1}')\" && "
        "echo 'top level:' && ls -1 | head -40"
    )


# Measured 2026-11-15 (live check): a fresh checkout of a 3,000-file repository took 4-6 minutes on the persistent mount (~25-55 ms per file, three times: the
# extraction, the loose git objects of the baseline commit, the index). It is now built on the LOCAL disk (seconds), packed into one git pack, and only then copied
# into the home folder with many parallel `cp` (the mount is latency-bound, not bandwidth-bound).
PUBLISH_LOCAL_SH = (
    # A checkout is built on the local disk and STAYS there ($FAST/<dst>, one rename); the home folder only gets a symlink to it. Copying thousands of files
    # (or deleting the old tree) on the persistent mount took minutes (live check 2026-11-15: the clone job outlived a 200 s wait) and raced on mkdir.
    'publish_local() { src="$1"; dst="$2"; D="$(pwd)/$dst"; F="${FAST:-$(pwd)/../.fast}/$dst"; '
    'mkdir -p "$(dirname "$F")" "$(dirname "$D")" || return 1; chmod 700 "${FAST:-$(pwd)/../.fast}" 2>/dev/null; '
    'rm -rf "$F.new"; mv "$src" "$F.new" || return 1; rm -rf "$F"; mv "$F.new" "$F" || return 1; '
    'if [ -L "$D" ]; then rm -f "$D"; elif [ -e "$D" ]; then mv "$D" "$D.old.$$" && { nohup rm -rf "$D.old.$$" >/dev/null 2>&1 & }; fi; '
    'ln -s "$F" "$D"; }; '
)


def repo_fetch(session: str, url: str, ref: str = "", signed_url: str = "") -> dict:
    """Public GitHub repository -> ~/repos/<owner>-<name> in ONE call (shallow clone; tarball when git is blocked). Private repositories are not fetched here:
    no GitHub token is ever put in this computer."""
    parsed = parse_repo_url(url)
    if not parsed:
        return {"ok": False, "error": "give a public https://github.com/<owner>/<repo> address"}
    owner, name = parsed
    ref = str(ref or "").strip()
    if ref and not re.fullmatch(r"[A-Za-z0-9_./-]{1,100}", ref):
        return {"ok": False, "error": "bad branch or tag name"}
    folder = f"repos/{owner}-{name}"
    clone_url = f"https://github.com/{owner}/{name}.git"
    branch = f"--branch {shell_quote(ref)} " if ref else ""
    tar_ref = ref or "HEAD"
    q = shell_quote(folder)
    tar_url = shell_quote(f"https://codeload.github.com/{owner}/{name}/tar.gz/{tar_ref}")
    marker = re.sub(r"[^A-Za-z0-9_.-]", "_", tar_ref)[:100]          # a snapshot of THIS ref fetched minutes ago is reused (the Studio's GitHub link is slow)
    api_url = shell_quote(f"https://api.github.com/repos/{owner}/{name}/tarball/{tar_ref}")
    signed = str(signed_url or "").strip()       # a PRIVATE repository: the app asked GitHub for a short-lived download address with its own token and passes only that address (the token itself never comes here)
    if signed:
        if not re.fullmatch(r"https://codeload\.github\.com/[A-Za-z0-9_./?=&%~+-]{1,1500}", signed):
            return {"ok": False, "error": "bad download address"}
        tar_url = api_url = shell_quote(signed)
    second_try = "false" if signed else "fetch_tar " + api_url     # the signed address is one source: asking it twice only doubles the wait
    max_time = 420 if signed else 70            # a big private tarball over the Studio's slow GitHub link needs minutes (live bench 2026-11-23: 349 s for ~40 MB); a stall is still caught by --speed-limit
    # The Studio's links to GitHub change from hour to hour: one live probe saw `git clone` give up after 44 s while codeload answered in under a second,
    # a later bench saw both tarball sources stall (28 s lost) and the clone succeed. So the tarball (codeload, then the API tarball) and a shallow clone
    # RACE: the first complete copy wins and the other download is stopped. A tarball copy becomes a local git checkout (a baseline commit, so `changes` /
    # publish still see what the model edits).
    t_dir, g_dir = '"$L/t"', '"$L/g"'               # on the LOCAL disk (see PUBLISH_LOCAL_SH)
    script = (
        f"set -e; mkdir -p repos; FAST={shell_quote(str(fast_home(session)))}; L=$(mktemp -d /tmp/crepo.XXXXXX); trap 'rm -rf \"$L\"' EXIT; {PUBLISH_LOCAL_SH}"
        # (2026-11-14 live check: `git fetch` inside an existing checkout on the persistent mount died with "Failed to checksum .git/objects/pack/tmp_pack" and left no folder;
        #  an older checkout is therefore replaced by a fresh tarball/clone download, as a missing one is)
        f"if [ -n \"$(find {q}/.git/FETCHED_{marker} -mmin -15 2>/dev/null)\" ]; then echo \"reused the copy fetched under 15 min ago\"; "
        f"else mkdir -p {t_dir}; set +e; "
        f"fetch_tar() {{ curl -fsSL --connect-timeout 10 --speed-limit 20000 --speed-time 12 --retry 2 --max-time {max_time} \"$1\" | tar xz -C {t_dir} --strip-components=1; }}; "
        f"killtree() {{ for c in $(pgrep -P \"$1\" 2>/dev/null); do killtree \"$c\"; done; kill \"$1\" 2>/dev/null; }}; "
        f"( if fetch_tar {tar_url}; then touch {t_dir}.ok; else echo \"codeload failed at ${{SECONDS}}s; trying the API tarball\"; rm -rf {t_dir}; mkdir -p {t_dir}; {second_try} && touch {t_dir}.ok || echo \"tarballs failed at ${{SECONDS}}s\"; fi ) & pt=$!; "
        f"( git -c http.lowSpeedLimit=2000 -c http.lowSpeedTime=20 clone -q --depth 1 --single-branch {branch}{shell_quote(clone_url)} {g_dir} && touch {g_dir}.ok || echo \"git clone failed at ${{SECONDS}}s\" ) & pg=$!; "
        f"win=; while :; do "
        f"if [ -f {t_dir}.ok ]; then win=tar; break; fi; if [ -f {g_dir}.ok ]; then win=git; break; fi; "
        f"if ! kill -0 $pt 2>/dev/null && ! kill -0 $pg 2>/dev/null; then [ -f {t_dir}.ok ] && win=tar; [ -f {g_dir}.ok ] && win=git; break; fi; sleep 0.5; done; "
        f"killtree $pt; killtree $pg; wait 2>/dev/null; set -e; "
        f"if [ \"$win\" = tar ]; then echo \"downloaded (tarball) in ${{SECONDS}}s\"; "
        f"(cd {t_dir} && git init -q && git remote add origin {shell_quote(clone_url)} && git add -A && git -c user.name=computer -c user.email=computer@local commit -qm {shell_quote('snapshot ' + (ref or 'HEAD'))} >/dev/null 2>&1; git repack -adq >/dev/null 2>&1; git prune-packed >/dev/null 2>&1 || true); echo \"git baseline (local) at ${{SECONDS}}s\"; "
        f"publish_local {t_dir} {q}; echo \"copied into the home folder at ${{SECONDS}}s\"; "
        f"elif [ \"$win\" = git ]; then echo \"downloaded (git clone) in ${{SECONDS}}s\"; (cd {g_dir} && git gc -q >/dev/null 2>&1 || true); publish_local {g_dir} {q}; echo \"copied into the home folder at ${{SECONDS}}s\"; "
        f"else echo \"every source failed at ${{SECONDS}}s\"; exit 1; fi; "
        f"touch {q}/.git/FETCHED_{marker}; fi; "
        f"{repo_summary_command(folder)}"
    )
    # a big repository (tar + git baseline commit) used to starve the 2 vCPUs so that the Studio answered the next calls with nothing: run it at the lowest priority
    started = job_start(session, "nice -n 19 ionice -c3 bash -c " + shell_quote(script) if shutil.which("ionice") else "nice -n 19 bash -c " + shell_quote(script), f"repo {owner}/{name}")
    if not started.get("ok"):
        return started
    job_id = started["id"]
    # the ModelScope gateway can end a long call with an empty (null) result well before 45 s (the bench saw it at ~30 s):
    # answer within 12 s; the download keeps running as a job the model reads with computer_job action=log
    deadline = time.time() + 12
    while time.time() < deadline:
        log = job_log(session, job_id, 60)
        if log.get("ok") and not log.get("running"):
            if log.get("exit_code") == 0:
                return {"ok": True, "path": folder, "summary": log["output"], "seconds": log["seconds"]}
            return {"ok": False, "error": "could not fetch the repository (is GitHub reachable from this Studio, and is the repository public?)", "output": log["output"][-600:]}
        time.sleep(1.5)
    return {"ok": True, "path": folder, "job": job_id, "summary": "", "message": "still downloading; read progress with computer_job action=log id=" + job_id + ", then search it"}


def search_command(pattern: str, path: str = ".", glob: str = "") -> str:
    """ripgrep when installed, grep otherwise; line-numbered, bounded. Symlinks are followed: a checkout lives on the local disk and the home folder only holds a link to it, so a search from the home folder (`.`) found nothing without -L / -R (Nova run 6dde88f5, 2026-11-16: «no matches» for a word in 10 files)."""
    g = f"-g {shell_quote(glob)} " if glob else ""
    inc = f"--include={shell_quote(glob)} " if glob else ""              # the grep fallback (before ripgrep is installed) must honour the file filter too
    return (f"if command -v rg >/dev/null; then rg -L -j 32 -n --no-heading -S --max-columns 200 -m 20 {g}-e {shell_quote(pattern)} {shell_quote(path)}; "
            f"else grep -RIn --max-count=20 --exclude-dir=.git --exclude-dir=node_modules --exclude-dir=.cache {inc}-E -e {shell_quote(pattern)} {shell_quote(path)}; fi | head -n 120")


def search_files(session: str, pattern: str, path: str = ".", glob: str = "") -> dict:
    if not str(pattern or "").strip():
        return {"ok": False, "error": "give a pattern"}
    try:
        safe_path(session, path)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    out = run_command(session, search_command(str(pattern)[:300], str(path or ".")[:300], str(glob or "")[:100]), ".", 60)
    if not out.get("ok"):
        return out
    if out.get("running"):                      # a slow search keeps running as a job; what it found so far is returned at once
        return {"ok": True, "running": True, "id": out["id"], "matches": out["output"] or "(nothing yet)", "seconds": out["seconds"], "hint": out["hint"]}
    return {"ok": True, "matches": out["output"] or "(no matches)", "seconds": out["seconds"]}


# ---------------------------------------------------------------- status and the API entry points
def status(session: str = "") -> dict:
    ROOT.mkdir(parents=True, exist_ok=True)
    try:
        usage = shutil.disk_usage(ROOT)
        unbounded = usage.total > 1 << 50          # a network disk that reports an absurd size (e.g. 16 EiB): its real room is unknown, only our own per-session quota counts
        disk = {"free_gb": None if unbounded else round(usage.free / 1024 ** 3, 1), "total_gb": None if unbounded else round(usage.total / 1024 ** 3, 1), "note": "filesystem reports no real limit" if unbounded else ""}
    except OSError:
        disk = {}
    tools = {name: bool(shutil.which(name)) for name in TOOL_NAMES}
    with _LOCK:
        active_jobs, active_commands, active_desktops = _global_counts_locked()
        available_mb = _mem_available_mb()
        desktop_owned = bool(session and digest(session)[:24] in _ACTIVE_DESKTOPS)
        desktop_available = not active_desktops or desktop_owned
        can_accept = (desktop_available
                      and active_jobs + active_commands < MAX_GLOBAL_JOBS
                      and available_mb is not None and available_mb - TASK_HEADROOM_MB * (active_jobs + active_commands) >= MIN_AVAILABLE_MB)
    reply = {"ok": True, "isolation": "private unprivileged user, no new privileges, memory/process/file limits, clean environment" if is_root() else "same user as the Studio (not root): environment cleaned, limits applied",
             "persistent": str(ROOT).startswith("/mnt/workspace"), "store": str(ROOT), "disk": disk, "tools": tools,
             "limits": {"command_seconds": MAX_TIMEOUT, "foreground_seconds": FG_SECONDS, "jobs_per_session": MAX_JOBS, "global_jobs": MAX_GLOBAL_JOBS,
                        "disk_gb": QUOTA_BYTES // 1024 ** 3, "memory_gb": round(MEMORY_KILL / 1024 ** 3, 2),
                        "minimum_available_mb": MIN_AVAILABLE_MB},
             "capacity": {"can_accept": can_accept, "active_jobs": active_jobs, "active_commands": active_commands,
                          "active_desktops": active_desktops, "available_mb": available_mb},
             "egress": STATE["egress"], "egress_secure": egress_secure(), "egress_strict": os.environ.get("COMPUTER_EGRESS_STRICT", "0").strip() == "1",
             "egress_proxy": bool(egress_proxy_env()),
             "storage_mode": "persistent" if str(ROOT).startswith("/mnt/workspace") else "ephemeral",
             "toolchain": STATE.get("toolchain", "not checked"), "apt_sources": dict(STATE.get("apt_sources", {}))}
    if session:
        home = session_home(session)
        reply["your_disk_mb"] = round(session_size(home) / 1024 ** 2, 1) if home.exists() else 0
        reply["jobs_running"] = sum(1 for j in _jobs(session).values() if j.get("exit_code") is None)
    return reply



# ---------------------------------------------------------------- patch + test (2026-11-04: fewer tokens per change, one call per test run)
TOOL_NAMES = ("python3", "pip", "node", "npm", "git", "gh", "rg", "fdfind", "jq", "gcc", "make", "curl", "unzip", "patch", "ffmpeg", "convert", "pandoc",
              "pdftotext", "sqlite3", "shellcheck", "go", "cargo", "java", "libreoffice", "tesseract", "ocrmypdf", "qpdf", "inkscape", "gimp", "audacity", "jupyter")
MAX_PATCH = 400_000


def patch_files(session: str, diff: str, cwd: str = ".") -> dict:
    """Apply a unified diff (git format or plain `diff -u`) inside the session's home: `git apply` in a git checkout, else `patch -p1`, with a
    dry run first so a patch that does not fit changes nothing. Far fewer generated tokens than rewriting files."""
    text = str(diff or "")
    if not text.strip():
        return {"ok": False, "error": "empty patch"}
    if len(text.encode("utf-8")) > MAX_PATCH:
        return {"ok": False, "error": f"a patch is limited to {MAX_PATCH // 1000} KB; split it"}
    if not text.endswith("\n"):
        text += "\n"
    name = ".cache/patches/" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:12] + ".diff"
    wrote = write_file(session, name, text)
    if not wrote.get("ok"):
        return wrote
    cmd = (f"P=\"$HOME\"/{shell_quote(name)}; "
           "if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then "
           "git apply --check --recount --whitespace=nowarn \"$P\" && git apply --recount --whitespace=nowarn -v \"$P\" 2>&1 && echo PATCH_OK via git; "
           "else for n in 1 0; do if patch -p$n --dry-run --forward -s < \"$P\" >/dev/null 2>&1; then patch -p$n --forward < \"$P\" && echo PATCH_OK via patch -p$n; exit 0; fi; done; "
           "patch -p1 --dry-run --forward < \"$P\"; exit 1; fi")
    out = run_command(session, cmd, cwd, 60, promote=False)
    if not out.get("ok"):
        return out
    applied = "PATCH_OK" in str(out.get("output", ""))
    files = sorted(set(re.findall(r"^\+\+\+ (?:b/)?(\S+)", text, re.M)) - {"/dev/null"})
    return {"ok": applied, "files": files[:200], "output": out.get("output", ""), **({} if applied else {"error": "the patch does not apply here (nothing was changed)"}), "cwd": out.get("cwd", cwd)}


TEST_DETECT = (
    "if [ -f package.json ] && grep -q '\"test\"' package.json; then if [ -f pnpm-lock.yaml ] && command -v pnpm >/dev/null; then echo 'pnpm test'; "
    "elif [ -f yarn.lock ] && command -v yarn >/dev/null; then echo 'yarn test'; else echo 'npm test --silent'; fi; "
    "elif [ -f pyproject.toml ] || [ -f pytest.ini ] || [ -f setup.cfg ] || [ -d tests ] || compgen -G 'test_*.py' >/dev/null || compgen -G '*_test.py' >/dev/null; then echo 'python3 -m pytest -q -x || python3 -m unittest discover -q'; "
    "elif [ -f go.mod ]; then echo 'go test ./...'; elif [ -f Cargo.toml ]; then echo 'cargo test --quiet'; "
    "elif [ -f Makefile ] && grep -q '^test:' Makefile; then echo 'make test'; else echo ''; fi"
)


def run_tests(session: str, cwd: str = ".", command: str = "") -> dict:
    """Run the project's tests in the background (they often take longer than one call): the runner is detected from the project files
    unless `command` is given. Returns a job id to read with job_log."""
    cmd = str(command or "").strip()
    if not cmd:
        found = run_command(session, TEST_DETECT, cwd, 15, promote=False)
        if not found.get("ok"):
            return found
        lines = str(found.get("output") or "").strip().splitlines()
        cmd = lines[-1].strip() if lines else ""
        if not cmd:
            return {"ok": False, "error": "no test runner found here (package.json test script, pytest, go.mod, Cargo.toml or a Makefile test target); pass command"}
    try:
        workdir = safe_path(session, cwd)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    rel = str(workdir.relative_to(session_home(session))) if workdir != session_home(session) else "."
    started = job_start(session, f"cd {shell_quote(rel)} && ( {cmd} ) 2>&1 | tail -n 400; echo TESTS_EXIT=${{PIPESTATUS[0]}}", "tests")
    if started.get("ok"):
        started["command"] = cmd
        started["cwd"] = rel
    return started


def tools_inventory(session: str = "") -> dict:
    """Which tools and workstation applications this computer has right now."""
    return {"ok": True, "tools": {name: bool(shutil.which(name)) for name in TOOL_NAMES}, "apps": workspace_apps_status(),
            "toolchain": STATE.get("toolchain", "not checked"), "devtools": STATE.get("devtools", "not started"),
            "apt_cache": str(apt_cache_dir())}

def api_box_status(body: str = "") -> str:
    session = ""
    try:
        payload = json.loads(unwrap_body(body) or "{}")
        if isinstance(payload, dict):
            session = str(payload.get("session") or "").strip()
    except (TypeError, ValueError):
        session = ""
    return json.dumps(status(session), ensure_ascii=False)


def unwrap_body(body: str) -> str:
    """The Studio gateway has a request filter that answers 403 to some command text (a live probe: `echo hello; echo world`): the app sends the job as `b64:<base64 of the JSON>`."""
    text = str(body or "")
    if text.startswith("b64:"):
        import base64
        return base64.b64decode(text[4:].encode("ascii"), validate=True).decode("utf-8")
    return text


BATCH_MAX_STEPS = 8
BATCH_BUDGET_S = float(os.environ.get("BOX_BATCH_BUDGET_S", "20"))   # the gateway can drop a call near 30 s: start no new step after this


def _dispatch_inner(session: str, action: str, job: dict) -> dict:
    if action == "run":
        out = run_command(session, job.get("command", ""), job.get("cwd", "."), int(job.get("timeout") or DEFAULT_TIMEOUT))
    elif action == "write":
        out = write_file(session, job.get("path", ""), job.get("content", ""))
    elif action == "read":
        out = read_path(session, job.get("path", "."), job.get("start_line"), job.get("max_lines"))
    elif action == "job_start":
        out = job_start(session, job.get("command", ""), job.get("name", ""))
    elif action == "job_log":
        out = job_log(session, job.get("id", ""), int(job.get("tail") or 60))
    elif action == "job_stop":
        out = job_stop(session, job.get("id", ""))
    elif action == "job_list":
        out = job_list(session)
    elif action == "edit":
        out = edit_file(session, job.get("path", ""), job.get("old", ""), job.get("new", ""), bool(job.get("replace_all")), job.get("edits"))
    elif action == "changes":
        out = collect_changes(session, job.get("repo", ""), job.get("dir", ""))
    elif action == "repo":
        out = repo_fetch(session, job.get("url", ""), job.get("ref", ""), job.get("signed_url", ""))
    elif action == "search":
        out = search_files(session, job.get("pattern", ""), job.get("path", "."), job.get("glob", ""))
    elif action == "status":
        out = status(session)
    elif action == "patch":
        out = patch_files(session, job.get("diff", ""), job.get("cwd", "."))
    elif action == "test":
        out = run_tests(session, job.get("cwd", "."), job.get("command", ""))
    elif action == "tools":
        out = tools_inventory(session)
    elif action == "apps":
        out = {"ok": True, "apps": workspace_apps_status(), "install_status": STATE.get("apps", "not started")}
    elif action == "bank":
        if str(job.get("bank_action") or "").lower() == "put" and over_quota(session):
            out = {"ok": False, "error": f"computer storage quota reached ({QUOTA_BYTES // 1024 ** 3} GB); free space first"}
        else:
            import computer_banks
            home = session_home(session)
            out = computer_banks.perform(
                home, job, quota_bytes=QUOTA_BYTES, used_bytes=dir_size(home),
                path_resolver=lambda value: safe_path(session, value),
                owner_uid=session_uid(session) if is_root() else None,
            )
    else:
        out = {"ok": False, "error": "unknown action " + action[:30]}
    return out


def _dispatch(session: str, action: str, job: dict) -> dict:
    """One action, recorded in the session's live activity feed (start -> done / failed, with live output for commands)."""
    if action == "activity":
        return activity_since(session, int(job.get("since") or 0), int(job.get("limit") or 20))
    if action in _QUIET_ACTIONS:
        return _dispatch_inner(session, action, job)
    entry = note_activity(session, "shell", action, _act_detail(action, job))
    _LIVE_ENTRY[threading.get_ident()] = entry
    out: dict = {}
    _screen_line(session, action, job, None)
    try:
        out = _dispatch_inner(session, action, job)
        return out
    finally:
        _LIVE_ENTRY.pop(threading.get_ident(), None)
        finish_activity(entry, out if isinstance(out, dict) else {})
        _screen_line(session, action, job, out if isinstance(out, dict) else {})


# What the model does must be visible ON the computer's own screen (owner 2026-11-16: not in a panel under it). The desktop's "Model Computer" window tails
# ~/.activity.log; commands already write their output there (_log_activity), so every OTHER action (read, search, edit, write, test, fetch, publish) adds one short line.
_SCREEN_SKIP = {"run", "status", "activity", "job_list", "shot", "frame"}


def _screen_line(session: str, action: str, job: dict, out: dict | None) -> None:
    """One line per action in the session's ~/.activity.log: '▶ read path' when it starts, '   ✔ …' / '   ✖ …' when it ends. Never fails the action."""
    if action in _SCREEN_SKIP:
        return
    try:
        detail = _act_detail(action, job)
        if out is None:
            text = f"\n▶ {action}" + (f"  {detail}" if detail else "") + "\n"
        else:
            ok = bool(out.get("ok")) and out.get("exit_code") in (None, 0)
            note = out.get("error") or out.get("message") or out.get("summary") or ""
            if not note and isinstance(out.get("output"), str):
                note = out["output"].strip().splitlines()[-1] if out["output"].strip() else ""
            if not note and isinstance(out.get("content"), str):
                note = f"{len(out['content'])} characters"
            text = ("   ✔ " if ok else "   ✖ ") + str(note)[:160].replace("\n", " ") + "\n"
        home = session_home(session)
        if not home.is_dir():              # the very first action of a session creates the home itself: nothing to write into yet
            return
        path = home / ".activity.log"
        if path.exists() and path.stat().st_size > 300_000:
            path.write_text("", encoding="utf-8")
        with path.open("a", encoding="utf-8") as handle:
            handle.write(text)
    except Exception:                                          # noqa: BLE001
        pass


def run_batch(session: str, steps) -> dict:
    """Several actions in ONE round trip (each Studio call costs ~1.8 s of gateway time). Steps run in order; the first failure stops the rest
    unless continue_on_error is set; a step that would start after the time budget is reported as not run, so the call always answers in time."""
    if not isinstance(steps, list) or not steps:
        return {"ok": False, "error": "give steps: a list of actions"}
    t0 = time.time()
    results = []
    for i, step in enumerate(steps[:BATCH_MAX_STEPS]):
        if not isinstance(step, dict):
            results.append({"ok": False, "error": "step is not an object"}); break
        act = str(step.get("action") or "")
        if act in ("batch", "changes"):
            results.append({"action": act, "ok": False, "error": "not allowed inside a batch"}); break
        if time.time() - t0 > BATCH_BUDGET_S:
            results.extend({"action": str((s or {}).get("action") or ""), "ok": False, "skipped": True, "error": "not run: time budget of this call used; send it again"} for s in steps[i:BATCH_MAX_STEPS] if isinstance(s, dict))
            break
        if act == "run":                     # a long command must not carry the whole call past the gateway's cut
            step = {**step, "timeout": max(5, min(int(step.get("timeout") or DEFAULT_TIMEOUT), int(BATCH_BUDGET_S + 8 - (time.time() - t0))))}
        try:
            r = _dispatch(session, act, step)
        except Exception as exc:  # noqa: BLE001
            r = {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:240]}"}
        r["action"] = act
        results.append(r)
        if (not r.get("ok") or r.get("exit_code") not in (None, 0)) and not step.get("continue_on_error"):
            break                                # a failed step or a command that exited non-zero stops the rest

    return {"ok": True, "results": results, "seconds": round(time.time() - t0, 2), "dropped": max(0, len(steps) - BATCH_MAX_STEPS)}


def api_box_do(body: str) -> str:
    started_at = time.monotonic()
    try:
        job = json.loads(unwrap_body(body) or "{}")
        if not isinstance(job, dict):
            raise ValueError("not an object")
    except ValueError:
        return json.dumps({"ok": False, "error": "bad request"})
    session = str(job.get("session") or "").strip()
    if not session:
        return json.dumps({"ok": False, "error": "no session"})
    action = str(job.get("action") or "")
    extra = owner_env(job.get("env"))
    if extra:
        _SECRETS[session] = {v for k, v in extra.items() if k in ("GH_TOKEN", "GITHUB_TOKEN")} | {extra["GIT_CONFIG_VALUE_0"].rsplit(" ", 1)[-1]}
    _CALL.env = extra
    try:
        out = run_batch(session, job.get("steps")) if action == "batch" else _dispatch(session, action, job)
    except Exception as exc:  # noqa: BLE001
        out = {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:240]}"}
    finally:
        _CALL.env = None
    if out.get("ok") and action in ("run", "repo", "read", "write", "edit", "job_start", "patch", "test", "batch", "bank", "apps"):
        try:
            tips = welcome(session)                        # once per session, never repeated
        except Exception:  # noqa: BLE001 - a tip must never turn a good answer into an empty Gradio error
            tips = ""
        if tips:
            out["tips"] = tips
    if isinstance(out, dict):
        out["server_ms"] = round((time.monotonic() - started_at) * 1000)     # time INSIDE the handler: the rest of what a client waits is queue/gateway (live probe 2026-11-14: ~10 s per call, unexplained)
    return mask_secrets(session, json.dumps(out, ensure_ascii=False))
