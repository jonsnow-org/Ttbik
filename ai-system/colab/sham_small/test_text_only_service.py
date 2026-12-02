"""Text-only serving is an explicit recovery mode, never a random media fallback."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import serve


class _TextTokenizer:
    pass


class _Model:
    def eval(self):
        return self


class TextOnlyServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.checkpoint = self.root / "final_merged.pt"
        self.tokenizer = self.root / "sham_small_tokenizer.json"
        self.checkpoint.write_bytes(b"checkpoint")
        self.tokenizer.write_text("tokenizer", encoding="utf-8")
        self.saved = {k: os.environ.get(k) for k in ("SHAM_ALLOW_TEXT_ONLY", "SHAM_SERVE_CHAT")}
        os.environ["SHAM_SERVE_CHAT"] = "0"
        serve._state.clear()

    def tearDown(self):
        serve._state.clear()
        for key, value in self.saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.temp.cleanup()

    def _load_with_missing_media(self):
        with (
            patch("serve.load_checkpoint", return_value=(_Model(), 112, {})),
            patch("serve.ShamTextTokenizer.load", return_value=_TextTokenizer()),
            patch("serve._trained_media_tokenizer", return_value=None),
            patch("serve._trained_motion_tokenizer", return_value=None),
            patch("sham_tok_id.resolve", return_value=(str(self.tokenizer), "matching test tokenizer")),
        ):
            serve.load_model(str(self.checkpoint), str(self.tokenizer))

    def test_explicit_text_only_mode_loads_body_without_inventing_media_codecs(self):
        os.environ["SHAM_ALLOW_TEXT_ONLY"] = "1"
        self._load_with_missing_media()
        self.assertIsNone(serve._state["image_tokenizer"])
        self.assertIsNone(serve._state["audio_tokenizer"])
        self.assertIsNone(serve._state["motion_tokenizer"])
        self.assertEqual(
            serve._state["media_capabilities"],
            {"image": False, "audio": False, "video": False, "text_only": True},
        )

    def test_normal_service_still_refuses_missing_trained_media_codecs(self):
        os.environ.pop("SHAM_ALLOW_TEXT_ONLY", None)
        with self.assertRaisesRegex(RuntimeError, "ترميز"):
            self._load_with_missing_media()


if __name__ == "__main__":
    unittest.main()
