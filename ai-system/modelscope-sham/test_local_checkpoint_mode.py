"""Regression tests for the opt-in local CPU checkpoint loader.

These tests use tiny placeholder files and deliberately block the ModelScope SDK:
local mode must return the persistent directory before importing or calling it.
"""
from __future__ import annotations

import importlib
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from pathlib import Path


class _BlockModelScope:
    def find_spec(self, fullname, path=None, target=None):
        if fullname == "modelscope" or fullname.startswith("modelscope."):
            raise AssertionError("local checkpoint mode attempted to import ModelScope")
        return None


class LocalCheckpointModeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.ckpt = self.root / "final_merged.pt"
        self.tokenizer = self.root / "sham_small_tokenizer.json"
        self.ckpt.write_bytes(b"x" * 2048)
        self.tokenizer.write_text('{"version":"1"}' + (" " * 2048), encoding="utf-8")
        self.old = {k: os.environ.get(k) for k in ("SHAM_LOCAL_MODEL_DIR", "SHAM_MS_MODEL", "SHAM_LOCAL_API_TOKEN")}
        os.environ["SHAM_LOCAL_MODEL_DIR"] = str(self.root)
        os.environ["SHAM_MS_MODEL"] = "Jonjithup/sham-v2"
        source_dir = str(Path(__file__).resolve().parent)
        if source_dir not in sys.path:
            sys.path.insert(0, source_dir)
        sys.meta_path.insert(0, self.blocker)
        sys.modules.pop("app", None)
        self.app = importlib.import_module("app")
        self.messages = []
        self.app._say = self.messages.append

    blocker = _BlockModelScope()

    def tearDown(self):
        sys.meta_path.remove(self.blocker)
        sys.modules.pop("app", None)
        for key, value in self.old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def test_local_mode_returns_complete_checkpoint_without_hub_import(self):
        got = self.app._download()
        self.assertEqual(got, self.root)
        self.assertTrue(any("no ModelScope access" in line for line in self.messages))

    def test_local_api_auth_requires_exact_dedicated_bearer_token(self):
        os.environ["SHAM_LOCAL_API_TOKEN"] = "x" * 40
        good = SimpleNamespace(headers={"authorization": "Bearer " + ("x" * 40)})
        wrong = SimpleNamespace(headers={"authorization": "Bearer " + ("y" * 40)})
        missing = SimpleNamespace(headers={})
        self.assertEqual(self.app._local_api_auth(good), "sham-v2-client")
        self.assertIsNone(self.app._local_api_auth(wrong))
        self.assertIsNone(self.app._local_api_auth(missing))

    def test_local_mode_refuses_missing_checkpoint(self):
        self.ckpt.unlink()
        with self.assertRaisesRegex(FileNotFoundError, "checkpoint"):
            self.app._download()

    def test_local_mode_refuses_missing_tokenizer(self):
        self.tokenizer.unlink()
        with self.assertRaisesRegex(FileNotFoundError, "tokenizer"):
            self.app._download()

    def test_local_mode_refuses_missing_directory(self):
        os.environ["SHAM_LOCAL_MODEL_DIR"] = str(self.root / "missing")
        with self.assertRaisesRegex(FileNotFoundError, "not a directory"):
            self.app._download()


if __name__ == "__main__":
    unittest.main()
