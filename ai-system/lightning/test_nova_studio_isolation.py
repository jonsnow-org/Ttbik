from __future__ import annotations

import importlib
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nova_deploy  # noqa: E402


class NovaStudioIsolationTests(unittest.TestCase):
    def check_with(self, nova_name: str, sham_name: str):
        values = {
            "NOVA_LIGHTNING_STUDIO": nova_name,
            "SHAM_PRO_LIGHTNING_STUDIO": sham_name,
            "NOVA_LIGHTNING_TEAMSPACE": "document-intelligence-upgrade-project",
        }
        with patch.dict(os.environ, values, clear=False):
            importlib.reload(nova_deploy)
            nova_deploy.validate_studio_isolation()

    def test_both_new_studio_names_are_required(self):
        with patch.dict(os.environ, {
            "NOVA_LIGHTNING_STUDIO": "nova-new-cpu",
            "SHAM_PRO_LIGHTNING_STUDIO": "",
        }, clear=False):
            importlib.reload(nova_deploy)
            with self.assertRaisesRegex(RuntimeError, "SHAM_PRO_LIGHTNING_STUDIO is not configured"):
                nova_deploy.validate_studio_isolation()

    def test_old_sham1_training_studio_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "retired Lightning training Studio"):
            self.check_with("nova-new-cpu", "fantastic-bronze-a104f")

    def test_old_nova_training_studio_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "retired Lightning training Studio"):
            self.check_with("nova-small-training", "sham-pro-new-cpu")

    def test_same_studio_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "cannot share Lightning Studio"):
            self.check_with("nova-new-cpu", "nova-new-cpu")

    def test_distinct_new_studios_are_allowed(self):
        self.check_with("nova-new-cpu", "sham-pro-new-cpu")


if __name__ == "__main__":
    unittest.main()
