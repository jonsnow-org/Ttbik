"""Sham 1's media editor runs for real, and every tool its agent is shown has training cases."""
import random
import shutil
import subprocess

import pytest

import sham_media_edit
import sham_one_agent
import sham_tools_data as D


def test_a_picture_is_really_edited(tmp_path):
    pytest.importorskip("PIL")
    (tmp_path / "a.ppm").write_text("P3\n2 1\n255\n255 0 0 0 255 0\n")
    cmd = sham_media_edit.command("image_edit", {"path": "a.ppm", "ops": [{"op": "resize", "width": 8}], "out": "b.png"})
    done = subprocess.run(["bash", "-c", cmd], cwd=tmp_path, capture_output=True, text=True)
    assert done.returncode == 0 and "8x4" in done.stdout and (tmp_path / "b.png").exists()


def test_paths_outside_the_workspace_are_refused():
    for bad in ("/etc/passwd", "../x.png", "-rf"):
        with pytest.raises(ValueError):
            sham_media_edit.command("image_edit", {"path": bad, "ops": [{"op": "flip"}]})


def test_every_tool_the_agent_is_shown_is_trained():
    rng, seen = random.Random(0), set()
    for _ in range(8000):
        seen.update(step[0] for step in D.any_spec(rng)[1])
    assert set(sham_one_agent.CORE_TOOLS) - seen == set()
