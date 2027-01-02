import tempfile
import unittest
from pathlib import Path

import sham_bank
import sham_one_line as L


class BankTrains(unittest.TestCase):
    def test_the_banks_own_passages_are_read_for_training_and_differ_by_session(self):
        words = "المعرفة تنتقل من القراءة إلى التدريب كي يبقى النموذج محدثا وهذه جملة طويلة من بنك المعرفة المركزي ".split()
        docs = [("t", " ".join(f"{words[(i * 7 + k) % len(words)]}" for k in range(60)) + f" رقم الوثيقة {i} " + " ".join(words)) for i in range(30)]
        with tempfile.TemporaryDirectory() as d:
            sham_bank.build(docs, Path(d), log=lambda *_: None)
            a = L.bank_texts(1, 3000, folder=d, log=lambda *_: None)
            b = L.bank_texts(2, 3000, folder=d, log=lambda *_: None)
            self.assertTrue(a and b and a != b)
            self.assertTrue(all("بنك" in x or "المعرفة" in x for x in a))


if __name__ == "__main__":
    unittest.main()
