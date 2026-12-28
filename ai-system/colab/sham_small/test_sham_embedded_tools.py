import os
import subprocess
import tempfile
import unittest

import sham_computer
import sham_embedded_tools as E


class EmbeddedTools(unittest.TestCase):
    def test_selftest(self):
        E._selftest()

    def test_changes_reports_edits_new_files_and_deletions(self):
        base = tempfile.mkdtemp()
        os.chmod(base, 0o755)
        os.environ["SHAM_COMPUTER_HOME"] = base
        os.environ.pop("SHAM_INTERNAL_COMPUTER", None)
        sham_computer._ISOLATION = "none"
        c = sham_computer.Computer("changes")
        c.run("mkdir -p repos/o-r && cd repos/o-r && git init -q && git config user.email a@b && git config user.name n && echo a>a.txt && echo b>b.txt && git add . && git commit -qm i && echo A>a.txt && rm b.txt && echo n>new.txt")
        out = c.changes("o/r")
        self.assertTrue(out["ok"], out)
        self.assertEqual(sorted(f["path"] for f in out["files"]), ["a.txt", "new.txt"])
        self.assertEqual(out["deleted"], ["b.txt"])
        self.assertFalse(c.changes("not-a-repo")["ok"])
        self.assertFalse(c.changes("o/missing")["ok"])


    def test_env_view_is_read_only_and_reports_desktop_prerequisites(self):
        r = E.view("s", "env")
        self.assertTrue(r["ok"])
        env = r["env"]
        for key in ("root", "cpus", "mem_available_mb", "tools", "home_writable"):
            self.assertIn(key, env)
        for tool in ("Xvfb", "xdotool", "openbox", "apt-get"):
            self.assertIn(tool, env["tools"])


class FakeDesktop:
    def __init__(self, running=False, fail_launch=False, fail_start=False):
        self.running = running
        self.fail_launch = fail_launch
        self.fail_start = fail_start
        self.calls = []

    def run_tool(self, args, session):
        self.calls.append((dict(args), session))
        action = args.get("action")
        if action == "status":
            return "error: the desktop is not running; call desktop with action=start" if not self.running else "phase=running"
        if action == "start":
            if self.fail_start:
                return "error: no display"
            self.running = True
            return "phase=running"
        if action == "launch":
            if self.fail_launch:
                return "error: browser missing"
            return f"phase=running app=browser url={args.get('url')}"
        if action == "show":
            return "phase=running note=the screen was offered to the user"
        return "ok"


