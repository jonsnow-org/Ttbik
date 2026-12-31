"""The server's memory endpoints only use names the memory module really has, and are registered (live 2026-12-29: a removed function made every call fail)."""
import ast
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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

    def test_a_message_is_answered_alone_unless_it_asks_for_a_stored_fact(self):
        history = [{"q": "مرحبا", "a": "المخرجات: olleh"}]
        with tempfile.TemporaryDirectory() as root, mock.patch.dict(os.environ, {"SHAM_MEMORY_DIR": root}, clear=False), \
                mock.patch.object(sham_memory, "weight_fingerprint", return_value="x"):
            os.environ.pop("SHAM_MEMORY_HISTORY", None)
            res = sham_memory.memory_answer(None, None, "u", "ماهي عاصمة لبنان", history=history)     # no model needed: it is not asked
            self.assertTrue(res["alone"])
            self.assertEqual(res["memory"]["kept_turns"], 1)


if __name__ == "__main__":
    unittest.main()
