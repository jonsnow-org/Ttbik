#!/usr/bin/env python3
"""Static regression guard for Nova's direct Lightning-only runtime."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
APP = (ROOT / "ai-system/modelscope-coder/app.py").read_text(encoding="utf-8")
START = (ROOT / "hosting/lightning-nova/start_nova.sh").read_text(encoding="utf-8")


class NovaLightningNoModelScopeFallbackTests(unittest.TestCase):
    def test_missing_local_body_fails_before_modelscope_import(self):
        body = APP[APP.index("def _download_model()"):APP.index("def _wait_health")]
        gate = body.index('if os.environ.get("NOVA_LIGHTNING_REQUIRE_AUTH", "").strip() == "1":')
        import_at = body.index("from modelscope import snapshot_download")
        self.assertLess(gate, import_at)
        self.assertIn("refusing any ModelScope download or legacy model fallback", body)

    def test_missing_local_vision_fails_before_modelscope_import(self):
        body = APP[APP.index("def _download_mmproj()"):APP.index("def _template_args")]
        gate = body.index('if os.environ.get("NOVA_LIGHTNING_REQUIRE_AUTH", "").strip() == "1":')
        import_at = body.index("from modelscope import snapshot_download")
        self.assertLess(gate, import_at)
        self.assertIn("refusing a ModelScope vision fallback", body)

    def test_direct_launcher_pins_local_hf_assets_and_auth(self):
        self.assertIn("CODER_MODEL_PATH=", START)
        self.assertIn("CODER_MMPROJ_PATH=", START)
        self.assertIn('NOVA_LIGHTNING_REQUIRE_AUTH="1"', START)
        self.assertIn("hf_hub_download", START)
        self.assertIn("unset MODELSCOPE_API_TOKEN MODELSCOPE_TOKEN", START)


if __name__ == "__main__":
    unittest.main(verbosity=2)
