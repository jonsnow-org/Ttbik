import unittest, torch
from sham_muon import orthogonalize, ShamMuon, split_params


class MuonTests(unittest.TestCase):
    def test_orthogonalize_pushes_singular_values_to_one(self):
        torch.manual_seed(0)
        for shape in ((64, 32), (32, 64), (48, 48)):
            s = torch.linalg.svdvals(orthogonalize(torch.randn(*shape)))
            self.assertGreater(float(s.min()), 0.3); self.assertLess(float(s.max()), 1.5)

    def test_step_lowers_a_simple_loss_and_state_roundtrips(self):
        torch.manual_seed(0)
        m = torch.nn.Sequential(torch.nn.Linear(16, 16), torch.nn.Tanh(), torch.nn.Linear(16, 4))
        opt = ShamMuon(split_params(m, 0.0), lr=0.02, weight_decay=0.0)
        x, y = torch.randn(64, 16), torch.randn(64, 4)
        first = None
        for _ in range(60):
            loss = torch.nn.functional.mse_loss(m(x), y); first = first if first is not None else float(loss)
            opt.zero_grad(); loss.backward(); opt.step()
        self.assertLess(float(loss), first * 0.7)
        opt2 = ShamMuon(split_params(m, 0.0), lr=0.02, weight_decay=0.0); opt2.load_state_dict(opt.state_dict())

    def test_embeddings_and_biases_stay_with_adamw(self):
        m = torch.nn.ModuleDict({"embed": torch.nn.Embedding(10, 8), "proj": torch.nn.Linear(8, 8)})
        g = split_params(m, 0.1)
        self.assertEqual([len(x["params"]) for x in g], [1, 1, 1])
        self.assertTrue(g[0]["muon"] and not g[1]["muon"])


if __name__ == "__main__":
    unittest.main()
