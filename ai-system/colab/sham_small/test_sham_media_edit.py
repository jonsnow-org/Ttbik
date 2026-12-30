"""Sham 1's media editor runs for real, and every tool its agent is shown has training cases."""
import importlib.util
import random
import subprocess
import tempfile
import unittest
from pathlib import Path

import sham_media_edit
import sham_one_agent
import sham_tools_data as D


class MediaEditTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec("PIL"), "pillow is not installed here")
    def test_a_picture_is_really_edited(self):
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "a.ppm").write_text("P3\n2 1\n255\n255 0 0 0 255 0\n")
            cmd = sham_media_edit.command("image_edit", {"path": "a.ppm", "ops": [{"op": "resize", "width": 8}], "out": "b.png"})
            done = subprocess.run(["bash", "-c", cmd], cwd=td, capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn("8x4", done.stdout)

    def test_paths_outside_the_workspace_are_refused(self):
        for bad in ("/etc/passwd", "../x.png", "-rf"):
            with self.assertRaises(ValueError):
                sham_media_edit.command("image_edit", {"path": bad, "ops": [{"op": "flip"}]})

    def test_every_tool_the_agent_is_shown_is_trained(self):
        rng, seen = random.Random(0), set()
        for _ in range(8000):
            seen.update(step[0] for step in D.any_spec(rng)[1])
        self.assertEqual(set(sham_one_agent.CORE_TOOLS) - seen, set())
