import json
import tempfile
import unittest
from pathlib import Path

import pool_to_text as P


class PoolToText(unittest.TestCase):
    def test_rules(self):
        d = Path(tempfile.mkdtemp())
        rows = [
            {"prompt": "a?", "target": "A", "metadata": {"verification_status": "passed", "reviewed": True}},
            {"prompt": "b?", "target": "B", "metadata": {"verification_status": "passed", "reviewed": False}},
            {"prompt": "c?", "target": "C", "metadata": {"verification_status": "failed", "reviewed": True}},
            {"prompt": "a?", "target": "dup", "metadata": {"verification_status": "passed", "reviewed": True}},
        ]
        (d / "p.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\nnot json\n", encoding="utf-8")
        o = P.convert(d, d / "o1", "owner")
        self.assertEqual((o["written"], o["duplicates"]), (1, 1))
        v = P.convert(d, d / "o2", "verified")
        self.assertEqual(v["written"], 2)
        self.assertEqual(P.convert(d, d / "o3", "verified", {"b?"})["written"], 1)


if __name__ == "__main__":
    unittest.main()
