"""Live facts (sham_live_facts.py): which turns are searched by the server, the query, the live figures and the agent-prompt reading. Offline (no network)."""
import unittest

import sham_live_facts as live


class LiveFactsTest(unittest.TestCase):
    def test_selftest(self):
        live._selftest()

    def test_owner_question_2026_12_17(self):
        q = "كيف حالك لماذا لم تبحث عن سعر الذهب اليوم"
        self.assertTrue(live.live_question(q))
        self.assertEqual(live.search_query(q), "سعر الذهب اليوم")
        prompt = "- web_search(query) — x\n\nالمستخدم: " + q + "\nشام:"
        self.assertEqual(live.agent_turn(prompt), (q, False))


class ClockLineNotSearched(unittest.TestCase):
    def test_the_engine_clock_line_is_not_part_of_the_question(self):
        p = "المستخدم: ابحث عن أحدث إصدار من بايثون\n[الوقت الحقيقي الآن: الاثنين، 28 ديسمبر 2026 (2026-12-28)، الساعة 16:40 (Europe/Istanbul). هذا هو اليوم الحالي.]\nشام:"
        import sham_live_facts as live
        self.assertEqual(live.agent_turn(p), ("ابحث عن أحدث إصدار من بايثون", False))


if __name__ == "__main__":
    unittest.main()
