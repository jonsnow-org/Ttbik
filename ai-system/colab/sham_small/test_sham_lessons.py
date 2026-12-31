import unittest
from unittest import mock

import self_learn


class OwnLessons(unittest.TestCase):
    def test_the_lesson_command_is_read_by_the_model(self):
        self.assertEqual(self_learn.lesson_of("/علّم قطة بيضاء"), "قطة بيضاء")
        self.assertIsNone(self_learn.lesson_of("ما هذه الصورة؟"))

    def test_only_public_web_results_are_read(self):
        kept = []
        with mock.patch.object(self_learn, "record_experience", lambda q, hits, sources: kept.append(q) or {"queued": True}):
            page = "x" * 300
            n = self_learn.record_reading("سؤال", [{"name": "computer_read", "result": page}, {"name": "fetch_page", "result": page},
                                                   {"name": "fetch_page", "result": "error: no"}])
        self.assertEqual((n, len(kept)), (1, 1))


if __name__ == "__main__":
    unittest.main()
