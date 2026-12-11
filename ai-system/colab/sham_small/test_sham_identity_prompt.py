"""A body built from a pristine donor has no identity adapter: its identity comes from a system message (SHAM_PRO_IDENTITY_PROMPT), kept first and never trimmed."""
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sham_studio_chat as C  # noqa: E402


class Tok:
    def encode(self, text):
        return [ord(c) % 997 for c in text]


class Identity(unittest.TestCase):
    def tearDown(self):
        os.environ.pop("SHAM_PRO_IDENTITY_PROMPT", None)

    def test_no_prompt_changes_nothing(self):
        msgs = [{"role": "user", "content": "hi"}]
        self.assertEqual(C._with_identity(msgs), msgs)

    def test_prompt_is_prepended_once_and_leads_a_caller_system_message(self):
        os.environ["SHAM_PRO_IDENTITY_PROMPT"] = "أنت شام برو"
        msgs = [{"role": "user", "content": "من أنت؟"}]
        out = C._with_identity(msgs)
        self.assertTrue(out[0]["content"].startswith("أنت شام برو\nالتاريخ والوقت الآن بتوقيت Europe/Istanbul، وهو الصحيح"))     # the clock comes last: the identity prefix never changes
        self.assertEqual(out[0]["role"], "system")
        self.assertEqual(out[1:], msgs)
        own = [{"role": "system", "content": "x"}, *msgs]
        got = C._with_identity(own)
        self.assertTrue(got[0]["content"].startswith("أنت شام برو\n\nx\nالتاريخ والوقت الآن"))
        self.assertEqual(got[1:], msgs)     # the caller's system text stays, after the identity
        twice = C._with_identity(C._with_identity(own))
        self.assertEqual(twice[0]["content"].count("أنت شام برو"), 1)
        self.assertEqual(twice[0]["content"].count("التاريخ والوقت الآن"), 1)

    def test_clock_line(self):
        import datetime
        line = C.clock_line(datetime.datetime(2026, 12, 11, 0, 45))
        self.assertTrue(line.startswith("التاريخ والوقت الآن بتوقيت Europe/Istanbul، وهو الصحيح"), line)
        self.assertTrue(line.endswith("): الجمعة 2026-12-11 00:45"), line)
        self.assertIn("UTC", line)

    def test_clock_changes_only_at_its_end(self):
        """llama.cpp reuses the cached prompt up to the first differing token: everything before the day and time must be the same every minute."""
        import datetime
        a = C.clock_line(datetime.datetime(2026, 12, 11, 0, 45))
        b = C.clock_line(datetime.datetime(2027, 3, 2, 23, 59))
        fixed = a[: a.rindex("): ") + 3]
        self.assertTrue(b.startswith(fixed))                                  # every word before the day is the same
        self.assertEqual(a[len(fixed):], "الجمعة 2026-12-11 00:45")
        self.assertEqual(b[len(fixed):], "الثلاثاء 2027-03-02 23:59")

    def test_the_streamed_chat_carries_the_identity(self):
        """The app's plain chat is the streamed path: it must start with the same identity system message as the one-shot path."""
        os.environ["SHAM_PRO_IDENTITY_PROMPT"] = "أنت شام برو"
        tok = Tok()
        tok.vocab_size = 997
        tok.decode = lambda ids: ""
        seen = {}
        real = C._roll_tokens
        C._roll_tokens = lambda model, ids, *a, **k: (seen.setdefault("ids", list(ids)), iter(()))[1]
        try:
            list(C.qwen3_chat_stream(object(), tok, [{"role": "user", "content": "من أنت؟"}], 8))
        finally:
            C._roll_tokens = real
        head = tok.encode("<|im_start|>system\n") + tok.encode("أنت شام برو")
        self.assertEqual(seen["ids"][: len(head)], head)

    def test_system_is_first_in_the_prompt_and_survives_trimming(self):
        tok = Tok()
        msgs = [{"role": "system", "content": "S" * 5}, {"role": "user", "content": "a" * 40}, {"role": "assistant", "content": "b" * 40}, {"role": "user", "content": "c" * 10}]
        ids = C._qwen3_messages_prompt_ids(tok, msgs, 120)                    # too small for every turn: the oldest turns go, the system message stays
        head = tok.encode("<|im_start|>system\n") + tok.encode("S" * 5) + tok.encode("<|im_end|>\n")
        self.assertEqual(ids[: len(head)], head)
        self.assertLessEqual(len(ids), 120)
        self.assertNotIn(tok.encode("a" * 40)[0], ids[len(head):-len(tok.encode("<|im_start|>assistant\n"))][:5])   # the oldest turn went
        self.assertIn(tok.encode("c" * 10)[0], ids)                          # the last user turn is kept
        self.assertEqual(ids[-len(tok.encode("<|im_start|>assistant\n")):], tok.encode("<|im_start|>assistant\n"))

    def test_other_roles_are_still_refused(self):
        with self.assertRaises(ValueError):
            C._qwen3_messages_prompt_ids(Tok(), [{"role": "tool", "content": "x"}], 50)

    def test_the_one_prompt_path_carries_the_identity(self):
        """The site's chat, the stream and the agent step all go through _qwen3_prompt_ids: live 2026-12-10 the body answered "Alibaba Cloud" because only the message path had the identity."""
        tok = Tok()
        os.environ["SHAM_PRO_IDENTITY_PROMPT"] = "أنت شام برو"
        ids = C._qwen3_prompt_ids(tok, "من أنت؟", think=False)
        head = tok.encode("<|im_start|>system\n") + tok.encode("أنت شام برو\n")
        self.assertEqual(ids[: len(head)], head)
        os.environ.pop("SHAM_PRO_IDENTITY_PROMPT")
        self.assertNotEqual(C._qwen3_prompt_ids(tok, "من أنت؟", think=False)[: len(head)], head)


if __name__ == "__main__":
    unittest.main()
