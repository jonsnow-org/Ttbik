"""Answer writer trainer: rows, a fixed held-out split, scoring, and a session that resumes."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent.parent / "colab" / "sham_small"))
import train_answer_writer as T  # noqa: E402

TINY = dict(d=32, layers=1, latents=4, think_steps=2, block=8, writer_layers=1, heads=4, bitnet=True, in_len=16)


class AnswerWriterTest(unittest.TestCase):
    def test_rows_and_split(self):
        encode = lambda s: [1 + ord(c) % 200 for c in s]
        pairs = [(f"q{i}", "a") for i in range(400)] + [("too long answer", "x" * 40), ("q1", "other")]
        with mock.patch.dict(T.CFG, TINY):
            train, held = T.rows_of(pairs, encode, T.CFG)
        self.assertEqual(len(train) + len(held), 400)
        self.assertTrue(held)
        self.assertEqual(held, T.rows_of(pairs, encode, dict(TINY))[1])

    def test_score(self):
        rows = [([1], [5, 6]), ([2], [7])]
        self.assertEqual(T.score([[5, 6], [8]], rows), {"cases": 2, "exact": 0.5, "overlap": 0.5})

    def test_a_session_measures_and_resumes(self):
        from text_tokenizer import train_text_tokenizer
        with tempfile.TemporaryDirectory() as td:
            corpus = Path(td) / "c.txt"
            corpus.write_text("سؤال جواب what is one two three 1 2 3 " * 50, encoding="utf-8")
            tok = train_text_tokenizer([str(corpus)], vocab_size=600)
            tok_path = Path(td) / "tok.json"
            tok._tokenizer.save(str(tok_path))
            pairs = [(f"what is {i} {j}", "one two") for i in range(20) for j in range(10)]
            with mock.patch.dict(T.CFG, TINY), mock.patch.object(T, "gather_pairs", lambda *a, **k: pairs):
                first = T.main(["--tokenizer", str(tok_path), "--out", str(Path(td) / "o"), "--hours", "0.0005"])
                second = T.main(["--tokenizer", str(tok_path), "--out", str(Path(td) / "o"), "--hours", "0.0005"])
            self.assertGreater(first["step"], 0)
            self.assertGreater(second["step"], first["step"])
            self.assertEqual(len(json.loads((Path(td) / "o" / "history.json").read_text())), 2)


if __name__ == "__main__":
    unittest.main()
