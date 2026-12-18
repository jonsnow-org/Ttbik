"""llama_native: the cache key is stable for one CPU and a copy built for another CPU (or none at all) is never used."""
import tempfile, unittest
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
import llama_native  # noqa: E402


class T(unittest.TestCase):
    def test_sig_stable(self):
        self.assertEqual(llama_native.sig(), llama_native.sig())
        self.assertEqual(len(llama_native.sig()), 16)

    def test_not_usable_without_copy_or_with_other_cpu(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(llama_native.usable(d))
            (Path(d) / "SIG").write_text("0000000000000000")
            self.assertFalse(llama_native.usable(d))


if __name__ == "__main__":
    unittest.main()
