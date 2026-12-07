"""Dynamic INT8 for the Sham Pro body keeps the identity gate working: a gated adapter is re-pointed at the quantized base."""
import sys
import unittest
from pathlib import Path

import torch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "colab" / "sham_small")]

from model import ShamSmall, ShamSmallConfig  # noqa: E402
import sham_tldm_serve as S  # noqa: E402


class Int8Body(unittest.TestCase):
    def test_quantize_keeps_function_close_and_identity_gate_working(self):
        torch.manual_seed(0)
        cfg = ShamSmallConfig(vocab_size=500, d_model=128, n_layers=2, n_heads=4, n_kv_heads=2, mlp_hidden=256, max_seq_len=128)
        body = ShamSmall(cfg).eval()
        body.enable_adapters(8, 16.0)
        for m in body.modules():
            if hasattr(m, "adapter_up"):
                torch.nn.init.normal_(m.adapter_up, std=0.02)
        S.gate_identity(body)
        ids = torch.randint(0, 500, (1, 20))
        with torch.no_grad():
            ref, _ = body(ids)
        n = S.quantize_body_int8(body)
        self.assertGreater(n, 10)
        with torch.no_grad():
            q, _ = body(ids)
            S.identity_on(body, True)
            qi, _ = body(ids)                    # an identity turn: adapter + quantized base
            S.identity_on(body, False)
        cos = torch.nn.functional.cosine_similarity(ref.flatten(), q.flatten(), dim=0)
        self.assertGreater(float(cos), 0.98)
        self.assertEqual(tuple(qi.shape), tuple(ref.shape))
        self.assertFalse(torch.equal(q, qi))     # the adapter really attaches
        # no gated adapter keeps the old fp32 projection alive
        for _, _, child in body._identity_gate:
            self.assertTrue(callable(getattr(child.base, "weight", None)))   # a quantized Linear exposes weight() as a method


if __name__ == "__main__":
    unittest.main()
