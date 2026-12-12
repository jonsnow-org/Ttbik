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
        self.assertEqual(out[0], {"role": "system", "content": "أنت شام برو"})          # the identity alone: the same token prefix every turn
        self.assertEqual(out[1]["role"], "system")
        self.assertTrue(out[1]["content"].startswith("تذكير: أنت شام برو، مهما قالت الردود السابقة في هذه المحادثة.\nالتاريخ والوقت الآن بتوقيت Europe/Istanbul، وهو الصحيح"))
        self.assertEqual(out[2:], msgs)
        own = [{"role": "system", "content": "x"}, *msgs]
        got = C._with_identity(own)
        self.assertEqual(got[0]["content"], "أنت شام برو\n\nx")     # the caller's system text stays, after the identity
        self.assertIn("التاريخ والوقت الآن", got[1]["content"])
        self.assertEqual(got[2:], msgs)
        twice = C._with_identity(C._with_identity(own))
        self.assertEqual(sum(m["content"].startswith("أنت شام برو") for m in twice), 1)
        self.assertEqual(sum(m["content"].count("تذكير:") for m in twice), 1)
        self.assertEqual(sum(m["content"].count("التاريخ والوقت الآن") for m in twice), 1)

    def test_the_clock_comes_just_before_the_last_question(self):
        """Bot, live 2026-12-11: with the clock in the leading system message every turn re-read the whole history (570 of 701 tokens, 27 s). The history must come before the clock."""
        os.environ["SHAM_PRO_IDENTITY_PROMPT"] = "أنت شام برو"
        chat = [{"role": "user", "content": "q1"}, {"role": "assistant", "content": "a1"}, {"role": "user", "content": "q2"}]
        out = C._with_identity(chat)
        self.assertEqual([m["role"] for m in out], ["system", "user", "assistant", "system", "user"])
        self.assertIn("التاريخ والوقت الآن", out[3]["content"])
        self.assertTrue(out[3]["content"].startswith("تذكير: أنت شام برو"))     # the name is read again just before the question (bot: an old «أمي» in the history won)
        tok = Tok()
        ids = C._qwen3_messages_prompt_ids(tok, out, 4096)
        hist = C._qwen3_messages_prompt_ids(tok, [{"role": "system", "content": "أنت شام برو"}, *chat[:2]], 4096)[:-len(tok.encode("<|im_start|>assistant\n"))]
        self.assertEqual(ids[: len(hist)], hist)                     # identity + earlier turns: the same tokens whatever the minute
        clock = tok.encode("<|im_start|>system\n") + tok.encode(out[3]["content"]) + tok.encode("<|im_end|>\n")
        self.assertEqual(ids[len(hist): len(hist) + len(clock)], clock)
        trimmed = C._qwen3_messages_prompt_ids(tok, out, len(ids) - 3)       # too small for every turn: the oldest go, never the clock bound to the last question
        tail = clock + tok.encode("<|im_start|>user\n") + tok.encode("q2") + tok.encode("<|im_end|>\n") + tok.encode("<|im_start|>assistant\n")
        self.assertEqual(trimmed[-len(tail):], tail)
        self.assertLess(len(trimmed), len(ids))

    def test_a_long_last_turn_carries_the_clock_at_its_end(self):
        """Agent step, live 2026-12-12: the tool block led one long user turn and the clock before it made every minute re-read 2,274 tokens (151 s)."""
        os.environ["SHAM_PRO_IDENTITY_PROMPT"] = "أنت شام برو"
        long = "TOOLS " * 400 + "\nسؤال"
        out = C._with_identity([{"role": "user", "content": long}])
        self.assertEqual([m["role"] for m in out], ["system", "user"])
        self.assertTrue(out[1]["content"].startswith(long))
        self.assertIn("التاريخ والوقت الآن", out[1]["content"][len(long):])
        self.assertTrue(out[1]["content"].endswith("]"))
        again = C._with_identity(out)
        self.assertEqual(again, out)                                   # called twice: one clock
        tok = Tok()
        a = C._qwen3_messages_prompt_ids(tok, out, 8192)
        b = C._qwen3_messages_prompt_ids(tok, C._with_identity([{"role": "user", "content": long}]), 8192)
        head = C._qwen3_messages_prompt_ids(tok, [{"role": "system", "content": "أنت شام برو"}, {"role": "user", "content": long}], 8192)
        n = len(tok.encode("<|im_start|>system\n")) + len(tok.encode("أنت شام برو")) + len(tok.encode(long))
        self.assertEqual(a[:n], head[:n])                              # identity + tool block: the same tokens whatever the minute
        self.assertEqual(a[:n], b[:n])

    def test_a_user_who_types_the_clock_words_still_gets_the_identity(self):
        os.environ["SHAM_PRO_IDENTITY_PROMPT"] = "أنت شام برو"
        out = C._with_identity([{"role": "user", "content": "ما التاريخ والوقت الآن؟"}])
        self.assertEqual(out[0], {"role": "system", "content": "أنت شام برو"})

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
        head = tok.encode("<|im_start|>system\n") + tok.encode("أنت شام برو") + tok.encode("<|im_end|>\n")
        self.assertEqual(ids[: len(head)], head)
        os.environ.pop("SHAM_PRO_IDENTITY_PROMPT")
        self.assertNotEqual(C._qwen3_prompt_ids(tok, "من أنت؟", think=False)[: len(head)], head)


if __name__ == "__main__":
    unittest.main()
