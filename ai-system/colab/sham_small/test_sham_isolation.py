import gzip
import json
import tempfile
import unittest
from pathlib import Path

import torch

import sham_isolation as I


class Isolation(unittest.TestCase):
    def test_a_batch_that_repeats_the_exam_is_dropped_and_the_rest_stays(self):
        doc = list(range(1000, 1512))
        with tempfile.TemporaryDirectory() as d:
            with gzip.open(Path(d) / "frozen_heldout.json.gz", "wt") as f:
                json.dump({"docs": [doc]}, f)
            frozen = I.fingerprints(d)
        clean = torch.arange(5000, 5512).reshape(2, 256)
        leaked = clean.clone()
        leaked[1, 100:160] = torch.tensor(doc[203:263])                     # 60 exam tokens in the middle of a training row
        groups = I.isolate({"text": ([clean, leaked], 1.0), "dialogue": ([(leaked, leaked)], 0.5)}, frozen, log=lambda *_: None)
        self.assertEqual(len(groups["text"][0]), 1)
        self.assertIs(groups["text"][0][0], clean)
        self.assertEqual(groups["dialogue"][0], [])

    def test_the_real_frozen_files_are_read(self):
        self.assertGreater(I.fingerprints().numel(), 20000)


if __name__ == "__main__":
    unittest.main()
