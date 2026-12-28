"""Sham's computer and browser as PART OF THE MODEL'S OWN GENERATION LOOP (owner's order 2026-11-08: they live in the model's code, not on a Studio and not behind an API).

Sham v1 already works this way (sham_computer.chat_generate_with_computer): the model writes a call, the loop stops at its closing tag, runs it HERE, pastes the result back in the
layout it was trained on and the model goes on. This module gives Sham v2 the same loop in its own (Qwen3) layout, whose single user turn holds the tool block, the conversation so
far and ends with «شام:» (sham_tools_data.qwen3_tool_examples): after an embedded call the lines `شام: <call>` and `نتيجة الأداة <name>:` are appended and the model is asked again.

Embedded tools: the seven computer tools (sham_computer.Computer: shell, files, edit, search, background jobs, git clone) and `browser` (browser_computer: headless Chromium, started on
first use). Each session (the user + the model) has its own workspace folder. Every other tool (GitHub, connectors, memory ...) is still the web app's and is returned to it untouched.
Switch: SHAM_INTERNAL_COMPUTER=0 turns the embedded tools off (default on).
"""
from __future__ import annotations

import json
import os
import sys
import time
import threading
from pathlib import Path

import sham_computer

BROWSER = "browser"
DESKTOP = "desktop"          # the graphical desktop (sham_desktop.py), part of the model's own code like the browser
HANDOFF = "computer_handoff"  # open a page on the visible desktop (optional url) and hand the screen to the user
def _p(a: dict) -> str:
    return f"{str(a['cwd']).rstrip('/')}/{a.get('path', '')}" if a.get("cwd") else a.get("path", "")


# The sandbox_* names the model learned (a "separate temporary workspace") are the SAME embedded computer for Sham: one environment, no second one anywhere.
# sandbox_push stays the app's (it needs the user's confirmation and the GitHub token, which never come here).
SANDBOX_ALIAS = {
    "sandbox_clone": lambda a: ("computer_repo", {"url": f"https://github.com/{a.get('repo', '')}", "ref": a.get("branch") or None}),
    "sandbox_exec": lambda a: ("computer_run", {"command": a.get("command", ""), "cwd": a.get("cwd")}),
    "sandbox_wait": lambda a: ("computer_job", {"action": "log", "id": a.get("id", "")}),
    "sandbox_write_file": lambda a: ("computer_write", {"path": _p(a), "content": a.get("content", "")}),
    "sandbox_edit_file": lambda a: ("computer_edit", {"path": _p(a), "old": a.get("old", ""), "new": a.get("new", ""), "replace_all": a.get("replace_all")}),
    "sandbox_search": lambda a: ("computer_search", {"pattern": a.get("pattern", ""), "path": a.get("path") or a.get("cwd"), "glob": a.get("glob")}),
    "sandbox_read_file": lambda a: ("computer_read", {"path": _p(a)}),
}
EMBEDDED = frozenset(sham_computer.TOOL_NAMES) | {BROWSER, DESKTOP} | frozenset(SANDBOX_ALIAS)
MAX_CALLS = 6
RESULT_CHARS = 1800
_COMPUTERS: dict[str, "sham_computer.Computer"] = {}
_ACTIVITY: dict[str, list] = {}                              # per session: the last embedded calls (for the owner's READ-ONLY screen in the Mini App)
_LOCK = threading.Lock()


def enabled() -> bool:
    return sham_computer.enabled()


def computer_for(session: str) -> "sham_computer.Computer":
    key = (session or "default").strip() or "default"
    with _LOCK:
        if key not in _COMPUTERS:
            if len(_COMPUTERS) >= 32:                       # bounded: the oldest workspace handle is dropped (its files stay on disk)
                _COMPUTERS.pop(next(iter(_COMPUTERS)))
            _COMPUTERS[key] = sham_computer.Computer(key)
        return _COMPUTERS[key]



def safe_page_url(raw) -> str | None:
    """A plain https page the user can sign in on (same rules as computerHandoff.safeHandoffUrl)."""
    import re
    from urllib.parse import urlparse
    text = str(raw or "").strip()
    if not text or len(text) > 500:
        return None
    try:
        parsed = urlparse(text)
    except ValueError:
        return None
    host = parsed.hostname or ""
    private = (
        host in ("localhost", "0.0.0.0")
        or host.startswith(("127.", "10.", "192.168.", "169.254."))
        or host.startswith("[")
        or bool(re.match(r"172\.(1[6-9]|2\d|3[01])\.", host))
    )
    if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password or private:
        return None
    return text


