import torch

from qalam.config import tiny_config
from qalam.model import Qalam
from qalam.predict import NextLatent
from qalam.training import joint_loss


def test_the_target_carries_no_gradient_and_documents_are_not_mixed():
    head = NextLatent(8)
    hidden = torch.randn(2, 20, 8, requires_grad=True)
    segments = torch.zeros(2, 20, dtype=torch.long)
    segments[:, 12:] = 1
    head(hidden, segments).backward()
    assert hidden.grad[:, :6].abs().sum() > 0
    assert torch.all(hidden.grad[:, 6:] == 0)                      # the target half and the next document
    assert float(head(torch.randn(1, 4, 8))) == 0.0                # too short: nothing to predict


def test_the_causal_pass_is_read_and_the_model_gains_no_weight():
    torch.manual_seed(0)
    model = Qalam(tiny_config())
    before = sorted(model.state_dict())
    ids = torch.randint(5, model.cfg.vocab_size - 50, (3, 33))
    head = NextLatent(model.cfg.width)
    loss, info = joint_loss(model, ids, tldm_weight=0.15, next_latent=head, cycle_dropout=False)
    loss.backward()
    assert info["next"] > 0
    assert head.predict[0].weight.grad.abs().sum() > 0
    assert sorted(model.state_dict()) == before
    assert not model.final_norm._forward_hooks
