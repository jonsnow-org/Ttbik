"""The CPU merge job builds on the SERVED line (2027-01-01): it had been merging onto a retired lineage."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import sham_ci_merge


def folder(root: Path, name: str, ckpt: str) -> Path:
    d = root / name
    d.mkdir()
    (d / ckpt).write_bytes(b"x")
    (d / "sham_small_tokenizer.json").write_text("{}")
    return d


class Base(unittest.TestCase):
    def test_the_served_line_is_the_base_and_the_old_lineage_only_a_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            have = {"sham-multimodal-checkpoint": folder(root, "mm", "final_multimodal.pt"), "sham-one-checkpoint": folder(root, "one", "final_merged.pt")}
            with mock.patch.object(sham_ci_merge, "_step_of", return_value=7):
                ckpt, _, label, progress = sham_ci_merge.pick_base(have.get)
                self.assertEqual((label, progress["base"], ckpt.name), ("sham-one-checkpoint", "sham-one-checkpoint", "final_merged.pt"))
                del have["sham-one-checkpoint"]
                self.assertEqual(sham_ci_merge.pick_base(have.get)[2], "sham-multimodal-checkpoint")


if __name__ == "__main__":
    unittest.main()


class NewerCopy(unittest.TestCase):
    def test_ours_replaces_a_newer_copy_only_when_no_skill_is_worse(self):
        with tempfile.TemporaryDirectory() as td:
            root = folder(Path(td), "own", "final_merged.pt")
            theirs = {"text": 4.2, "chat": 3.2}
            with mock.patch("checkpoint.load_checkpoint", return_value=("m", 1, None)):
                ok, _ = sham_ci_merge.no_worse_than_current(root, lambda m: theirs, {"text": 4.1, "chat": 3.2}, 0.002)
                bad, said = sham_ci_merge.no_worse_than_current(root, lambda m: theirs, {"text": 4.1, "chat": 3.4}, 0.002)
            self.assertTrue(ok)
            self.assertFalse(bad)
            self.assertIn("chat 3.200→3.400", said)
            self.assertFalse(sham_ci_merge.no_worse_than_current(None, lambda m: theirs, theirs, 0.002)[0])