def open_user_page(session: str, url: str, desktop_mod=None) -> dict:
    """Open `url` on this session's visible desktop so the user can log in themselves.

    Starts the desktop if it is not running, launches the graphical browser at the page,
    and offers the screen (desktop action=show). The Mini App only displays it.
    """
    try:
        import sham_desktop as desktop
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}", "url": url}
    desktop = desktop_mod or desktop
    sid = (session or "default").strip() or "default"
    status = str(desktop.run_tool({"action": "status"}, sid) or "")
    if "not running" in status.lower() or status.lower().startswith("error"):
        started = str(desktop.run_tool({"action": "start"}, sid) or "")
        if started.lower().startswith("error"):
            return {"ok": False, "error": started, "url": url}
    launched = str(desktop.run_tool({"action": "launch", "app": "browser", "url": url}, sid) or "")
    if launched.lower().startswith("error"):
        return {"ok": False, "error": launched, "url": url}
    desktop.run_tool({"action": "show"}, sid)
    return {"ok": True, "opened": url, "desktop": launched}


def run_handoff(args: dict, session: str, desktop_mod=None) -> dict:
    """One tool the model writes: optional url is opened here, then the app pauses for the user."""
    reason = " ".join(str((args or {}).get("reason") or "").split()).strip()[:240]
    kind = str((args or {}).get("kind") or "other").strip() or "other"
    if kind not in ("signin", "code", "captcha", "payment", "confirm", "other"):
        kind = "other"
    out: dict = {"kind": kind, "reason": reason, "ok": True}
    if not reason:
        return {"ok": False, "error": "give kind and a short reason (what the user should do on the screen)"}
    url = safe_page_url((args or {}).get("url"))
    if url:
        page = open_user_page(session, url, desktop_mod=desktop_mod)
        out["url"] = url
        out["opened"] = bool(page.get("ok"))
        if not page.get("ok"):
            out["ok"] = False
            out["error"] = page.get("error") or "the page could not be opened"
            return out
        return out
    # no url: still offer the current screen if a desktop is already running
    try:
        import sham_desktop as desktop
        (desktop_mod or desktop).run_tool({"action": "show"}, session or "default")
    except Exception:
        pass
    return out


def load_browser():
    """browser_computer, wherever this app runs from. A staged Studio has it beside this file; a host running from the repository has it in modelscope-media
    (live 2026-12-27 on the Lightning host: «ModuleNotFoundError: No module named 'browser_computer'»). Its default store (/mnt/workspace) exists only on ModelScope."""
    if not Path("/mnt/workspace").is_dir():
        os.environ.setdefault("BROWSER_STORE", str(Path.home() / "models" / "browser"))
    media = Path(__file__).resolve().parents[2] / "modelscope-media"
    if media.is_dir() and str(media) not in sys.path:
        sys.path.append(str(media))
    import browser_computer
    return browser_computer


BROWSER_WAIT_S = 90          # under the caller's 225-second step limit


