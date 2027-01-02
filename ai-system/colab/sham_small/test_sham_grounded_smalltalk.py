import unittest

import sham_grounded


class SmallTalk(unittest.TestCase):
    def test_a_greeting_is_not_looked_up(self):
        searched = []
        for text in ("مرحبا كيف حالك", "السلام عليكم ورحمة الله", "صباح الخير", "شكرا جزيلا", "hello, how are you", "thanks, good night"):
            found = sham_grounded.find(text, None, lambda q: searched.append(q) or [type("H", (), {"title": text, "body": text})()])
            self.assertEqual(found, [], text)

    def test_a_question_still_is(self):
        hit = type("H", (), {"title": "فرنسا", "body": "عاصمة فرنسا هي باريس"})()
        self.assertTrue(sham_grounded.find("ما عاصمة فرنسا؟", None, lambda q: [hit]))


if __name__ == "__main__":
    unittest.main()


class Useless(unittest.TestCase):
    def test_a_refusal_or_a_copied_page_is_not_an_answer(self):
        page = "رفع أسي - ويكيبيديا: الرفع الأسي أو الرفع إلى أس هو تكرار ضرب العدد في نفسه عدة مرات"
        self.assertTrue(sham_grounded.useless("لا أجد الجواب في المراجع التي وصلتني.", [page]))
        self.assertTrue(sham_grounded.useless(page[:60], [page]))
        self.assertTrue(sham_grounded.useless("", [page]))
        self.assertFalse(sham_grounded.useless("دمشق.", ["دمشق عاصمة سوريا وأكبر مدنها"]))
        self.assertFalse(sham_grounded.useless("عاصمة سوريا هي دمشق، وهي من أقدم المدن المأهولة في العالم.", [page]))
