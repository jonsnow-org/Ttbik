"""Regression tests for the generated Kaggle kernel preamble; no network or model weights."""
from __future__ import annotations

import base64
import unittest

from scripts.evolve.kernel_config import render_kernel


class RenderKernelTests(unittest.TestCase):
    def config(self, model: str, lineage: str, dry_run: bool) -> dict:
        return {
            "model": model,
            "lineage": lineage,
            "seed": "Qwen/Qwen3-1.7B",
            "donors": ["Qwen/Qwen3-1.7B-Base"],
            "dry_run": dry_run,
            "layer_stride": 4,
            "max_len": 128,
            "alphas": [0.02, 0.05, 0.1],
            "max_components": 6,
            "hours": 7.0,
            "max_cycles": 1,
        }

    def test_sham_pro_true_is_emitted_as_python_true_and_bundle_round_trips(self):
        config = self.config("sham_pro", "sham-v2-live", True)
        bundle = b"sham-pro bundle\\x00\\xff"
        script = render_kernel(config, bundle, "RUN_BODY = True\\n")
        self.assertIn("'dry_run': True", script)
        ns = {}
        exec(compile(script, "test-kernel.py", "exec"), ns)
        self.assertIs(ns["CFG"]["dry_run"], True)
        self.assertEqual(base64.b64decode(ns["BUNDLE"]), bundle)

    def test_false_is_emitted_as_python_false(self):
        config = self.config("nova", "nova-9b-live", False)
        script = render_kernel(config, b"", "RUN_BODY = False\\n")
        self.assertIn("'dry_run': False", script)
        ns = {}
        exec(compile(script, "test-kernel.py", "exec"), ns)
        self.assertIs(ns["CFG"]["dry_run"], False)

    def test_prevents_model_lineage_cross_wiring(self):
        config = self.config("sham_pro", "nova-9b-live", True)
        with self.assertRaisesRegex(ValueError, "lineage"):
            render_kernel(config, b"", "")

    def test_requires_real_boolean(self):
        config = self.config("sham_pro", "sham-v2-live", True)
        config["dry_run"] = "true"
        with self.assertRaisesRegex(TypeError, "Python bool"):
            render_kernel(config, b"", "")


if __name__ == "__main__":
    unittest.main()
