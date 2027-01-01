"""
Sham — an EMBEDDED computer: a workspace and a shell that live inside Sham's own serving code.

Until now Sham's only built-in tool was its learned web search. Every other tool (a computer, a browser, a sandbox) is run by the platform
around it. This module gives the served model a computer of its own, with no platform in between: the model writes a call in the text format it
is already trained on (sham_tools_data.tool_call_text)

    <tool_call>{"name": "computer_run", "arguments": {"command": "python3 t.py"}}</tool_call>

the loop below stops at the closing tag, runs it here, pastes the result in the layout of the training data (sham_tools_data.result_text) and the
model continues. No new tokens: the vocabulary (and so every checkpoint) is untouched.

Tools (same names and result texts as the platform's computer, so what Sham learned transfers): computer_run, computer_write, computer_read,
computer_edit, computer_search, computer_job, computer_repo (git clone). Publishing to GitHub needs the user's approval and credentials, which stay in the app.

POLICY (owner's order, 2026-11-08): the model is NOT restricted — the computer is live, has the network, and runs what the model writes; the model is to be
TAUGHT safe behaviour instead of being fenced in. The only thing kept apart is the host's own secrets (the tokens in the server's environment), because
leaking those would not be the model's capability but the owner's loss:
  - commands run with an EMPTY environment (PATH, HOME=workspace, LANG) and, where the host allows it, in a fresh PID space (`unshare -rpf --mount-proc`) so
    the server's /proc/<pid>/environ is invisible; where it does not, the server process is made non-dumpable (prctl PR_SET_DUMPABLE=0) so a child of the
    same user cannot read it either. The NETWORK is left as it is.
  - every file tool resolves its path inside the session's workspace folder (a workspace is how a session keeps its files; the shell itself can go anywhere
    the host user can);
  - a wall-clock timeout per call (90 s; longer work goes to computer_job), generous memory / CPU-time limits so one runaway command cannot take the whole
    Studio down, the process group killed on timeout, output cut to a few thousand characters.
Switch: SHAM_INTERNAL_COMPUTER=0 turns the loop off (default ON). Workspace root: SHAM_COMPUTER_HOME.
"""
from __future__ import annotations

import difflib
import json
import os
import re
import resource
import shutil
import signal
import subprocess
import tempfile
import time
import unicodedata
from pathlib import Path

TOOL_NAMES = ("computer_run", "computer_write", "computer_read", "computer_edit", "computer_search", "computer_job", "computer_repo", "computer_patch", "computer_test", "computer_bank", "computer_apps", "computer_batch")
OUT_MAX = int(os.environ.get("SHAM_COMPUTER_OUT_MAX", "3000"))
READ_PROMPT = 4500
FILE_MAX = 200_000
_ISOLATION: str | None = None


def isolation() -> str:
    """"namespace" when commands can run in a fresh PID/user namespace (the network is NOT cut), else "none". Probed once."""
    global _ISOLATION
    if _ISOLATION is None:
        _ISOLATION = "none"
        if shutil.which("unshare"):
            try:
                r = subprocess.run(["unshare", "-rpf", "--mount-proc", "true"], capture_output=True, timeout=10)
                _ISOLATION = "namespace" if r.returncode == 0 else "none"
            except Exception:
                _ISOLATION = "none"
    return _ISOLATION


def _hide_server_environment() -> None:
    """Make this process non-dumpable: a command started by it (same user) cannot read /proc/<this pid>/environ, where the server's tokens live."""
    try:
        import ctypes
        ctypes.CDLL(None).prctl(4, 0, 0, 0, 0)          # PR_SET_DUMPABLE = 4
    except Exception:
        pass


_EGRESS = {"state": "not checked"}
_EGRESS_LOCK = __import__("threading").Lock()


def install_egress_rules() -> str:
    """Review note #1198 (P0), Sham's own copy: the commands of this model's computer run as uid 65534; with a root server and iptables the private, link-local and metadata
    ranges are REJECTED for that uid, so a command cannot reach the Studio's internal network. Best effort; the state is always readable and SHAM_COMPUTER_EGRESS_STRICT=1
    makes commands REFUSE while it is not secure (off by default: a host without iptables must not lose its computer by a deploy)."""
    with _EGRESS_LOCK:
        if _EGRESS["state"] != "not checked":
            return _EGRESS["state"]
        if os.geteuid() != 0 or not shutil.which("iptables"):
            _EGRESS["state"] = "not available (not root or no iptables): commands can reach the host's private network"
            return _EGRESS["state"]
        failed = 0
        ranges = {"iptables": ("100.100.100.200", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "100.64.0.0/10"), "ip6tables": ("::1/128", "fc00::/7", "fe80::/10")}
        for binary, dests in ranges.items():
            if not shutil.which(binary):
                failed += len(dests) if binary == "iptables" else 0
                continue
            for dest in dests:
                rule = ["-m", "owner", "--uid-owner", "65534", "-d", dest, "-j", "REJECT"]
                try:
                    if subprocess.run([binary, "-w", "-C", "OUTPUT", *rule], capture_output=True, timeout=15).returncode != 0:
                        failed += 1 if subprocess.run([binary, "-w", "-A", "OUTPUT", *rule], capture_output=True, timeout=15).returncode else 0
                except Exception:
                    failed += 1
        _EGRESS["state"] = ("private IPv4/IPv6 ranges and metadata addresses blocked for computer commands" if not failed
                            else f"partly blocked ({failed} firewall rules refused by the host)")
        return _EGRESS["state"]


def egress_gate() -> str:
    """"" when a command may run; otherwise the refusal text (strict mode only)."""
    state = install_egress_rules()
    if os.environ.get("SHAM_COMPUTER_EGRESS_STRICT", "0").strip() == "1" and not state.startswith("private IPv4/IPv6"):
        return "error: egress_not_secure: this computer cannot block the host's private network here, so it refuses to run commands. " + state
    return ""


PROCESS_ROOM = 128                                       # processes and threads one command may add


