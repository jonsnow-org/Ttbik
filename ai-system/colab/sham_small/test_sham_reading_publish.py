import os
import tempfile
import unittest
from pathlib import Path

import self_learn


class ReadingReachesTraining(unittest.TestCase):
    def test_what_was_read_is_published_once_a_batch_is_in(self):
        with tempfile.TemporaryDirectory() as td:
            saved = {k: os.environ.get(k) for k in ("SHAM_SELF_LEARN_DIR", "SHAM_SELF_LEARN_BATCH")}
            os.environ.update(SHAM_SELF_LEARN_DIR=td, SHAM_SELF_LEARN_BATCH="2")
            try:
                text = Path(td, "corpus", "text")
                text.mkdir(parents=True)
                sent = []
                publisher = lambda d: sent.append(1) or True
                Path(text, "a.txt").write_text("a")
                self.assertFalse(self_learn.publish_when_due(publisher))
                Path(text, "b.txt").write_text("b")
                self.assertTrue(self_learn.publish_when_due(publisher))
                self.assertFalse(self_learn.publish_when_due(publisher))          # nothing new since
                self.assertEqual(sent, [1])
            finally:
                for k, v in saved.items():
                    os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


if __name__ == "__main__":
    unittest.main()
