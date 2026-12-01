"""Nova's chat cache (2026-12-02): short conversations are kept on disk; the chat template renders an assistant turn the way it was generated; the vision file follows the loaded body.
Run: python -m unittest ai-system/modelscope-coder/tests/test_nova_chat_cache.py"""
import importlib.util
import os
import tempfile
import unittest
from pathlib import Path

os.environ["CODER_MODEL_PATH"] = "/nonexistent"
HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("coder_app_cache", os.path.join(HERE, "..", "app.py"))
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)


class NovaChatCache(unittest.TestCase):
    def test_short_chat_state_is_kept(self):
        self.assertLessEqual(app.SLOT_MIN_TOKENS, 300, "a 560-token chat costs 2-3 minutes to read again on the 9B; it must be saved")
        with tempfile.TemporaryDirectory() as tmp:
            app.SLOT_DIR = Path(tmp)
            app._LAST.update(conv="", start="")
            app._slot_call = lambda action, filename: (app.SLOT_DIR / filename).write_bytes(b"x" * 10) is not None if action == "save" else True
            job = {"conv": "c" * 20, "start": "s" * 20, "prefill": {"total": 562}, "status": "done"}
            app._slot_after(job)
            app._slot_flush("test")                       # the state is written lazily (idle / another conversation)
            self.assertTrue(app._conv_file(job).is_file(), "the 562-token conversation's state was thrown away")

    def test_template_file_is_used_and_marks_status(self):
        args = app._template_args()
        self.assertEqual(args[0], "--chat-template-file")
        self.assertTrue(Path(args[1]).is_file())
        self.assertEqual(app.STATE["chat_template"], "nova-stable-history")

    def test_template_keeps_the_empty_think_block_in_history(self):
        t = (Path(HERE) / ".." / "nova-chat-template.jinja").read_text(encoding="utf-8")
        self.assertIn("reasoning_content == ''", t)
        stock_branch = "{{- '<|im_start|>' + message.role + '\\n' + content }}"
        self.assertIn(stock_branch, t, "the stock branch stays for turns that carry real reasoning")

    def test_vision_file_follows_the_body(self):
        app.STATE["model_repo"] = "unsloth/Qwen3.5-9B-GGUF"
        self.assertEqual(app._mmproj_repo(), "unsloth/Qwen3.5-9B-GGUF")
        app.STATE["model_repo"] = "local"
        self.assertEqual(app._mmproj_repo(), app.MMPROJ_REPO)
        self.assertNotIn("35B", app.MMPROJ_REPO)

    def test_speculative_decoding_stays_on_with_vision_and_studio_16_reads_pictures(self):
        src = (Path(HERE) / ".." / "app.py").read_text(encoding="utf-8")
        self.assertNotIn("not _vision_wanted():\n        spec", src)
        vs = (Path(HERE) / ".." / "VISION_STUDIOS").read_text(encoding="utf-8").split()
        self.assertIn("coder-inference-server-16", [l for l in vs if not l.startswith("#")])


if __name__ == "__main__":
    unittest.main()