class HandoffPage(unittest.TestCase):
    def test_safe_page_url_accepts_http_and_rejects_scripts_and_credentials(self):
        self.assertEqual(E.safe_page_url("https://github.com/login"), "https://github.com/login")
        self.assertIsNone(E.safe_page_url("http://example.com/a"))
        self.assertIsNone(E.safe_page_url("javascript:alert(1)"))
        self.assertIsNone(E.safe_page_url("file:///etc/passwd"))
        self.assertIsNone(E.safe_page_url("https://user:pass@example.com/"))
        self.assertIsNone(E.safe_page_url("https://localhost/x"))
        self.assertIsNone(E.safe_page_url("https://192.168.1.5/"))
        self.assertIsNone(E.safe_page_url(""))
        self.assertIsNone(E.safe_page_url("not a url"))

    def test_one_handoff_call_starts_the_desktop_opens_the_page_and_offers_the_screen(self):
        fake = FakeDesktop(running=False)
        out = E.run_handoff(
            {"kind": "signin", "reason": "سجّل دخولك إلى GitHub", "url": "https://github.com/login"},
            "user:sham_v2",
            desktop_mod=fake,
        )
        self.assertTrue(out["ok"])
        self.assertEqual(out["url"], "https://github.com/login")
        self.assertTrue(out["opened"])
        actions = [a["action"] for a, _ in fake.calls]
        self.assertEqual(actions, ["status", "start", "launch", "show"])
        self.assertEqual(fake.calls[2][0]["url"], "https://github.com/login")
        self.assertEqual(fake.calls[2][0]["app"], "browser")
        self.assertTrue(all(s == "user:sham_v2" for _, s in fake.calls))

    def test_a_running_desktop_is_not_restarted(self):
        fake = FakeDesktop(running=True)
        out = E.open_user_page("s", "https://example.com/login", desktop_mod=fake)
        self.assertTrue(out["ok"])
        self.assertEqual([a["action"] for a, _ in fake.calls], ["status", "launch", "show"])

    def test_an_unreachable_page_returns_an_error_and_does_not_hand_off(self):
        fake = FakeDesktop(running=True, fail_launch=True)
        out = E.run_handoff({"kind": "signin", "reason": "ادخل", "url": "https://example.com/login"}, "s", desktop_mod=fake)
        self.assertFalse(out["ok"])
        self.assertIn("browser missing", out["error"])

    def test_a_missing_reason_is_refused(self):
        out = E.run_handoff({"kind": "signin", "url": "https://example.com/login"}, "s")
        self.assertFalse(out["ok"])

    def test_step_returns_handoff_and_does_not_keep_looping(self):
        call = {"name": "computer_handoff", "arguments": {"kind": "signin", "reason": "ادخل", "url": "https://github.com/login"}, "text": ""}
        fake = FakeDesktop(running=True)
        kind, first, result = E.step(lambda p: '<tool_call>{"name": "computer_handoff", "arguments": {"kind": "signin", "reason": "ادخل"}}</tool_call>',
                                     lambda raw, prompt, names: {"name": "computer_handoff", "arguments": {"kind": "signin", "reason": "ادخل"}, "text": ""},
                                     "شام:", ["computer_handoff"], "s")
        self.assertEqual(kind, "handoff")
        self.assertEqual(first["name"], "computer_handoff")
        self.assertTrue(result["ok"])
        self.assertEqual(result["kind"], "signin")

    def test_several_calls_in_one_answer_run_the_first_complete_one(self):
        # live 2026-12-12 (agent_step probe): a bare JSON call followed by two <tool_call> blocks, the last one cut. One step per Studio call: the FIRST valid call is the step.
        import sham_native_tools as N
        prompt = "الأدوات المتاحة لك:\n- computer_write(path, content)\n- computer_read(path)\n- computer_run(command)\n"
        raw = ('{"name": "computer_write", "arguments": {"path": "note.txt", "content": "QW9-5503"}}\n\n'
               '<tool_call>{"name": "computer_read", "arguments": {"path": "note.txt"}}\n\n'
               '<tool_call>{"name": "computer_run", "arguments": {"command": "cat note.txt"}')
        call = N.extract_tool_call(raw, prompt, ["computer_write", "computer_read", "computer_run"])
        self.assertEqual(call["name"], "computer_write")
        self.assertEqual(call["arguments"], {"path": "note.txt", "content": "QW9-5503"})
        # an unknown first tool is skipped: the next valid one runs
        call2 = N.extract_tool_call(raw.replace("computer_write", "no_such_tool"), prompt, ["computer_read", "computer_run"])
        self.assertEqual(call2["name"], "computer_read")
        # a single well-formed call is unchanged, and plain text is still no call
        one = N.extract_tool_call('<tool_call>{"name": "computer_run", "arguments": {"command": "pwd"}}</tool_call>', prompt, None)
        self.assertEqual(one["arguments"], {"command": "pwd"})
        self.assertIsNone(N.extract_tool_call("لا يوجد استدعاء هنا", prompt, None))
        # a complete bare call followed by a stray closing tag still runs
        stray = N.extract_tool_call('{"name": "computer_run", "arguments": {"command": "pwd"}} </tool_call>', prompt, ["computer_run"])
        self.assertEqual(stray["arguments"], {"command": "pwd"})


if __name__ == "__main__":
    unittest.main()


def test_the_browser_waits_out_its_own_preparation(monkeypatch):
    import json
    import types

    import sham_embedded_tools as E
    replies = [{"ok": False, "error": "the browser is installing; try again in a few minutes"}] * 2 + [{"ok": True, "title": "Example Domain"}]
    fake = types.SimpleNamespace(api_browser_do=lambda _call: json.dumps(replies.pop(0)))
    monkeypatch.setattr(E, "load_browser", lambda: fake)
    monkeypatch.setattr(E.time, "sleep", lambda _s: None)
    assert "Example Domain" in E.run_embedded(E.BROWSER, {"action": "open", "url": "https://example.com"}, "s")
    assert not replies
