import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "notebooks"))
sys.path.insert(0, str(ROOT / "train"))
import mix_data  # noqa: E402
from qalam.data import Record, admit  # noqa: E402


class Mix(unittest.TestCase):
    def test_registry_weights_and_licenses(self):
        mix = mix_data.load_mix()
        self.assertAlmostEqual(sum(s["weight"] for s in mix["sources"]), 1.0, places=6)
        cats = {s["category"] for s in mix["sources"]}
        self.assertEqual(cats, {"arabic_web", "arabic_books_news_dialogue", "english_web", "code", "math", "instructions_tool_use"})
        for s in mix["sources"]:
            self.assertTrue(s["license"] and "verify" not in s["license"])

    def test_text_from_messages(self):
        src = {"fields": ["prompt"], "messages": "messages"}
        row = {"prompt": "hi", "messages": [{"role": "user", "content": "سؤال"}, {"role": "assistant", "content": "جواب"}]}
        self.assertEqual(mix_data._text_of(row, src), "سؤال\n\nجواب")

    def test_records_are_admitted_with_license(self):
        src = {"dataset": "d", "config": "c", "split": "train", "fields": ["text"], "license": "MIT", "domain": "ar"}
        recs = mix_data._records(src, [{"text": "نص " * 40}, {"text": "قصير"}], 100, Record)
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0].source, "d:c:train#100")
        self.assertEqual(recs[0].license, "MIT")
        self.assertTrue(admit(recs[0])[0])

    def test_round_index_counts_ledger(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            self.assertEqual(mix_data.round_index(p), 0)
            (p / "selfimprove_ledger.jsonl").write_text('{"a":1}\n{"a":2}\n', encoding="utf-8")
            self.assertEqual(mix_data.round_index(p), 2)


if __name__ == "__main__":
    unittest.main()
