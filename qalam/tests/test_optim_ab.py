import sys
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))
import optim_ab  # noqa: E402


def test_cautious_decay_shrinks_only_where_the_gradient_agrees():
    p = torch.nn.Parameter(torch.tensor([[1.0, 1.0, -1.0]]))
    p.grad = torch.tensor([[2.0, -2.0, -2.0]])
    optim_ab.cautious_decay([p], lr=0.1, wd=0.5)
    assert torch.allclose(p.detach(), torch.tensor([[0.95, 1.0, -0.95]]))
