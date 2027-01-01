import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))
from qalam import think_together as think  # noqa: E402


class Think(unittest.TestCase):
    def test_an_ordinary_reply_costs_nothing(self):
        asked = []
        self.assertEqual(think.solve("أهلاً بك.", lambda t: asked.append(t) or "x"), "أهلاً بك.")
        self.assertEqual(asked, [])

    def test_the_children_outvote_a_wrong_first_answer(self):
        self.assertEqual(think.solve("ANSWER: 12", lambda t: "[step] ANSWER: 14"), "[step] ANSWER: 14")

    def test_it_opens_only_when_it_answers_more_problems(self):
        right = {"q1": "5", "q2": "7", "q3": "9"}
        result = think.exam(lambda q, t: f"ANSWER: {right[q] if t else 0}", list(right.items()))
        self.assertTrue(think.passed(result))
        self.assertFalse(think.passed({"direct": 3, "passed": 3, "total": 3}))

    def test_every_exam_problem_has_its_truth(self):
        self.assertTrue(all(truth for _q, truth in think.problems(10)))


if __name__ == "__main__":
    unittest.main()
