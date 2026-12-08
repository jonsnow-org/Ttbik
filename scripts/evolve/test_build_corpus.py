"""The self-evolution gate must measure what the owner notices: arithmetic and tool use, not only repo text (owner 2026-12-08)."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_corpus as B  # noqa: E402


def read(d, name):
    return [json.loads(l)["text"] for l in open(os.path.join(d, name + ".jsonl"), encoding="utf-8")]


class CorpusTests(unittest.TestCase):
    def test_sham_pro_gate_has_math_and_tool_guards(self):
        with tempfile.TemporaryDirectory() as d:
            rep = B.main("sham_pro", d)
            for name in ("guard_math", "guard_tools", "guard_arabic", "scan", "confirm", "final"):
                self.assertGreater(rep.get(name, 0), 0, name)
            math = read(d, "guard_math")
            self.assertTrue(all("=" in t for t in math))
            tools = read(d, "guard_tools")
            self.assertTrue(any("<tool_call>" in t for t in tools))

    def test_math_windows_are_correct_arithmetic(self):
        import re
        for t in B.math_texts(120):
            m = re.search(r"(\d+) × (\d+)؟", t)
            if m and "الحل" in t and "÷" not in t:
                self.assertTrue(t.endswith(str(int(m.group(1)) * int(m.group(2)))), t)

    def test_slices_stay_disjoint(self):
        with tempfile.TemporaryDirectory() as d:
            B.main("sham_pro", d)
            seen = set()
            for name in ("scan", "confirm", "final", "audit", "gap_pool", "guard_math", "guard_tools", "guard_arabic", "guard_code", "guard_english", "guard_terminal"):
                for t in read(d, name):
                    self.assertNotIn(t, seen)
                    seen.add(t)

    def test_nova_corpus_still_builds(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertGreater(B.main("nova", d)["scan"], 0)


if __name__ == "__main__":
    unittest.main()
