import tempfile
import unittest
from pathlib import Path
from unittest import mock

import sham_media_shards as shards


class Factory(unittest.TestCase):
    def test_an_empty_batch_is_passed_over(self):
        with tempfile.TemporaryDirectory() as td:
            empty, full = Path(td, "empty"), Path(td, "full")
            empty.mkdir()
            full.mkdir()
            Path(empty, "manifest.jsonl").write_text("")
            Path(full, "manifest.jsonl").write_text('{"x":1}\n')
            seen = []
            with mock.patch.object(shards, "list_batches", return_value=["empty", "full"]), \
                    mock.patch("sham_inputs.fetch_dataset", lambda name: seen.append(name) or Path(td, name)), \
                    mock.patch.object(shards, "merge_manifests", lambda roots, out: Path(out).write_text("\n".join(r.name for r in roots)) and len(roots)), \
                    mock.patch.object(shards, "merge_manifest_files", lambda files, out: 1):
                self.assertIsNotNone(shards.with_factory("image", None, td, k=1, seed=20261012))
            self.assertIn("full", seen)


if __name__ == "__main__":
    unittest.main()
