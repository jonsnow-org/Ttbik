import unittest

import sham_one_think as think


class Think(unittest.TestCase):
    def test_an_ordinary_reply_costs_nothing(self):
        asked = []
        self.assertEqual(think.solve("أهلاً بك.", lambda t: asked.append(t) or "x"), "أهلاً بك.")
        self.assertEqual(asked, [])

    def test_the_children_outvote_a_wrong_first_answer(self):
        self.assertEqual(think.solve("الناتج: 12", lambda t: "خطوة. الناتج: ١٤."), "خطوة. الناتج: ١٤.")

    def test_without_a_majority_the_first_answer_stands(self):
        replies = iter(["الناتج: 1", "الناتج: 2", ""])
        self.assertEqual(think.solve("الناتج: 12", lambda t: next(replies), children=3), "الناتج: 12")

    def test_it_opens_only_when_it_answers_more_problems(self):
        right = {"q1": "5", "q2": "7", "q3": "9"}
        result = think.exam(lambda q, t: f"Answer: {right[q] if t else 0}", list(right.items()))
        self.assertEqual((result["direct"], result["passed"]), (0, 3))
        self.assertTrue(think.passed(result))
        self.assertFalse(think.passed({"direct": 3, "passed": 3, "total": 3}))
        self.assertEqual(len(think.problems(5)), 5)


if __name__ == "__main__":
    unittest.main()
