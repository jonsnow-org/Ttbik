"""The vocabulary head runs only on the LAST position when generation asks for it (last_only): same next-token logits, a fraction of the time and memory on long prompts
(live 2026-12-07: Sham Pro's 152k-token vocabulary made every long agent prompt cost seconds and gigabytes)."""
import unittest

import torch

from model import ShamSmall, ShamSmallConfig, last_only_kwargs


class LastOnly(unittest.TestCase):
    def test_same_next_token_logits_one_position(self):
        torch.manual_seed(0)
        cfg = ShamSmallConfig(vocab_size=2000, d_model=64, n_layers=2, n_heads=4, n_kv_heads=2, mlp_hidden=128, max_seq_len=256)
        m = ShamSmall(cfg).eval()
        ids = torch.randint(0, 2000, (2, 120))
        with torch.no_grad():
            full, _, _ = m(ids, use_cache=True)
            one, _, past = m(ids, use_cache=True, last_only=True)
        self.assertEqual(tuple(one.shape), (2, 1, 2000))
        self.assertTrue(torch.allclose(full[:, -1:], one, atol=1e-4))
        self.assertEqual(past[0][0].shape[2], 120)           # the cache still holds every prompt position

    def test_default_is_unchanged(self):
        cfg = ShamSmallConfig(vocab_size=500, d_model=32, n_layers=1, n_heads=2, n_kv_heads=1, mlp_hidden=64, max_seq_len=64)
        m = ShamSmall(cfg).eval()
        with torch.no_grad():
            logits, _ = m(torch.randint(0, 500, (1, 10)))
        self.assertEqual(tuple(logits.shape), (1, 10, 500))

    def test_helper_only_for_shamsmall(self):
        cfg = ShamSmallConfig(vocab_size=500, d_model=32, n_layers=1, n_heads=2, n_kv_heads=1, mlp_hidden=64, max_seq_len=64)
        self.assertEqual(last_only_kwargs(ShamSmall(cfg)), {"last_only": True})
        self.assertEqual(last_only_kwargs(object()), {})


if __name__ == "__main__":
    unittest.main()
