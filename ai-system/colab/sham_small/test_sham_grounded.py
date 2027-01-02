import unittest

import sham_grounded as G
import sham_one_exam as E


class _Bank:
    def __init__(self, rows):
        self.rows = rows

    def search(self, q, k):
        return [{"text": t} for t in self.rows]


class GroundedTest(unittest.TestCase):
    def test_only_a_passage_about_the_question_is_used_and_the_web_answers_when_the_bank_cannot(self):
        bank = _Bank(["عاصمة سوريا هي دمشق، وهي من أقدم المدن المأهولة.", "وصفة لطبخ الأرز."])
        self.assertEqual(len(G.find("ما هي عاصمة سوريا؟", bank)), 1)
        self.assertEqual(G.find("مرحبا كيف حالك اليوم", bank), [])
        hit = type("H", (), {"title": "Comet", "body": "A new comet was seen this week."})
        self.assertEqual(G.find("Which comet was seen this week?", _Bank([]), lambda q: [hit]), ["Comet: A new comet was seen this week."])

    def test_the_layout_is_the_one_it_was_trained_on_and_the_exam_counts_answers(self):
        from model import SpecialTokens
        ids = G.prompt_ids(lambda s: [1] * min(len(s), 300), "سؤال طويل " * 5, ["مصدر " * 100, "آخر"])
        self.assertEqual(ids[0], SpecialTokens.BOS)
        self.assertEqual(ids[-1], SpecialTokens.RESULT_END)
        self.assertLess(ids.index(SpecialTokens.SEARCH_END), ids.index(SpecialTokens.RESULT_START))
        self.assertEqual(E.grounded(lambda q, p: p[0])["passed"], 5)
        self.assertEqual(E.grounded(lambda q, p: "لا أعرف")["passed"], 0)


if __name__ == "__main__":
    unittest.main()


class Cite(unittest.TestCase):
    def test_the_page_that_was_read_is_named_under_the_answer(self):
        import sham_grounded as G
        from types import SimpleNamespace
        links: list = []
        hit = SimpleNamespace(title="Damascus", body="Damascus is the capital of Syria", href="https://example.org/damascus")
        got = G.find("capital of Syria", None, lambda q: [hit], links)
        self.assertEqual(len(got), 1)
        self.assertEqual(G.cite("Damascus", links), "Damascus\n\nالمصدر: https://example.org/damascus")
        self.assertEqual(G.cite("Damascus", []), "Damascus")
