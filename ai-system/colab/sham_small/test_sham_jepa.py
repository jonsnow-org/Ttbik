import unittest

import torch

import sham_jepa_ab as AB
from model import ShamSmall, ShamSmallConfig
from sham_jepa import NextLatent


class JepaTest(unittest.TestCase):
    def test_the_target_carries_no_gradient_and_collapse_costs(self):
        head = NextLatent(8)
        hidden = torch.randn(3, 6, 8, requires_grad=True)
        head(hidden).backward()
        self.assertTrue(torch.all(hidden.grad[:, 3:] == 0))
        self.assertTrue(hidden.grad[:, :3].abs().sum() > 0)
        flat = torch.ones(3, 6, 8)
        self.assertGreater(float(head(flat, floor=1.0)), float(head(flat, floor=0.0)))

    def test_two_copies_train_on_the_same_windows_and_the_line_is_untouched(self):
        torch.manual_seed(0)
        line = ShamSmall(ShamSmallConfig(vocab_size=64, d_model=32, n_layers=1, n_heads=4, n_kv_heads=2, mlp_hidden=64, max_seq_len=64))
        before = {k: v.clone() for k, v in line.state_dict().items()}
        windows = torch.randint(0, 64, (32, 16))
        sets = {"final": {"kind": "fixed", "windows": windows[:8]}}
        same = AB.compare(line, windows, sets, steps=3, weight=0.0, log=lambda *_: None)
        self.assertEqual(same["sets"]["final"]["control"], same["sets"]["final"]["trial"])
        other = AB.compare(line, windows, sets, steps=3, weight=0.5, log=lambda *_: None)
        self.assertEqual(other["steps"], [3, 3])
        self.assertTrue(all(torch.equal(before[k], v) for k, v in line.state_dict().items()))


if __name__ == "__main__":
    unittest.main()
