import os
import tempfile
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

    def test_it_remembers_how_its_tasks_went_per_user(self):
        import sham_experience
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"SHAM_SELF_LEARN_DIR": d}):
            sham_experience.keep("7:sham", "اقرأ ملف الإعدادات وأصلحه", [{"name": "computer_read", "result": "ok"}, {"name": "computer_run", "result": "error: x"}, {"name": "computer_read", "result": "ok"}])
            said = sham_experience.line("7:sham", "اقرأ ملف الإعدادات")
            self.assertIn("computer_read", said)
            self.assertIn("وفشلت computer_run", said)
            self.assertEqual(sham_experience.line("8:sham", "اقرأ ملف الإعدادات"), "")


if __name__ == "__main__":
    unittest.main()
