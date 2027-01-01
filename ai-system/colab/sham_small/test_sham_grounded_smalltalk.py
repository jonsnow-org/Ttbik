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
