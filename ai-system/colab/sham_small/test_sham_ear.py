"""sham_ear.py: the speech-to-text tool of the model's own code, offline (the recogniser is injected)."""
import unittest

import sham_ear as ear


class EarTest(unittest.TestCase):
    def tearDown(self):
        ear.set_backend(None)

    def test_selftest(self):
        ear._selftest()

    def test_temp_file_is_removed_and_language_is_passed(self):
        seen = {}

        def backend(path, lang):
            import os
            seen["exists"] = os.path.exists(path)
            seen["path"] = path
            seen["lang"] = lang
            return "hello", "en", 1.0
        ear.set_backend(backend)
        r = ear.transcribe(b"abc", "EN")
        self.assertTrue(r["ok"])
        self.assertTrue(seen["exists"])
        self.assertEqual(seen["lang"], "en")
        import os
        self.assertFalse(os.path.exists(seen["path"]))

    def test_without_recogniser_it_says_so(self):
        ear.set_backend(None)
        import os
        os.environ.pop("SHAM_EAR", None)
        if not ear.available():
            r = ear.transcribe(b"abc")
            self.assertFalse(r["ok"])
            self.assertIn("غير مفعّل", r["error"])


if __name__ == "__main__":
    unittest.main()
