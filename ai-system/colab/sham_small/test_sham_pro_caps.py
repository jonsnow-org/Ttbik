"""Comprehensive read/write-cap measurements for Sham Pro (no model weights).

The owner's order: high read and write speed, no ceiling that fails a long task or a
short reply. The body's max_seq_len (16,384, native 32,768) is the only hard bound.
"""
from __future__ import annotations

import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

MODULE_PATH = Path(__file__).with_name("sham_studio_chat.py")


def load_module():
    name = "_sham_pro_caps_chat"
    spec = importlib.util.spec_from_file_location(name, MODULE_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError("could not load sham_studio_chat.py")
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {"torch": types.ModuleType("torch")}):
        sys.modules[name] = module
        try:
            spec.loader.exec_module(module)
        finally:
            sys.modules.pop(name, None)
    return module


class CharacterTokenizer:
    def encode(self, text):
        return [ord(ch) for ch in text]


CONTEXT = 16384


def long_conversation(turns: int, chars: int = 200):
    msgs = []
    for i in range(turns - 1):
        role = "user" if i % 2 == 0 else "assistant"
        msgs.append({"role": role, "content": f"T{i:02d} " + ("x" * (chars - 4))})
    msgs.append({"role": "user", "content": "CURRENT_QUESTION_MUST_STAY " + ("y" * 80)})
    return msgs


class ShamProCaps(unittest.TestCase):
    def setUp(self):
        self.mod = load_module()
        self.tok = CharacterTokenizer()

    def test_rolling_write_of_4096_does_not_starve_the_16k_prompt(self):
        """Before: non-stream reserved the full 4096, leaving only 12,280 prompt tokens.
        After: reserve at most context/16 (1024) so a long write and a long read both fit."""
        b80 = self.mod.qwen3_prompt_budget(CONTEXT, 80, rolling=True)
        b768 = self.mod.qwen3_prompt_budget(CONTEXT, 768, rolling=True)
        b4096 = self.mod.qwen3_prompt_budget(CONTEXT, 4096, rolling=True)
        b8192 = self.mod.qwen3_prompt_budget(CONTEXT, 8192, rolling=True)
        # A short reply still reserves its own small n (not a huge floor that shrinks the prompt).
        self.assertEqual(b80, CONTEXT - 80 - 8)
        # 4096 and 8192 must not collapse the prompt below ~15k (the old 4096 path left 12,280).
        self.assertGreaterEqual(b4096, 15000)
        self.assertGreaterEqual(b8192, 15000)
        self.assertGreaterEqual(b4096, b768 - 512)
        self.assertEqual(b4096, b8192)  # write reserve is capped; bigger max_new does not steal more prompt

    def test_nonrolling_think_path_still_reserves_the_whole_answer(self):
        b = self.mod.qwen3_prompt_budget(CONTEXT, 4096, think_tokens=0, rolling=False)
        self.assertEqual(b, CONTEXT - 4096 - 8)

    def test_short_reply_is_allowed_at_every_write_budget(self):
        for n in (80, 512, 768, 4096):
            self.assertGreaterEqual(n, 40)
            leftover = self.mod.qwen3_prompt_budget(CONTEXT, n, rolling=True) - 200
            self.assertGreater(leftover, 10000)

    def test_twelve_turn_client_cap_was_the_read_bottleneck(self):
        """40 turns of ~200 chars fit the 16,384 window; keeping only 12 drops most of them."""
        msgs = long_conversation(40)
        budget = self.mod.qwen3_prompt_budget(CONTEXT, 4096, rolling=True)
        all_ids = self.mod._qwen3_messages_prompt_ids(self.tok, msgs, budget)
        twelve = self.mod._qwen3_messages_prompt_ids(self.tok, msgs[-12:], budget)
        all_text = "".join(chr(i) for i in all_ids)
        twelve_text = "".join(chr(i) for i in twelve)
        self.assertIn("CURRENT_QUESTION_MUST_STAY", all_text)
        self.assertIn("CURRENT_QUESTION_MUST_STAY", twelve_text)
        self.assertGreater(len(all_ids), 8000)
        self.assertLess(len(twelve), 3500)
        # The 12-turn cap dropped more than half of a conversation the window can hold.
        self.assertGreater(len(all_ids) - len(twelve), 5000)

    def test_forty_and_eighty_turns_keep_the_current_question(self):
        budget = self.mod.qwen3_prompt_budget(CONTEXT, 4096, rolling=True)
        for n in (40, 80):
            ids = self.mod._qwen3_messages_prompt_ids(self.tok, long_conversation(n), budget)
            text = "".join(chr(i) for i in ids)
            self.assertIn("CURRENT_QUESTION_MUST_STAY", text, f"{n} turns lost the current question")
            self.assertLessEqual(len(ids), budget)

    def test_stream_and_plain_paths_share_the_rolling_budget(self):
        src = MODULE_PATH.read_text(encoding="utf-8")
        self.assertIn("qwen3_prompt_budget(context, n, rolling=True)", src)
        self.assertNotIn("context - min(n, context // 2)", src)


if __name__ == "__main__":
    unittest.main()