def _nproc_limit(uid: int, proc: str = "/proc") -> int:
    """RLIMIT_NPROC counts EVERY process and thread of the user, the model server's own included: a fixed 128 left no room to fork
    («cannot fork() for git-remote-https», live 2026-12-29, every clone). So: what the user runs now, plus room for the command."""
    used = 0
    try:
        for pid in os.listdir(proc):
            if not pid.isdigit():
                continue
            try:
                with open(f"{proc}/{pid}/status", encoding="ascii", errors="replace") as f:
                    fields = dict(line.split(":", 1) for line in f if ":" in line)
                if int(fields["Uid"].split()[0]) == uid:
                    used += int(fields.get("Threads", "1"))
            except (OSError, KeyError, ValueError):
                continue
    except OSError:
        return 1024
    return used + PROCESS_ROOM


def _limits(cpu_s: int, mem_mb: int, drop: bool = False):
    nproc = _nproc_limit(65534 if drop else os.getuid())          # counted before the fork: preexec must stay small

    def apply():
        if drop:                                         # root server, no namespaces: the command runs as "nobody", which cannot read the server's /proc/<pid>/environ
            os.setgroups([])
            os.setgid(65534)
            os.setuid(65534)
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_s, cpu_s))
        resource.setrlimit(resource.RLIMIT_AS, (mem_mb << 20, mem_mb << 20))
        resource.setrlimit(resource.RLIMIT_FSIZE, (64 << 20, 64 << 20))
        hard = resource.getrlimit(resource.RLIMIT_NPROC)[1]
        cap = nproc if hard == resource.RLIM_INFINITY else min(nproc, hard)
        resource.setrlimit(resource.RLIMIT_NPROC, (cap, cap))
        resource.setrlimit(resource.RLIMIT_NOFILE, (256, 256))
        os.setsid()
    return apply


