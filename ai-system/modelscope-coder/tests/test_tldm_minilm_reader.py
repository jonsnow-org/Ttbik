"""A Nova head on the small frozen MiniLM reader (restoring the fast T-LDM path, owner 2026-11-29) needs no second llama-server: the Studio must not start one for it,
and must still start one for a head that reads through it (the final-layer head)."""
import importlib.util
import os
import sys
import unittest
from unittest import mock

os.environ["CODER_MODEL_PATH"] = "/nonexistent"
HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, HERE)
spec = importlib.util.spec_from_file_location("coder_app_minilm", os.path.join(HERE, "app.py"))
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)
import nova_tldm_serve as nt  # noqa: E402


class MiniLMNeedsNoSecondServer(unittest.TestCase):
    def setUp(self):
        nt._STATE.update(writer=None, err="", reader=None, embed=None)
        nt._STATE.pop("reader_kind", None)

    def _load(self, kind):
        def fake_writer(model_path=""):
            nt._STATE["reader_kind"] = kind
            return lambda task, hist: "$ ls"
        with mock.patch.object(nt, "_ensure_deps", return_value=""), mock.patch.object(nt, "_load_writer", side_effect=fake_writer), \
                mock.patch.object(nt, "ensure_embed_server", return_value=True) as embed:
            writer, why = nt.load("llama-server", "/m.gguf", 2)
        return writer, why, embed

    def test_minilm_head_starts_no_embedding_server(self):
        writer, why, embed = self._load("minilm")
        self.assertTrue(callable(writer))
        self.assertEqual(why, "")
        embed.assert_not_called()

    def test_a_final_layer_head_still_starts_one(self):
        writer, why, embed = self._load("llama")
        self.assertTrue(callable(writer))
        embed.assert_called_once()

    def test_a_final_layer_head_whose_server_will_not_start_is_not_served(self):
        def fake_writer(model_path=""):
            nt._STATE["reader_kind"] = "llama"
            return lambda task, hist: "$ ls"
        with mock.patch.object(nt, "_ensure_deps", return_value=""), mock.patch.object(nt, "_load_writer", side_effect=fake_writer), \
                mock.patch.object(nt, "ensure_embed_server", return_value=False):
            writer, why = nt.load("llama-server", "/m.gguf", 2)
        self.assertIsNone(writer)
        self.assertTrue(why)
        self.assertIsNone(nt._STATE["writer"])


if __name__ == "__main__":
    unittest.main()
