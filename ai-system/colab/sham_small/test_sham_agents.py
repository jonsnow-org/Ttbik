"""Parent and child agents in Sham's own tool loop."""
import contextlib
import threading
import unittest

import sham_computer as C


class ChildrenTest(unittest.TestCase):
    def tearDown(self):
        C.AGENT_SLOTS = None

    def test_task_shapes(self):
        self.assertEqual(C.child_tasks({"tasks": [{"title": "a", "task": "افحص البنية"}, {"helper": "runner", "arg": "o/r"}, "x", {"task": "over the limit"}]}), ["افحص البنية", "runner o/r", "x"])
        self.assertEqual(C.child_tasks({"task": "one"}), ["one"])
        self.assertEqual(C.run_children(None, None, None, {}), "error: delegate needs tasks")

    def test_children_run_together_on_free_slots(self):
        gate = threading.Barrier(2, timeout=10)          # passes only when both children are inside at the same moment

        @contextlib.contextmanager
        def slot():
            yield "slot-model", False

        C.AGENT_SLOTS = slot

        def gen(model, task):
            gate.wait()
            return f"done {task} on {model}"

        out = C.run_children("parent", None, None, {"tasks": ["a", "b"]}, generate=gen)
        self.assertEqual(out, "[1] a: done a on slot-model\n[2] b: done b on slot-model")

    def test_without_slots_they_run_on_the_parent_model(self):
        out = C.run_children("parent", None, None, {"tasks": ["a"]}, generate=lambda m, t: f"{m}:{t}")
        self.assertEqual(out, "[1] a: parent:a")

    def test_the_parent_call_is_recognised(self):
        from sham_native_tools import extract_tool_call
        text = '<tool_call>{"name": "delegate", "arguments": {"tasks": [{"task": "b"}]}}</tool_call>'
        call = extract_tool_call(text, C._TOOLS_PROMPT + "\n- delegate(args) — x", list(C.TOOL_NAMES) + ["delegate"])
        self.assertEqual(call["name"], "delegate")

    def test_browser_desktop_and_sandbox_calls_reach_the_embedded_runner(self):
        from unittest import mock

        import sham_embedded_tools as E
        self.assertTrue({"browser", "desktop", "sandbox_exec"} <= set(C._embedded_names()))
        computer = C.Computer("t-embedded")
        seen = []
        with mock.patch.object(E, "run_embedded", lambda name, args, session: seen.append((name, session)) or "ok"):
            for name in ("browser", "desktop", "sandbox_exec"):
                self.assertEqual(C.run_tool_call(computer, {"name": name, "arguments": {"command": "ls"}}), "ok")
        self.assertEqual(seen, [("browser", "t-embedded"), ("desktop", "t-embedded"), ("computer_run", "t-embedded")])

    def test_each_user_has_their_own_computer_and_an_unknown_one_gets_a_throwaway(self):
        import sham_studio_chat as S
        text, modes = S.split_modes("[[sham sid=0123456789abcdef temp=0.2]]\nhello")
        self.assertEqual((text, modes["sid"]), ("hello", "0123456789abcdef"))
        self.assertNotIn("sid", S.split_modes("[[sham sid=../../x]]\nhello")[1])
        mine, temp = S.session_computer("0123456789abcdef")
        other, _ = S.session_computer("fedcba9876543210")
        self.assertFalse(temp)
        self.assertNotEqual(mine.home, other.home)
        one, temp_one = S.session_computer("")
        two, _ = S.session_computer("")
        self.assertTrue(temp_one)
        self.assertNotEqual(one.home, two.home)
        self.assertFalse(one.embedded)


if __name__ == "__main__":
    unittest.main()