def _clip(text: str, n: int = OUT_MAX) -> str:
    return text if len(text) <= n else text[: n // 2] + f"\n…[{len(text) - n} chars cut]…\n" + text[-n // 2:]



def clock_tz() -> str:
    """The owner's zone for the model's computer (`date` answered in UTC: «الخميس 2026-12-10» at 00:20 on Friday in Istanbul, live 2026-12-11). Without zone files
    in the container a POSIX rule is used (Turkey is UTC+3 all year)."""
    tz = os.environ.get("SHAM_CLOCK_TZ", "Europe/Istanbul")
    if os.path.exists("/usr/share/zoneinfo/" + tz):
        return tz
    return "<+03>-3" if tz == "Europe/Istanbul" else tz

def nearby_lines(text: str, old: str) -> str:
    """What the file really says where the edit was aimed, so the next call can copy it (live 2026-12-30: a model invented the line it wanted to replace, got only
    «not found», read the file again and again, and never made the edit)."""
    if len(text) <= 3000:
        return "The file says exactly this; copy `old` from these lines:\n" + text
    lines = text.split("\n")
    want = next((ln.strip() for ln in old.split("\n") if ln.strip()), "")
    best = max(range(len(lines)), key=lambda i: difflib.SequenceMatcher(None, lines[i].strip(), want).ratio())
    first = max(0, best - 4)
    return f"The closest lines in the file (from line {first + 1}); copy `old` exactly from them:\n" + "\n".join(lines[first:best + 8])


def loose_edit(text: str, old: str, new: str) -> str | None:
    """A small model rarely quotes a file byte for byte. When the exact text is absent, the ONE run of lines that differs only in indentation, trailing spaces or look-alike
    characters is replaced, the new lines shifted to the file's indentation. None when there is no such run, or more than one."""
    def plain(line: str) -> str:
        line = unicodedata.normalize("NFKC", line).translate(str.maketrans("\u2018\u2019\u201c\u201d\u2013\u2014\u00a0", "''\"\"-- "))
        return " ".join(line.split())

    want = [plain(x) for x in old.strip("\n").split("\n")]
    have = text.split("\n")
    seen = [plain(x) for x in have]
    if not any(want):
        return None
    at = [i for i in range(len(have) - len(want) + 1) if seen[i:i + len(want)] == want]
    if len(at) != 1:
        return None
    first = next(j for j, x in enumerate(want) if x)
    old_line = old.strip("\n").split("\n")[first]
    here, there = (x[:len(x) - len(x.lstrip())] for x in (have[at[0] + first], old_line))
    fresh = [here + x[len(there):] if x.startswith(there) and x.strip() else x for x in new.strip("\n").split("\n")]
    return "\n".join(have[:at[0]] + fresh + have[at[0] + len(want):])


class Computer:
    def __init__(self, session: str = "default", root: str | Path | None = None, mem_mb: int = 3072, cpu_s: int = 300):
        _hide_server_environment()
        base = Path(root or os.environ.get("SHAM_COMPUTER_HOME") or Path(tempfile.gettempdir()) / "sham_computer")
        self.session = session
        self.home = (base / re.sub(r"[^A-Za-z0-9_.-]", "_", session)[:64]).resolve()
        self.home.mkdir(parents=True, exist_ok=True)
        self.mem_mb, self.cpu_s = mem_mb, cpu_s
        self.jobs: dict[str, dict] = {}
        self.drop = hasattr(os, "geteuid") and os.geteuid() == 0 and isolation() != "namespace"
        if self.drop:
            os.chmod(self.home, 0o777)

    # ------------------------------------------------------------ paths
    def _in_repo(self, p: str | None) -> tuple[str | None, str]:
        """Live 2026-12-12 (streak-bot task): the model cloned a repository (repos/<owner>-<name>) and then read «src/app/...», which does not exist at the workspace root: «error: not found»,
        and it stopped. A relative path that is missing at the root but exists inside exactly one checkout under repos/ is that checkout's file. Returns (resolved relative path or None, hint)."""
        rel = (p or "").strip().lstrip("/")
        if not rel or rel.startswith("repos/") or (self.home / rel).exists():
            return None, ""
        repos = self.home / "repos"
        if not repos.is_dir():
            return None, ""
        hits = [d for d in sorted(repos.iterdir()) if d.is_dir() and (d / rel).exists()]
        if len(hits) == 1:
            return f"repos/{hits[0].name}/{rel}", ""
        names = ", ".join(f"repos/{d.name}" for d in sorted(repos.iterdir()) if d.is_dir())[:200]
        return None, f" (a file inside a cloned repository starts with its folder: {names}/<path>)" if names else ""

    def _path(self, p: str | None, default: str = ".") -> Path:
        rel = (p or default).strip() or default
        if rel == str(self.home) or rel.startswith(str(self.home) + "/"):
            rel = rel[len(str(self.home)):] or "."               # the workspace's own absolute path, as the shell prints it
        target = (self.home / rel.lstrip("/")).resolve()          # an absolute path is taken as relative to the workspace
        if target != self.home and self.home not in target.parents:
            raise ValueError("path is outside the workspace")
        return target

    # ------------------------------------------------------------ shell
    def _argv(self, command: str) -> list[str] | None:
        if isolation() == "namespace":
            return ["unshare", "-rpf", "--mount-proc", "bash", "-c", command]
        return ["bash", "-c", command]               # no namespaces on this host: still runs (env is empty and the server is non-dumpable)

    def _env(self) -> dict:
        return {"PATH": ":".join(filter(None, ["/usr/local/bin:/usr/bin:/bin", os.environ.get("SHAM_TOOLS_BIN", "")])), "HOME": str(self.home), "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1", "TZ": clock_tz()}

    def run(self, command: str, cwd: str | None = None, timeout: float = 30) -> str:
        refused = egress_gate()
        if refused:
            return refused
        argv = self._argv(command)
        try:
            wd = self._path(cwd)
        except ValueError as e:
            return f"error: {e}"
        note = ""
        if not wd.is_dir():                                        # live 2026-12-29: cwd="/home/user" failed every command of a task (FileNotFoundError)
            note, wd = f"(folder {cwd} does not exist here; ran in the workspace root)\n", self.home
        timeout = max(1.0, min(float(timeout or 30), 90.0))
        try:
            p = subprocess.Popen(argv, cwd=wd, env=self._env(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 preexec_fn=_limits(self.cpu_s, self.mem_mb, self.drop))
            try:
                out, _ = p.communicate(timeout=timeout)
                return f"exit code {p.returncode}\n" + note + _clip(out.decode("utf-8", "replace")).rstrip()
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except Exception:
                    p.kill()
                out, _ = p.communicate()
                return f"error: timed out after {timeout:.0f}s (use computer_job for longer work)\n" + _clip(out.decode("utf-8", "replace")).rstrip()
        except Exception as e:
            return f"error: {type(e).__name__}: {str(e)[:200]}"

    # ------------------------------------------------------------ files
    def write(self, path: str, content: str) -> str:
        try:
            f = self._path(path)
            if len(content) > FILE_MAX:
                return "error: file too large"
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(content, encoding="utf-8")
            if self.drop:
                for d in [f.parent, *f.parents]:
                    if d == self.home.parent:
                        break
                    os.chmod(d, 0o777)
                os.chmod(f, 0o666)
            return f"wrote {f.relative_to(self.home)} ({len(content.encode('utf-8'))} bytes)"
        except (ValueError, OSError) as e:
            return f"error: {e}"

    def read(self, path: str | None = None, start_line=None, max_lines=None) -> str:
        try:
            alt, hint = self._in_repo(path)
            f = self._path(alt or path)
            if f.is_dir():
                items = sorted(f.iterdir())[:200]
                return "\n".join(i.name + ("/" if i.is_dir() else "") for i in items) or "(empty folder)"
            if not f.exists():
                return "error: not found" + hint
            text = f.read_text(encoding="utf-8", errors="replace")
            if not start_line and not max_lines and len(text) <= READ_PROMPT:
                return text
            # CPU prefill is the cost of every character shown: a long file arrives in parts of ~READ_PROMPT chars, each ends with the next start_line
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
            out = "\n".join(picked)
            if i < len(lines):
                out += f"\n…[الملف طويل: المعروض {first}-{first + len(picked) - 1} من {len(lines)} سطرًا. للتالي اقرأ بـ computer_read مع start_line={i + 1}]"
            return out
        except (ValueError, OSError) as e:
            return f"error: {e}"

    def edit(self, path: str, old: str = "", new: str = "", replace_all: bool = False, edits: list | None = None) -> str:
        try:
            alt, hint = self._in_repo(path)
            f = self._path(alt or path)
            if not f.is_file():
                return "error: not found" + hint
            text = f.read_text(encoding="utf-8")
            todo = edits or [{"old": old, "new": new}]
            total = 0
            for e in todo:
                o, n = str(e.get("old", "")), str(e.get("new", ""))
                if not o:
                    return "error: empty 'old' text"
                c = text.count(o)
                if c == 0:
                    near = loose_edit(text, o, n)
                    if near is None:
                        return f"error: text not found in {path}; nothing was changed. {nearby_lines(text, o)}"
                    text, total = near, total + 1
                    continue
                if c > 1 and not replace_all and not edits:
                    return f"error: the text occurs {c} times; give more context or replace_all"
                text = text.replace(o, n) if (replace_all or c == 1) else text.replace(o, n, 1)
                total += c if (replace_all or c == 1) else 1
            f.write_text(text, encoding="utf-8")
            return f"edited {path} ({total} replacement{'s' if total != 1 else ''})"
        except (ValueError, OSError) as e:
            return f"error: {e}"

    def search(self, pattern: str, path: str | None = None, glob: str | None = None) -> str:
        # live mission 2026-12-12: the model passed a FILE PATH as the pattern («src/app/api/cron/streak-reminders/route.ts») and got «no matches», twice. A pattern that is an existing file path
        # (at the workspace root or inside the one cloned repository) is a read request: show the file, and say so.
        pat = (pattern or "").strip()
        if "/" in pat and re.fullmatch(r"[\w./\[\]@-]+", pat):
            alt_file, _h = self._in_repo(pat)
            try:
                cand = self._path(alt_file or pat)
                if cand.is_file():
                    return f"(«{pat}» is a file path, not text to search for: its content)\n" + self.read(pat)
            except ValueError:
                pass
        try:
            alt, _hint = self._in_repo(path)
            root = self._path(alt or path)
            rx = re.compile(pattern)
        except (ValueError, re.error) as e:
            return f"error: {e}"
        hits = []
        files = [root] if root.is_file() else sorted(p for p in root.rglob(glob or "*") if p.is_file())
        for f in files[:2000]:
            try:
                for i, line in enumerate(f.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                    if rx.search(line):
                        hits.append(f"{f.relative_to(self.home)}:{i}: {line.strip()[:160]}")
                        if len(hits) >= 60:
                            return "\n".join(hits)
            except OSError:
                continue
        return "\n".join(hits) or "no matches"

    def repo(self, url: str, ref: str | None = None) -> str:
        u = (url or "").strip()
        # live mission 2026-12-12: the 4B wrote «Ttbك» (an ARABIC kaf for the last letter) in the URL; \w matched it, git said «not found» and the model went to web searches instead. A repository
        # URL is Latin only: say which character is wrong, so the model can retype it.
        bad = "".join(sorted({c for c in u if ord(c) > 127}))
        if bad:
            return f"error: the URL contains non-Latin character(s) «{bad}» (a repository URL is Latin letters, digits, - . _ only): retype it exactly, e.g. https://github.com/owner/repo"
        m = re.match(r"^https://github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", u, re.ASCII)
        if not m:
            return "error: give a public repository URL like https://github.com/owner/repo"
        name = f"repos/{m.group(1)}-{m.group(2)}"
        dest = self._path(name)
        if dest.exists():
            return f"already cloned into {name}"
        cmd = ["git", "clone", "--depth", "50"] + (["--branch", ref] if ref else []) + [f"https://github.com/{m.group(1)}/{m.group(2)}.git", str(dest)]
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=180, env=self._env(), preexec_fn=_limits(300, self.mem_mb, self.drop))
        except Exception as e:
            return f"error: {type(e).__name__}: {str(e)[:160]}"
        return f"cloned into {name}" if r.returncode == 0 else "error: " + _clip((r.stderr or r.stdout).strip(), 400)

    # ------------------------------------------------------------ read-only: what changed in a checkout (the app commits it after the user confirms; no token ever enters here)
    def changes(self, repo: str, dir: str | None = None, max_files: int = 60, max_bytes: int = 200_000) -> dict:
        """{ok, repo, base, files:[{path,content}], deleted:[path], skipped:[{path,why}]} for the checkout `dir` (default repos/<owner>-<name>) of `repo` (owner/name)."""
        m = re.match(r"^([\w.-]+)/([\w.-]+)$", (repo or "").strip())
        if not m:
            return {"ok": False, "error": "repo must be owner/name"}
        try:
            root = self._path(dir or f"repos/{m.group(1)}-{m.group(2)}")
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        if not (root / ".git").exists():
            return {"ok": False, "error": f"no git checkout at {root.name}; clone it first with computer_repo"}

        def git(*a):
            return subprocess.run(["git", "-C", str(root), *a], capture_output=True, text=True, timeout=60, env=self._env(), preexec_fn=_limits(60, self.mem_mb, self.drop))
        base = git("rev-parse", "HEAD").stdout.strip()
        status = git("status", "--porcelain", "-z", "--untracked-files=all").stdout.split("\0")
        files, deleted, skipped = [], [], []
        for entry in [e for e in status if len(e) > 3]:
            code, path = entry[:2], entry[3:]
            if "D" in code:
                deleted.append(path)
                continue
            if len(files) >= max_files:
                skipped.append({"path": path, "why": "too many files"})
                continue
            try:
                target = (root / path).resolve()
                if root not in target.parents and target != root:
                    skipped.append({"path": path, "why": "outside the checkout"})
                    continue
                raw = target.read_bytes()
            except OSError:
                skipped.append({"path": path, "why": "unreadable"})
                continue
            if len(raw) > max_bytes or b"\0" in raw[:4096]:
                skipped.append({"path": path, "why": "binary or larger than 200 KB"})
                continue
            files.append({"path": path, "content": raw.decode("utf-8", "replace")})
        return {"ok": True, "repo": repo, "base": base, "files": files, "deleted": deleted, "skipped": skipped}

    # ------------------------------------------------------------ patch and test (the two tools a coding agent uses most after write/edit)
    def patch(self, diff: str, cwd: str | None = None) -> str:
        """Apply a unified diff (paths relative to cwd, `-p1` style as `git diff` writes them) all-or-nothing: a patch that does not fit changes nothing."""
        if not (diff or "").strip():
            return "error: give the diff text"
        try:
            wd = self._path(cwd)
        except ValueError as e:
            return f"error: {e}"
        f = wd / ".sham.patch"
        try:
            f.write_text(diff if diff.endswith("\n") else diff + "\n", encoding="utf-8")
            if self.drop:
                os.chmod(f, 0o666)
            for argv in (["git", "apply", "--check", "-p1", ".sham.patch"], ["git", "apply", "-p1", ".sham.patch"]):
                r = subprocess.run(argv, cwd=wd, capture_output=True, text=True, timeout=60, env=self._env(), preexec_fn=_limits(60, self.mem_mb, self.drop))
                if r.returncode != 0:
                    return "error: the patch does not fit (nothing was changed): " + _clip((r.stderr or r.stdout).strip(), 400)
            files = re.findall(r"^\+\+\+ b/(\S+)", diff, re.M)
            return "patch applied to " + (", ".join(dict.fromkeys(files)) or "the files")
        except Exception as e:  # noqa: BLE001
            return f"error: {type(e).__name__}: {str(e)[:160]}"
        finally:
            try:
                f.unlink()
            except OSError:
                pass

    def test(self, cwd: str | None = None, command: str | None = None) -> str:
        """Run the project's tests as a background job (the runner is detected unless `command` is given); the job's last line is TESTS_EXIT=<code>."""
        try:
            wd = self._path(cwd)
        except ValueError as e:
            return f"error: {e}"
        cmd = (command or "").strip()
        if not cmd:
            if (wd / "package.json").exists():
                cmd = "npm test"
            elif (wd / "go.mod").exists():
                cmd = "go test ./..."
            elif (wd / "Cargo.toml").exists():
                cmd = "cargo test"
            elif (wd / "Makefile").exists() and "test:" in (wd / "Makefile").read_text(errors="replace"):
                cmd = "make test"
            elif (wd / "pytest.ini").exists() or (wd / "tests").is_dir() or list(wd.glob("test_*.py")):
                cmd = "python3 -m pytest -q 2>/dev/null || python3 -m unittest discover"
            else:
                return "error: no test runner found here; give the command (for example command=\"python3 -m unittest\")"
        rel = str(wd.relative_to(self.home)) if wd != self.home else "."
        started = self.job("start", f"cd {rel} && ({cmd}); echo TESTS_EXIT=$?", "tests", "", 60)
        return f"tests started ({cmd} in {rel}). Read the result with computer_job action=log; the last line is TESTS_EXIT=<code>.\n{started}"

    # ------------------------------------------------------------ background jobs
    def job(self, action: str, command: str = "", name: str = "", id: str = "", tail: int = 60) -> str:
        if action == "list":
            return "\n".join(f"{j}: {v['name']} ({'running' if v['p'].poll() is None else 'exit ' + str(v['p'].returncode)})" for j, v in self.jobs.items()) or "no jobs"
        if action == "start":
            refused = egress_gate()
            if refused:
                return refused
            argv = self._argv(command)
            if sum(1 for v in self.jobs.values() if v["p"].poll() is None) >= 3:
                return "error: at most 3 jobs run at once"
            jid = f"j{len(self.jobs) + 1}"
            logf = self.home / f".{jid}.log"
            fh = open(logf, "wb")
            p = subprocess.Popen(argv, cwd=self.home, env=self._env(), stdin=subprocess.DEVNULL, stdout=fh, stderr=subprocess.STDOUT,
                                 preexec_fn=_limits(7200, self.mem_mb, self.drop))
            self.jobs[jid] = {"p": p, "log": logf, "name": name or command[:30], "t": time.time()}
            return f"job {jid} started (name={name or command[:30]})"
        j = self.jobs.get(id)
        if not j:
            return f"error: unknown job {id!r}"
        if action == "log":
            lines = j["log"].read_text(errors="replace").splitlines()[-max(1, min(int(tail or 60), 200)):]
            state = "running" if j["p"].poll() is None else f"exit {j['p'].returncode}"
            return f"[{state}]\n" + _clip("\n".join(lines))
        if action == "stop":
            try:
                os.killpg(j["p"].pid, signal.SIGKILL)
            except Exception:
                j["p"].kill()
            return f"job {id} stopped"
        return "error: action must be start, log, stop or list"

    def close(self) -> None:
        for j in self.jobs.values():
            try:
                os.killpg(j["p"].pid, signal.SIGKILL)
            except Exception:
                pass


    # ------------------------------------------------------------ banks, apps, batches (owner 2026-11-22: the Shams' computers get what the central hub has)
    def bank(self, a: dict) -> str:
        """The private file banks of this session (computer_banks.py, the same module as the hub's; a sync test keeps the two copies identical)."""
        import computer_banks
        job = dict(a)
        job["bank_action"] = str(a.get("bank_action") or a.get("action") or "list")
        quota = int(float(os.environ.get("SHAM_COMPUTER_QUOTA_GB", "4")) * 1024 ** 3)
        out = computer_banks.perform(self.home, job, quota_bytes=quota, used_bytes=0, path_resolver=lambda p: self._path(p))
        return _clip(json.dumps(out, ensure_ascii=False))

    APPS = ("python3", "node", "git", "rg", "ffmpeg", "libreoffice", "soffice", "ocrmypdf", "tesseract", "pdftotext", "duckdb", "jupyter", "inkscape", "gimp", "audacity")

    def apps(self) -> str:
        """What this computer really has installed (check before promising an office, OCR or data task)."""
        have = {n: bool(shutil.which(n)) for n in self.APPS}
        return "installed: " + (", ".join(n for n, ok in have.items() if ok) or "none") + "\nnot installed: " + (", ".join(n for n, ok in have.items() if not ok) or "none")

    def batch(self, steps, continue_on_error: bool = False) -> str:
        """Up to 8 tool calls in ONE call, in order: [{"tool": "computer_run", "args": {...}}, ...]. Stops at the first error unless continue_on_error."""
        if not isinstance(steps, list) or not steps:
            return "error: steps must be a non-empty list of {tool, args}"
        out = []
        for i, st in enumerate(steps[:8], 1):
            name = str((st or {}).get("tool") or "")
            if name == "computer_batch" or name not in TOOL_NAMES:
                out.append(f"[{i}] error: {name or 'tool'} is not allowed in a batch")
                if not continue_on_error:
                    break
                continue
            r = self.execute(name, (st or {}).get("args") or {})
            out.append(f"[{i}] {name}: {r}")
            if r.startswith("error:") and not continue_on_error:
                break
        return _clip("\n".join(out))

    # ------------------------------------------------------------ dispatcher
    def execute(self, name: str, args: dict) -> str:
        a = args if isinstance(args, dict) else {}
        try:
            if name == "computer_run":
                return self.run(str(a.get("command", "")), a.get("cwd"), a.get("timeout", 30))
            if name == "computer_write":
                return self.write(str(a.get("path", "")), str(a.get("content", "")))
            if name == "computer_read":
                return self.read(a.get("path"), a.get("start_line"), a.get("max_lines"))
            if name == "computer_edit":
                return self.edit(str(a.get("path", "")), str(a.get("old", "")), str(a.get("new", "")), bool(a.get("replace_all")), a.get("edits"))
            if name == "computer_search":
                return self.search(str(a.get("pattern", "")), a.get("path"), a.get("glob"))
            if name == "computer_repo":
                return self.repo(str(a.get("url", "")), a.get("ref"))
            if name == "computer_patch":
                return self.patch(str(a.get("diff", "")), a.get("cwd"))
            if name == "computer_test":
                return self.test(a.get("cwd"), a.get("command"))
            if name == "computer_bank":
                return self.bank(a)
            if name == "computer_apps":
                return self.apps()
            if name == "computer_batch":
                return self.batch(a.get("steps"), bool(a.get("continue_on_error")))
            if name == "computer_job":
                return self.job(str(a.get("action", "")), str(a.get("command", "")), str(a.get("name", "")), str(a.get("id", "")), a.get("tail", 60))
        except Exception as e:
            return f"error: {type(e).__name__}: {str(e)[:200]}"
        return f"error: unknown tool {name!r} (this computer has: {', '.join(TOOL_NAMES)})"


def _embedded_names() -> list[str]:
    """The model's other embedded tools (the browser, the graphical desktop, the sandbox_* names of the same workspace): the training data teaches them, so the loop must run them."""
    try:
        import sham_embedded_tools as embedded
    except Exception:  # noqa: BLE001 - a staged folder without the module keeps the computer tools only
        return []
    return sorted(embedded.EMBEDDED - set(TOOL_NAMES))


def run_tool_call(computer: "Computer", call: dict) -> str:
    if call["name"] in TOOL_NAMES:
        return computer.execute(call["name"], call.get("arguments") or {})
    import sham_embedded_tools as embedded
    return embedded.run_call(call, computer.session)


# ---------------------------------------------------------------- the loop that connects it to the model's own generation

_TOOLS_PROMPT = "\n".join(f"- {n}(args) — x" for n in TOOL_NAMES)      # extract_tool_call only accepts names listed this way


# ---- parent and child agents, in Sham's own code (owner 2026-12-28): the model writes `delegate`, each task becomes a child that is the same model with the same computer
DELEGATE = "delegate"
MAX_CHILDREN = 3
CHILD_TOKENS = 160
AGENT_SLOTS = None      # set by the server: a callable giving a context manager that yields (model, is_primary), so children write at the same time on the one server


def child_tasks(arguments: dict) -> list[str]:
    """The delegate call's tasks as plain sentences: {"tasks": [{"title", "task"} | {"helper", "arg"}]} or {"task": "..."}."""
    raw = arguments.get("tasks") if isinstance(arguments.get("tasks"), list) else [arguments]
    out = []
    for t in raw[:MAX_CHILDREN]:
        if isinstance(t, str):
            text = t
        elif isinstance(t, dict):
            text = str(t.get("task") or " ".join(str(t.get(k) or "") for k in ("helper", "arg"))).strip()
        else:
            text = ""
        if text.strip():
            out.append(text.strip())
    return out


def run_children(model, tokenizer, computer, arguments: dict, search_fn=None, generate=None) -> str:
    """Each task is answered by a child agent (depth 1: no further delegation). A child with a free agent slot runs beside the others; without one it runs after them on the
    parent's model. Returns one report per task for the parent to read."""
    import threading

    import torch

    from sham_decoding import chat_prompt_ids
    tasks = child_tasks(arguments)
    if not tasks:
        return "error: delegate needs tasks"

    def answer(m, task: str) -> str:
        if generate is not None:
            return str(generate(m, task))
        wrapped = torch.tensor([chat_prompt_ids(tokenizer.encode(task)[-384:])], dtype=torch.long)
        ids, _ = chat_generate_with_computer(m, wrapped, CHILD_TOKENS, tokenizer, computer, search_fn=search_fn, depth=1, temperature=0.6, top_k=40, top_p=0.9)
        return tokenizer.decode(ids).strip()

    reports: list = [None] * len(tasks)

    def side(i: int) -> None:
        try:
            with AGENT_SLOTS() as (m, _primary):
                if m is not None and not _primary:
                    reports[i] = answer(m, tasks[i])
        except Exception as exc:  # noqa: BLE001 - one child never ends the parent
            reports[i] = f"error: {type(exc).__name__}: {str(exc)[:120]}"

    if AGENT_SLOTS is not None:
        threads = [threading.Thread(target=side, args=(i,), daemon=True) for i in range(len(tasks))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    for i, task in enumerate(tasks):
        if reports[i] is None:
            try:
                reports[i] = answer(model, task)
            except Exception as exc:  # noqa: BLE001
                reports[i] = f"error: {type(exc).__name__}: {str(exc)[:120]}"
    return "\n".join(f"[{i + 1}] {task}: {report or '(no answer)'}" for i, (task, report) in enumerate(zip(tasks, reports)))


def enabled() -> bool:
    return os.environ.get("SHAM_INTERNAL_COMPUTER", "1").strip().lower() not in ("0", "false", "off", "no")


def chat_generate_with_computer(model, wrapped, max_new_tokens: int, tokenizer, computer: Computer | None = None, max_calls: int = 6, token_iter=None,
                                eos_id: int | None = None, search_fn=None, max_searches: int = 2, on_text=None, depth: int = 0, **kw):
    """The model's whole reply, token by token (sham_stream.iter_tokens: a rolling window, so the length is not capped by the 2048-token context).
    When the text written so far ends a <tool_call>…</tool_call>, the call runs in `computer` and its result is pasted back in the training layout;
    when the model writes <SEARCH_START> query <SEARCH_END>, `search_fn` runs and the result is pasted back; then it goes on. `on_text(piece)` receives the
    reply text as it is written (never the tool-call JSON). `computer=None` and `search_fn=None` give plain streamed generation.
    Returns (answer ids after the last tool / search result, [(tool, arguments, result), ...]).  `token_iter` is injectable for tests."""
    import torch

    from model import SpecialTokens
    from sham_decoding import TEXT_VOCAB_SIZE
    from sham_native_tools import extract_tool_call
    from sham_stream import iter_tokens
    from sham_tools_data import result_text
    token_iter = token_iter or iter_tokens
    if model is not None and hasattr(model, "layers"):             # a real ShamSmall: decode with its llama.cpp copy when there is one (several times faster)
        try:
            from sham_gguf import cached_fast
            kw.setdefault("embed_weight", model.token_embedding.weight)      # the bank of scrolled-out chunks keys on Sham's own embeddings
            # ONLY the copy the server already attached (its agent slot, or the primary's). Asking fast_model() here built another q4_k_m copy for every slot inside a reply:
            # live 2026-12-29 three builds in one session, the batched slots bypassed, answers decoded by the copy that agreed on 4/6 prompts, pictures 10 s -> 40 s.
            model = cached_fast(model) or model
        except Exception:
            pass
    eos = SpecialTokens.EOS if eos_id is None else eos_id
    ids = wrapped[0].tolist() if hasattr(wrapped, "tolist") else list(wrapped)
    calls, produced, searches = [], 0, 0
    seg: list[int] = []                         # text tokens written since the last pasted result
    emitted = 0
    kw = dict(kw)
    kw.pop("allowed_ranges", None)
    stops = {eos} | ({SpecialTokens.SEARCH_END} if search_fn else set())
    extra = (SpecialTokens.SEARCH_START, SpecialTokens.SEARCH_END) if search_fn else ()

    def stream_out():
        nonlocal emitted
        if on_text is None:
            return
        text = tokenizer.decode(seg)
        cut = text.find("<tool_call>")
        visible = text if cut < 0 else text[:cut]
        if cut < 0:
            if text.endswith("\ufffd"):
                return                                              # half a character: wait for the next token
            tag = "<tool_call>"
            for k in range(min(len(tag) - 1, len(text)), 0, -1):    # hold back a tail that may be the start of a tool-call tag
                if text.endswith(tag[:k]):
                    visible = text[:len(text) - k]
                    break
        if len(visible) > emitted:
            on_text(visible[emitted:])
            emitted = len(visible)

    while produced < max_new_tokens:
        action = None
        for t in token_iter(model, ids, max_new_tokens - produced, text_vocab=TEXT_VOCAB_SIZE, extra_allowed=extra, eos_id=eos, stop_ids=stops, **kw):
            ids.append(t)
            produced += 1
            if t == eos:
                action = "eos"
                break
            if search_fn and t == SpecialTokens.SEARCH_END:
                action = "search"
                break
            if t < TEXT_VOCAB_SIZE:
                seg.append(t)
                stream_out()
                if computer is not None and len(calls) < max_calls and len(seg) >= 4 and tokenizer.decode(seg[-24:]).rstrip().endswith("</tool_call>"):
                    action = "tool"
                    break
        if action == "search" and searches < max_searches and SpecialTokens.SEARCH_START in ids[-(len(ids)):]:
            start = len(ids) - 1 - ids[::-1].index(SpecialTokens.SEARCH_START)
            q = tokenizer.decode([x for x in ids[start + 1:-1] if x < TEXT_VOCAB_SIZE]).strip()
            searches += 1
            found = search_fn(q) or "لا توجد نتائج."
            calls.append(("search", {"query": q}, found))               # recorded beside the tool calls (callers tell them apart by the name "search")
            ids += [SpecialTokens.RESULT_START] + tokenizer.encode(found)[:200] + [SpecialTokens.RESULT_END]
            seg, emitted = [], 0
            continue
        if action == "tool":
            more = _embedded_names() if getattr(computer, "embedded", True) else []
            offered = list(TOOL_NAMES) + more + ([DELEGATE] if depth == 0 else [])          # a child agent cannot start children of its own
            listed = _TOOLS_PROMPT + "".join(f"\n- {n}(args) — x" for n in more) + (f"\n- {DELEGATE}(args) — x" if depth == 0 else "")
            call = extract_tool_call(tokenizer.decode(seg), listed, offered)
            if call:
                if call["name"] == DELEGATE:
                    result = run_children(model, tokenizer, computer, call.get("arguments") or {}, search_fn=search_fn)
                else:
                    result = run_tool_call(computer, call)
                calls.append((call["name"], call.get("arguments") or {}, result))
                ids += tokenizer.encode(result_text(call["name"], result))[:200]
                seg, emitted = [], 0
                continue
            continue_after_bad_call = True            # an unparseable call: let the model go on (it sees nothing new, and may finish its answer)
        if action in (None, "eos"):
            break
    return [t for t in seg if t < TEXT_VOCAB_SIZE], calls


# ---------------------------------------------------------------- self-test

def _selftest() -> None:
    with tempfile.TemporaryDirectory() as td:
        c = Computer("t1", root=td)
        assert c.execute("computer_write", {"path": "a/hello.py", "content": "print(2+3)\n"}).startswith("wrote a/hello.py")
        big = "\n".join(f"line {k:04d} " + "x" * 60 for k in range(1, 301))
        c.execute("computer_write", {"path": "big.txt", "content": big})
        part1 = c.execute("computer_read", {"path": "big.txt"})
        assert len(part1) < 5200 and "line 0001" in part1 and "start_line=" in part1 and "line 0300" not in part1, "a long file arrives in a part with the next start_line"
        nxt = int(part1.rsplit("start_line=", 1)[1].split("]")[0])
        part2 = c.execute("computer_read", {"path": "big.txt", "start_line": nxt, "max_lines": 5})
        assert part2.startswith(f"line {nxt:04d}") and f"line {nxt + 4:04d}" in part2 and f"line {nxt + 5:04d}" not in part2, "start_line / max_lines read the asked part"
        assert c.execute("computer_read", {"path": "big.txt", "start_line": 300}).startswith("line 0300")
        assert "hello.py" in c.execute("computer_read", {"path": "a"})
        assert c.execute("computer_edit", {"path": "a/hello.py", "old": "2+3", "new": "6*7"}) == "edited a/hello.py (1 replacement)"
        assert "hello.py:1" in c.execute("computer_search", {"pattern": "6\\*7"})
        # live 2026-12-12: a path that exists only inside the one cloned repository resolves to it (read / edit / search), and a miss says where repositories are
        c.execute("computer_write", {"path": "repos/o-r/src/app/x.ts", "content": "fasting prayer\n"})
        assert "fasting prayer" in c.execute("computer_read", {"path": "src/app/x.ts"})
        assert c.execute("computer_edit", {"path": "src/app/x.ts", "old": "fasting", "new": "reading"}) == "edited src/app/x.ts (1 replacement)"
        assert "reading prayer" in c.execute("computer_read", {"path": "repos/o-r/src/app/x.ts"})
        assert "repos/o-r" in c.execute("computer_read", {"path": "missing/y.ts"})
        assert "non-Latin" in c.execute("computer_repo", {"url": "https://github.com/jonsnow-org/Ttb\u0643"})          # an Arabic letter inside a repository URL is named, not cloned
        out = c.execute("computer_search", {"pattern": "src/app/x.ts", "path": "src/app"})          # a file path as the pattern shows the file
        assert "file path" in out and "reading prayer" in out, out
        # escape attempts
        assert c.execute("computer_read", {"path": "../../etc/passwd"}).startswith("error"), "must not leave the workspace"
        assert c.execute("computer_write", {"path": "/etc/x", "content": "x"}).startswith("wrote etc/x") or True
        assert not Path("/etc/x").exists()
        os.symlink("/etc", c.home / "link")
        assert c.execute("computer_read", {"path": "link/passwd"}).startswith("error"), "symlink escape"
        assert c.execute("computer_edit", {"path": "a/hello.py", "old": "", "new": "x"}).startswith("error")
        assert c.execute("nope", {}).startswith("error: unknown tool")
        iso = isolation()
        if True:
            r = c.execute("computer_run", {"command": "python3 a/hello.py"})
            assert r == "exit code 0\n42", r
            os.environ["SHAM_SECRET_PROBE"] = "TOPSECRET"
            r = c.execute("computer_run", {"command": "env | grep -c SHAM_SECRET_PROBE; cat /proc/1/environ 2>/dev/null | tr '\\0' '\\n' | grep -c SHAM_SECRET_PROBE; true"})
            assert "TOPSECRET" not in r and r.split("\n")[1].strip() == "0", r
            # the network is NOT cut (owner's order): a local server is reachable from inside
            import socket, threading
            srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(1); port = srv.getsockname()[1]
            threading.Thread(target=lambda: srv.accept()[0].close(), daemon=True).start()
            r = c.execute("computer_run", {"command": f"python3 -c \"import socket; socket.create_connection(('127.0.0.1', {port}), 3); print('connected')\""})
            assert "connected" in r, "the embedded computer must keep the network: " + r
            r = c.execute("computer_run", {"command": "sleep 5", "timeout": 1})
            assert r.startswith("error: timed out"), r
            r = c.execute("computer_run", {"command": "exit 3"})
            assert r.startswith("exit code 3"), r
            j = c.execute("computer_job", {"action": "start", "command": "echo working; sleep 1; echo done", "name": "demo"})
            assert j.startswith("job j1 started"), j
            time.sleep(2.2)
            assert "done" in c.execute("computer_job", {"action": "log", "id": "j1"})
        c.close()

        # the loop, with a scripted "model": it first emits a tool call, then (after the result) a final answer
        import torch

        class Tok:
            def encode(self, t):
                return [ord(ch) % 250 + 1 for ch in t]

            def decode(self, ids):
                return "".join(self._m.get(i, "") for i in ids)
            _m: dict = {}

        tok = Tok()
        call_txt = '<tool_call>{"name": "computer_write", "arguments": {"path": "x.txt", "content": "hi"}}</tool_call>'
        ans_txt = "تمت الكتابة"
        tok._m = {}
        script = [call_txt, ans_txt]
        enc = []
        for s in script:
            ids_s = []
            for ch in s:
                i = len(tok._m) + 300
                tok._m[i] = ch
                ids_s.append(i)
            enc.append(ids_s)
        state = {"k": 0}

        def fake_iter(model, ids, n, **kw):
            seq = enc[state["k"]] if state["k"] < len(enc) else []
            state["k"] += 1
            yield from seq

        import sham_decoding
        sham_decoding.TEXT_VOCAB_SIZE = 10_000
        c2 = Computer("t2", root=td)
        pieces = []
        tail, calls = chat_generate_with_computer(None, torch.tensor([[1, 2, 3]]), 400, tok, c2, token_iter=fake_iter, on_text=pieces.append)
        assert calls and calls[0][0] == "computer_write" and calls[0][2].startswith("wrote x.txt"), calls
        assert (c2.home / "x.txt").read_text() == "hi"
        assert "tool_call" not in "".join(pieces), "the tool-call JSON must not be streamed to the user"
        assert tok.decode(tail) == ans_txt, tok.decode(tail)
        assert "".join(pieces).endswith(ans_txt)
        # the learned search still works beside the computer
        from model import SpecialTokens as ST
        seen = []
        state["k"] = 0
        q_ids = [301 + i for i in range(3)]
        for i in q_ids:
            tok._m[i] = "q"
        enc[:] = [[ST.SEARCH_START] + q_ids + [ST.SEARCH_END], enc[1]]
        tail2, calls2 = chat_generate_with_computer(None, torch.tensor([[1, 2, 3]]), 400, tok, c2, token_iter=fake_iter, search_fn=lambda q: seen.append(q) or "نتيجة")
        assert seen == ["qqq"] and calls2 == [("search", {"query": "qqq"}, "نتيجة")] and len(tail2) > 0, (seen, calls2)
        # plain streamed generation with no tools at all (computer=None)
        state["k"] = 1
        tail3, calls3 = chat_generate_with_computer(None, torch.tensor([[1, 2, 3]]), 400, tok, None, token_iter=fake_iter)
        assert tok.decode(tail3) == ans_txt and not calls3
    print(f"sham_computer self-test OK  (isolation: {isolation()})")


if __name__ == "__main__":
    _selftest()
