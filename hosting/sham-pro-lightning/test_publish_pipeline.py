#!/usr/bin/env python3
"""Static safety contract for the resumable Sham Pro Lightning pipeline."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = (ROOT / "hosting/sham-pro-lightning/publish_full_pro.sh").read_text(encoding="utf-8")


class ShamProPipelineContractTests(unittest.TestCase):
    def test_all_seven_real_stages_run_in_order(self):
        markers = (
            'prepare_assets.sh',
            'python -u "$ROOT/ai-system/lightning/tokenizer_job.py"',
            'from sham_v2_media_job import run',
            'train_tldm_local.sh',
            'python -u "$ROOT/ai-system/lightning/motion_job.py"',
            'train_motion_rows_local.sh',
            'deploy_inside_studio.sh',
        )
        positions = [SCRIPT.index(marker) for marker in markers]
        self.assertEqual(positions, sorted(positions), "Sham Pro stages must not skip or reorder codec/media/T-LDM/video gates")

    def test_v2_media_provenance_is_mandatory(self):
        for marker in (
            "media_stage_report.json",
            "body_sha256",
            "image_tokenizer_sha256",
            "audio_tokenizer_sha256",
            "gate",
            "sham2_heads_body_sha256.txt",
        ):
            self.assertIn(marker, SCRIPT)

    def test_modal_codecs_need_real_training_progress_and_minimum_sizes(self):
        self.assertIn('("image", 100_000_000)', SCRIPT)
        self.assertIn('("audio", 20_000_000)', SCRIPT)
        self.assertIn('samples_consumed', SCRIPT)
        self.assertIn('SHAM_FACTORY_DIR="$TRAIN/tokenizers"', SCRIPT)
        self.assertNotIn('export SHAM_FACTORY_DIR="$TRAIN/tokenizers"', SCRIPT)

    def test_old_model_and_training_paths_are_not_reused(self):
        self.assertIn('SHAM_LIGHTNING_LOCAL_ONLY=1', SCRIPT)
        self.assertIn('SHAM_TLDM_LOCAL_ONLY=1', SCRIPT)
        self.assertIn('SHAM_PRO_REQUIRE_FULL=1', SCRIPT)
        self.assertIn('unset MODELSCOPE_API_TOKEN MODELSCOPE_TOKEN MODELSCOPE_AI_TOKEN', SCRIPT)
        self.assertNotIn('~/sham_factory', SCRIPT)
        self.assertNotIn('~/sham/', SCRIPT)
        self.assertNotIn('sham-merged-checkpoint', SCRIPT)


if __name__ == "__main__":
    unittest.main(verbosity=2)
