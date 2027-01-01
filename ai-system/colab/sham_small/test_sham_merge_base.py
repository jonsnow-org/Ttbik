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
