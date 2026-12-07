"""The body's own rank-8 adapters are folded into its weights so a rank-16 identity LoRA can be attached (live 2026-12-07: 'shape (16, 2048) vs body (8, 2048)').
The function must not change: fold + fresh zero-up adapters = the same logits."""
import sys
import unittest
from pathlib import Path

import torch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "colab" / "sham_small")]

from model import ShamSmall, ShamSmallConfig  # noqa: E402
import sham_tldm_serve as S  # noqa: E402


class FoldAdapters(unittest.TestCase):
    def test_fold_keeps_function_and_changes_rank(self):
        torch.manual_seed(0)
        cfg = ShamSmallConfig(vocab_size=320, d_model=64, n_layers=2, n_heads=4, n_kv_heads=2, mlp_hidden=128, max_seq_len=64)
        body = ShamSmall(cfg)
        body.enable_adapters(8, 16.0)
        for m in body.modules():
            if hasattr(m, "adapter_up"):
                torch.nn.init.normal_(m.adapter_up, std=0.05)
        ids = torch.randint(0, 320, (1, 16))
        with torch.no_grad():
            before = body(ids)[0]
        self.assertGreater(S._fold_adapters(body), 0)
        body.enable_adapters(16, 16.0)
        with torch.no_grad():
            after = body(ids)[0]
        self.assertLess(float((before - after).abs().max()), 1e-4)
        self.assertEqual({m.rank for m in body.modules() if hasattr(m, "adapter_down")}, {16})


if __name__ == "__main__":
    unittest.main()
