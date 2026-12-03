from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


class ShamProLightningLocalOnlyTests(unittest.TestCase):
    def test_shared_input_helper_never_selects_modelscope_in_lightning_local_only_mode(self):
        import sham_inputs

        with patch.dict(os.environ, {
            "SHAM_LIGHTNING_LOCAL_ONLY": "1",
            "SHAM_HEAD_SOURCE": "modelscope",
        }, clear=False):
            self.assertFalse(sham_inputs._on_modelscope())

    def test_checkpoint_fetch_does_not_try_modelscope_even_when_old_source_env_is_set(self):
        import sham_inputs

        with tempfile.TemporaryDirectory() as tmp:
            previous_root = sham_inputs.FETCH_ROOT
            try:
                sham_inputs.FETCH_ROOT = Path(tmp) / "inputs"
                with patch.dict(os.environ, {
                    "SHAM_LIGHTNING_LOCAL_ONLY": "1",
                    "SHAM_HEAD_SOURCE": "modelscope",
                }, clear=False):
                    with patch.object(sham_inputs, "_ensure_credentials", return_value=""):
                        with patch.object(sham_inputs, "_head_from_modelscope", side_effect=AssertionError("ModelScope head pull attempted")):
                            with patch.object(sham_inputs, "_ms_pull", side_effect=AssertionError("ModelScope fallback attempted")):
                                self.assertIsNone(sham_inputs.fetch_dataset("sham-merged-checkpoint"))
            finally:
                sham_inputs.FETCH_ROOT = previous_root

    def test_motion_job_does_not_resume_a_shared_kaggle_tokenizer_for_sham_pro(self):
        import motion_job
        import motion_tokenizer

        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(motion_job, "WORK", Path(tmp) / "training" / "motion"):
                with patch.dict(os.environ, {
                    "SHAM_LIGHTNING_LOCAL_ONLY": "1",
                    "SHAM_LOCAL_MODEL_DIR": str(Path(tmp) / "empty-assets"),
                }, clear=False):
                    with patch.object(motion_tokenizer, "MotionTokenizer", return_value="fresh-pro-motion"):
                        with patch.object(motion_tokenizer, "MotionTokenizerConfig", return_value="local-config"):
                            with patch("sham_inputs.fetch_dataset", side_effect=AssertionError("shared Kaggle tokenizer lookup attempted")):
                                tok, step = motion_job.load_start()
            self.assertEqual(tok, "fresh-pro-motion")
            self.assertEqual(step, 0)

    def test_collapsed_local_image_tokenizer_fails_without_shared_fallback(self):
        import tokenizer_select
        import sham_vq

        class FakeTokenizer:
            cfg = SimpleNamespace(num_codes=tokenizer_select._EXPECTED["image"])
            quantizer = object()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "image_tokenizer.pt").write_bytes(b"local-v2")
            with patch.dict(os.environ, {"SHAM_LIGHTNING_LOCAL_ONLY": "1"}, clear=False):
                with patch.object(tokenizer_select, "fit_codebook", return_value=None):
                    with patch.object(sham_vq, "live_codes", return_value=0):
                        with patch("sham_inputs.fetch_dataset", side_effect=AssertionError("cross-model fallback attempted")):
                            with self.assertRaisesRegex(RuntimeError, "refusing cross-model fallback"):
                                tokenizer_select.select_pretrained_tokenizer(
                                    "image", search_root=root,
                                    loader=lambda _p: (FakeTokenizer(), 2, []),
                                    measure=None,
                                )

    def test_motion_tokenizer_publication_stops_at_local_assets(self):
        import motion_job
        import motion_tokenizer

        class Stats:
            final_codebook_usage = 128
            codebook_size = 1024
            copy_previous_error = 0.30
            trained_error = 0.20
            beats_copy = True

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            assets = root / "sham-pro-lightning" / "assets"
            work = root / "sham-pro-lightning" / "training" / "motion"
            assets.mkdir(parents=True)
            def save(path, _tokenizer, step):
                Path(path).write_bytes(b"trained-motion-tokenizer")
            with patch.object(motion_job, "WORK", work):
                with patch.object(motion_tokenizer, "save_motion_tokenizer", side_effect=save):
                    with patch.dict(os.environ, {
                        "SHAM_LIGHTNING_LOCAL_ONLY": "1",
                        "SHAM_LOCAL_MODEL_DIR": str(assets),
                    }, clear=False):
                        with patch("sham_inputs.publish_dataset", side_effect=AssertionError("generic hub publisher called")):
                            result = motion_job.publish(SimpleNamespace(cpu=lambda: None), 21, Stats())
            self.assertTrue(str(result).startswith("lightning-local:"))
            self.assertTrue((assets / "motion_tokenizer.pt").is_file())
            self.assertTrue((assets / "motion_tokenizer_progress.json").is_file())


if __name__ == "__main__":
    unittest.main()
