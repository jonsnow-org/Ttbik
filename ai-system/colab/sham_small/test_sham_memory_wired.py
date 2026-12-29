"""The server's memory endpoints only use names the memory module really has, and are registered (live 2026-12-29: a removed function made every call fail)."""
import ast
import re
import unittest
from pathlib import Path

import sham_memory

APP = (Path(__file__).resolve().parents[2] / "modelscope-sham" / "app.py").read_text(encoding="utf-8")


class WiredTest(unittest.TestCase):
    def test_every_name_taken_from_the_module_exists(self):
        tree = ast.parse(APP)
        used = {n.attr for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) and f.name in ("chat_memory", "memory_forget", "_memory")
                for n in ast.walk(f) if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in ("mem", "sham_memory")}
        self.assertIn("memory_answer", used)
        self.assertEqual([name for name in sorted(used) if not hasattr(sham_memory, name)], [])

    def test_both_endpoints_are_registered(self):
        for api in ("chat_memory", "memory_forget"):
            self.assertTrue(re.search(rf'api_name="{api}"', APP), api)


if __name__ == "__main__":
    unittest.main()
