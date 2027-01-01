import tempfile
import unittest
from pathlib import Path

from sham_cpu_precision import cpu_bf16


class Precision(unittest.TestCase):
    def test_only_a_processor_that_has_it_uses_it(self):
        with tempfile.TemporaryDirectory() as td:
            with_it, without = Path(td, "a"), Path(td, "b")
            with_it.write_text("flags : fpu avx2 avx512_bf16")
            without.write_text("flags : fpu avx2 avx512f")
            self.assertTrue(cpu_bf16(str(with_it)))
            self.assertFalse(cpu_bf16(str(without)))
            self.assertFalse(cpu_bf16(str(Path(td, "missing"))))


if __name__ == "__main__":
    unittest.main()
