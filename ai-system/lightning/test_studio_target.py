from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify_studio_target import verify_target


class FakeStudio:
    def __init__(self, name="nova-new-cpu", machine="CPU"):
        self.name = name
        self.machine = machine


class StudioTargetTests(unittest.TestCase):
    def env(self, nova="nova-new-cpu", sham="sham-pro-new-cpu"):
        return patch.dict(os.environ, {
            "NOVA_LIGHTNING_STUDIO": nova,
            "SHAM_PRO_LIGHTNING_STUDIO": sham,
        }, clear=False)

    def test_nova_and_sham_studios_must_be_distinct(self):
        with self.env(nova="same", sham="same"):
            with self.assertRaisesRegex(RuntimeError, "distinct"):
                verify_target("nova", FakeStudio("same"))

    def test_old_studios_are_rejected_even_when_selected(self):
        with self.env(nova="nova-new-cpu", sham="fantastic-bronze-a104f"):
            with self.assertRaisesRegex(RuntimeError, "retired"):
                verify_target("sham-pro", FakeStudio("fantastic-bronze-a104f"))

    def test_current_studio_must_match_model_target(self):
        with self.env():
            with self.assertRaisesRegex(RuntimeError, "deployment path"):
                verify_target("nova", FakeStudio("sham-pro-new-cpu"))

    def test_non_cpu_tier_is_rejected(self):
        with self.env():
            with self.assertRaisesRegex(RuntimeError, "CPU tier"):
                verify_target("nova", FakeStudio(machine="GPU"))

    def test_correct_new_cpu_target_passes(self):
        with self.env():
            self.assertEqual(
                verify_target("nova", FakeStudio()),
                {"model": "nova", "studio": "nova-new-cpu", "machine": "CPU"},
            )

    def test_missing_target_name_fails_closed(self):
        with self.env(nova="", sham="sham-pro-new-cpu"):
            with self.assertRaisesRegex(RuntimeError, "NOVA_LIGHTNING_STUDIO"):
                verify_target("nova", FakeStudio())


if __name__ == "__main__":
    unittest.main(verbosity=2)
