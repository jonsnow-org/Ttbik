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


if __name__ == "__main__":
    unittest.main()
