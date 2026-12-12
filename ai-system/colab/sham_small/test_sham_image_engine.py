"""Sham Pro's picture engine: the request words come off, the body's answer is cleaned, and without a staged engine nothing changes."""
import os
import unittest
from unittest import mock

import sham_image_engine as eng


class Subject(unittest.TestCase):
    def test_request_words_come_off(self):
        self.assertEqual(eng.subject("قم بتوليد صورة قطة على شاطئ البحر"), "قطة على شاطئ البحر")
        self.assertEqual(eng.subject("ارسم لي صورة فتاة حسناء"), "فتاة حسناء")
        self.assertEqual(eng.subject("a red car at night"), "a red car at night")

    def test_latin_subject_needs_no_rewrite(self):
        self.assertEqual(eng.english_prompt(None, None, "قم بتوليد صورة a cat on a beach"), "a cat on a beach")

    def test_clean_prompt(self):
        self.assertEqual(eng.clean_prompt('<think>x</think>Prompt: "a cat on a sunny beach, photo"\nmore'), "a cat on a sunny beach, photo")


class NoEngine(unittest.TestCase):
    def test_no_engine_dir_is_none(self):
        with mock.patch.dict(os.environ, {"SHAM_IMAGE_ENGINE_DIR": ""}):
            self.assertEqual(eng.engine_dir(), "")
            self.assertIsNone(eng.image_result(None, None, "قطة"))

    def test_engine_result_shape(self):
        with mock.patch.object(eng, "engine_dir", return_value="/x"), mock.patch.object(eng, "english_prompt", return_value="a cat"), \
             mock.patch.object(eng, "render_png", return_value=b"\x89PNG"):
            r = eng.image_result(None, None, "قطة")
        self.assertEqual((r["type"], r["mime"], r["engine"], r["prompt"]), ("image", "image/png", "sdxs", "a cat"))

    def test_rewrite_failure_falls_back_to_subject(self):
        with mock.patch("sham_studio_chat.qwen3_chat_messages", side_effect=RuntimeError("x")):
            self.assertEqual(eng.english_prompt(object(), object(), "قم بتوليد صورة قطة"), "قطة")


if __name__ == "__main__":
    unittest.main()