def run_embedded(name: str, args: dict, session: str) -> str:
    """Run one embedded tool and return its result text (never raises)."""
    try:
        if name == BROWSER:
            browser_computer = load_browser()
            call = json.dumps({**(args or {}), "session": session or "default"}, ensure_ascii=False)
            reply = json.loads(browser_computer.api_browser_do(call))
            # The first call after a host start begins the preparation and answers «installing» at once; the body gave up on that (live 2026-12-27). Wait for it here.
            for _ in range(BROWSER_WAIT_S // 5):
                if reply.get("ok") is not False or "installing" not in str(reply.get("error") or ""):
                    break
                time.sleep(5)
                reply = json.loads(browser_computer.api_browser_do(call))
            if reply.get("ok") is False:
                return "error: " + str(reply.get("error") or "the browser failed")[:300]
            parts = [f"{k}: {reply[k]}" for k in ("url", "title") if reply.get(k)]
            for k in ("text", "elements", "outline"):
                if reply.get(k):
                    parts.append(str(reply[k]))
            return "\n".join(parts)[:4000] or "ok"
        if name == DESKTOP:
            import sham_desktop
            return sham_desktop.run_tool(args or {}, session or "default")
        return computer_for(session).execute(name, args or {})
    except Exception as exc:  # noqa: BLE001 - a tool failure is a result the model can read, not a crash of the loop
        return f"error: {type(exc).__name__}: {str(exc)[:200]}"


def extend_prompt(prompt: str, call_text: str, name: str, result: str) -> str:
    """The same lines qwen3_tool_examples trains on: the call the model wrote, the tool's result, then the next «شام:»."""
    body = prompt.rstrip()
    if body.endswith("شام:"):
        body = body[: -len("شام:")].rstrip()
    return f"{body}\nشام: {call_text}\nنتيجة الأداة {name}:\n{str(result)[:RESULT_CHARS]}\nشام:"


def run_call(call: dict, session: str) -> str:
    """Run ONE embedded call the model wrote ({"name","arguments"}): the sandbox_* names run as the matching computer tool. Returns the result text."""
    args = call.get("arguments") or {}
    run_name, run_args = SANDBOX_ALIAS[call["name"]](args) if call["name"] in SANDBOX_ALIAS else (call["name"], args)
    result = run_embedded(run_name, {k: v for k, v in run_args.items() if v is not None}, session)
    import time
    log = _ACTIVITY.setdefault((session or "default").strip() or "default", [])
    log.append({"t": int(time.time()), "tool": call["name"], "arguments": json.dumps(args, ensure_ascii=False)[:400], "result": str(result)[:600]})
    del log[:-30]
    return result


def environment_report() -> dict:
    """What this Studio container can do for an embedded graphical desktop: the user it runs as, package tools, free memory, cores. Read-only; runs nothing but `which`."""
    import os
    import shutil
    mem = None
    try:
        for line in open("/proc/meminfo", encoding="utf-8"):
            if line.startswith("MemAvailable:"):
                mem = int(line.split()[1]) // 1024
                break
    except OSError:
        pass
    tools = ("Xvfb", "Xvnc", "xdotool", "openbox", "tint2", "xterm", "pcmanfm", "xclip", "scrot", "import", "chromium", "chrome", "apt-get", "pip", "node", "git", "ffmpeg")
    return {
        "uid": os.getuid() if hasattr(os, "getuid") else None,
        "root": bool(hasattr(os, "geteuid") and os.geteuid() == 0),
        "cpus": os.cpu_count(),
        "mem_available_mb": mem,
        "tools": {t: bool(shutil.which(t)) for t in tools},
        "home_writable": os.access(os.path.expanduser("~"), os.W_OK),
    }


def view(session: str, action: str, path: str = "", id: str = "") -> dict:
    """READ-ONLY look at a session's workspace for the owner's Mini App screen (files, a file, jobs, a job log, what the model just did). It runs nothing and writes nothing."""
    key = (session or "default").strip() or "default"
    try:
        c = computer_for(key)
        if action == "activity":
            return {"ok": True, "activity": list(_ACTIVITY.get(key, []))}
        if action == "env":
            return {"ok": True, "env": environment_report()}
        if action == "list":
            return {"ok": True, "output": c.read(path or ".")}
        if action == "read":
            return {"ok": True, "output": c.read(path)}
        if action == "job_list":
            return {"ok": True, "output": c.job("list")}
        if action == "job_log":
            return {"ok": True, "output": c.job("log", id=id)}
        return {"ok": False, "error": "the Shams' computer screen is read-only here: list, read, job_list, job_log, activity, env"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}"}


def step(generate, extract, prompt: str, tool_names: list[str], session: str):
    """ONE model turn, so every Studio call stays short (the app's loop streams progress between steps and carries the task across its background legs):
    returns ("embedded", call, result) when the model wrote a call to an embedded tool and it ran here, else ("raw", raw_text, None)."""
    raw = generate(prompt)
    call = extract(raw, prompt, tool_names) if enabled() else None
    if call and call["name"] == HANDOFF:
        return "handoff", call, run_handoff(call.get("arguments") or {}, session)
    if call and call["name"] in EMBEDDED:
        return "embedded", call, run_call(call, session)
    return "raw", raw, None


def loop(generate, extract, prompt: str, tool_names: list[str], session: str, max_calls: int = MAX_CALLS):
    """generate(prompt) -> the model's raw reply; extract(raw, prompt, names) -> {"name","arguments","text"} | None.
    Returns (raw, trace, prompt): `raw` is the first reply that is NOT an embedded call (a final answer, or a call to a tool that belongs to the web app); `trace` lists the
    embedded calls that ran [{name, arguments, result}]."""
    from sham_tools_data import tool_call_text
    trace: list[dict] = []
    raw = generate(prompt)
    while enabled() and len(trace) < max_calls:
        call = extract(raw, prompt, tool_names)
        if not call or (call["name"] not in EMBEDDED and call["name"] != HANDOFF):
            break
        if call["name"] == HANDOFF:
            result = run_handoff(call.get("arguments") or {}, session)
            trace.append({"name": call["name"], "arguments": call.get("arguments") or {}, "result": result, "handoff": True})
            return raw, trace, prompt
        args = call.get("arguments") or {}
        result = run_call(call, session)
        trace.append({"name": call["name"], "arguments": args, "result": str(result)[:RESULT_CHARS]})
        prompt = extend_prompt(prompt, tool_call_text(call["name"], args), call["name"], result)
        raw = generate(prompt)
    return raw, trace, prompt


def has_embedded_tools(prompt: str) -> bool:
    return any(f"- {n}(" in prompt for n in EMBEDDED)


def _selftest() -> None:
    import tempfile
    import os
    os.environ["SHAM_COMPUTER_HOME"] = tempfile.mkdtemp()
    sham_computer._ISOLATION = "none"
    from sham_native_tools import extract_tool_call
    names = ["computer_run", "computer_write", "web_search"]
    prompt = "- computer_run(command) — x\n- computer_write(path, content) — x\n- web_search(query) — x\n\nالمستخدم: اكتب ملفاً ثم اقرأه\nشام:"
    script = iter([
        '<tool_call>{"name": "computer_write", "arguments": {"path": "a.txt", "content": "hello"}}</tool_call>',
        '<tool_call>{"name": "computer_run", "arguments": {"command": "cat a.txt"}}</tool_call>',
        'تم: الملف يحتوي hello',
    ])
    seen = []

    def gen(p):
        seen.append(p)
        return next(script)
    raw, trace, final_prompt = loop(gen, extract_tool_call, prompt, names, "s1")
    assert raw.startswith("تم") and [t["name"] for t in trace] == ["computer_write", "computer_run"], (raw, trace)
    assert "hello" in trace[1]["result"], trace
    assert "نتيجة الأداة computer_write:" in seen[1] and seen[1].rstrip().endswith("شام:") and seen[2].count("نتيجة الأداة") == 2
    # a tool that belongs to the web app is returned to it, not run here
    raw2, trace2, _ = loop(lambda p: '<tool_call>{"name": "web_search", "arguments": {"query": "x"}}</tool_call>', extract_tool_call, prompt, names, "s1")
    assert not trace2 and "web_search" in raw2
    # sessions do not share a workspace
    assert "a.txt" not in run_embedded("computer_run", {"command": "ls"}, "other")
    # the loop is bounded
    endless = lambda p: '<tool_call>{"name": "computer_run", "arguments": {"command": "echo hi"}}</tool_call>'
    _, tr3, _ = loop(endless, extract_tool_call, prompt, names, "s2", max_calls=3)
    assert len(tr3) == 3
    os.environ["SHAM_INTERNAL_COMPUTER"] = "0"
    _, tr4, _ = loop(endless, extract_tool_call, prompt, names, "s2")
    assert tr4 == []
    os.environ["SHAM_INTERNAL_COMPUTER"] = "1"
    kind, c1, r1 = step(lambda p: '<tool_call>{"name": "computer_run", "arguments": {"command": "echo onestep"}}</tool_call>', extract_tool_call, prompt, names, "s6")
    assert kind == "embedded" and c1["name"] == "computer_run" and "onestep" in r1
    kind2, raw2b, _ = step(lambda p: "جواب نهائي", extract_tool_call, prompt, names, "s6")
    assert kind2 == "raw" and raw2b == "جواب نهائي"
    sprompt = prompt + "\n- sandbox_exec(command) — x"
    _it = iter(['<tool_call>{"name": "sandbox_exec", "arguments": {"command": "echo viaalias"}}</tool_call>', "تم"])
    sraw, strace, _ = loop(lambda p: next(_it), extract_tool_call, sprompt, names + ["sandbox_exec"], "s5")
    assert strace and "viaalias" in strace[0]["result"] and strace[0]["name"] == "sandbox_exec", strace
    assert has_embedded_tools(prompt) and not has_embedded_tools("hello")
    print("sham_embedded_tools self-test OK: the model's own loop runs the computer, returns other tools to the app, is bounded and per-session")


if __name__ == "__main__":
    _selftest()
