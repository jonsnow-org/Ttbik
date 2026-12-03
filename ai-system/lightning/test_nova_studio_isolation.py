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
    def check_with(self, nova_name: str, sham_name: str = "fantastic-bronze-a104f") -> None:
        values = {
            "NOVA_LIGHTNING_STUDIO": nova_name,
            "SHAM_PRO_LIGHTNING_STUDIO": sham_name,
            "NOVA_LIGHTNING_TEAMSPACE": "document-intelligence-upgrade-project",
        }
        with patch.dict(os.environ, values, clear=False):
            importlib.reload(nova_deploy)
            nova_deploy.validate_studio_isolation()

    def test_missing_nova_studio_fails_closed(self):
        with self.assertRaisesRegex(RuntimeError, "NOVA_LIGHTNING_STUDIO is not configured"):
            self.check_with("")

    def test_sham_pro_studio_is_rejected_for_nova(self):
        with self.assertRaisesRegex(RuntimeError, "cannot share Lightning Studio"):
            self.check_with("fantastic-bronze-a104f")

    def test_distinct_existing_nova_studio_is_allowed(self):
        self.check_with("nova-dedicated-cpu")

if __name__ == "__main__":
    unittest.main()
