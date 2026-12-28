"""The 4B tools stage on the CPU: float32 where bfloat16 has no hardware, published as bfloat16."""
import os
import tempfile
import unittest

import sham_v2_train as V
import torch


class CpuPrecisionTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def info(self, flags):
        p = os.path.join(self.d, "cpuinfo")
        with open(p, "w") as f:
            f.write("flags : " + flags)
        return p

    def test_float32_only_where_bf16_is_slow_and_ram_fits(self):
        b = torch.bfloat16
        self.assertTrue(V.cpu_float32(b, "cpu", self.info("avx2 avx512f"), 31e9))
        self.assertFalse(V.cpu_float32(b, "cpu", self.info("avx512f avx512_bf16"), 31e9))
        self.assertFalse(V.cpu_float32(b, "cpu", self.info("avx2"), 16e9))
        self.assertFalse(V.cpu_float32(b, "cuda", self.info("avx2"), 31e9))
        self.assertFalse(V.cpu_float32(None, "cpu", self.info("avx2"), 31e9))

    def test_saved_in_bfloat16_and_widened_again(self):
        os.environ["SHAM_V2_DTYPE"] = "bfloat16"
        try:
            model = torch.nn.Linear(4, 4)
            seen = []
            V.save_stage(lambda path, m, step, extra: seen.append(next(m.parameters()).dtype), "x", model, 1, {})
            self.assertEqual(seen, [torch.bfloat16])
            self.assertIs(next(model.parameters()).dtype, torch.float32)
        finally:
            os.environ.pop("SHAM_V2_DTYPE")


if __name__ == "__main__":
    unittest.main()
