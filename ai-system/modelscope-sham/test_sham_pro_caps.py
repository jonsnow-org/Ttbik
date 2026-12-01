"""Studio-side caps: long conversations must not be rejected at 24 turns."""
from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("SHAM_MS_MODEL", "novaai2026/sham-v2")

import app as sham_app  # noqa: E402


class ChatParamsCaps(unittest.TestCase):
    def _messages(self, n: int):
        out = []
        for i in range(n - 1):
            out.append({"role": "user" if i % 2 == 0 else "assistant", "content": f"t{i}"})
        out.append({"role": "user", "content": "current"})
        return out

    def test_twenty_five_and_eighty_turns_are_accepted(self):
        for n in (1, 12, 24, 25, 40, 80):
            clean, tokens, temp, thought = sham_app._chat_params(
                json.dumps(self._messages(n), ensure_ascii=False), 4096, 0.6, 0
            )
            self.assertEqual(clean[-1]["content"], "current", f"{n} turns")
            self.assertEqual(len(clean), n)
            self.assertEqual(tokens, 4096)

    def test_a_huge_payload_is_trimmed_not_rejected(self):
        clean, *_ = sham_app._chat_params(json.dumps(self._messages(300)), 512, 0.6, 0)
        self.assertEqual(len(clean), 256)
        self.assertEqual(clean[-1]["content"], "current")

    def test_empty_or_non_list_still_rejected(self):
        with self.assertRaises(ValueError):
            sham_app._chat_params("[]", 512, 0.6, 0)
        with self.assertRaises(ValueError):
            sham_app._chat_params("{}", 512, 0.6, 0)


if __name__ == "__main__":
    unittest.main()
