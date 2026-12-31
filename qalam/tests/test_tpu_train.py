"""The TPU path's fixed-shape twins compute what Qalam's own training code computes (train/tpu_train.py). CPU only; no TPU, no network."""
import random
import sys
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))

import tpu_train as T  # noqa: E402
from qalam import Qalam  # noqa: E402
from qalam.config import tiny_config  # noqa: E402
from qalam.predict import NextLatent  # noqa: E402
from qalam.training import joint_loss  # noqa: E402


def _model():
    torch.manual_seed(0)
    return Qalam(tiny_config())


def _batch(cfg, b=3, t=65, docs=True):
    g = torch.Generator().manual_seed(4)
    ids = torch.randint(5, min(cfg.vocab_size, 200), (b, t), generator=g)
    seg = torch.zeros(b, t, dtype=torch.long)
    if docs:
        seg[0, 30:] = 1                                   # two documents in the first row
        seg[2, 50:] = -1                                  # padding at the end of the last row
        ids[2, 50:] = cfg.special_id("PAD")
    lm = torch.ones(b, t, dtype=torch.long)
    lm[1, :10] = 0                                        # a user's words are not trained on
    return ids, seg, lm


def test_dense_moe_equals_the_sparse_moe():
    m = _model()
    m.train()
    x = torch.randn(2, 9, m.cfg.width)
    moe = m.blocks[0].moe
    want = moe(x)
    want_aux = moe.aux
    got = T.dense_moe_forward(moe, x)
    assert torch.allclose(want, got, atol=1e-5)
    assert torch.allclose(want_aux, moe.aux, atol=1e-6)


def test_dense_moe_gradients_equal():
    m = _model()
    m.train()
    x = torch.randn(2, 7, m.cfg.width)
    moe = m.blocks[1].moe
    moe(x).pow(2).sum().backward()
    want = {n: p.grad.clone() for n, p in moe.named_parameters() if p.grad is not None}
    moe.zero_grad()
    T.dense_moe_forward(moe, x).pow(2).sum().backward()
    for n, p in moe.named_parameters():
        if n in want:
            assert torch.allclose(want[n], p.grad, atol=1e-5), n


def test_static_tldm_equals_the_original_at_the_same_split():
    m = _model()
    ids, seg, lm = _batch(m.cfg)
    for seed in range(4):
        g1 = torch.Generator().manual_seed(seed)
        want = m.tldm_loss(ids, block=16, cycles=2, generator=g1, loss_mask=lm, segments=seg)
        g2 = torch.Generator().manual_seed(seed)
        split = int(torch.randint(1, ids.shape[1] - 16 + 1, (1,), generator=g2))      # the original draws its split first, then the ratio and the mask
        got = T.static_tldm_loss(m, ids, split, g2, block=16, cycles=2, loss_mask=lm, segments=seg)
        assert torch.allclose(want, got, atol=1e-5), (seed, float(want), float(got))


def test_static_next_latent_equals_the_original():
    torch.manual_seed(1)
    nl = NextLatent(32)
    h = torch.randn(4, 40, 32)
    seg = torch.zeros(4, 40, dtype=torch.long)
    seg[1, 5:] = 1                                        # first document only 5 tokens: skipped (below MIN_SPAN)
    seg[2, 20:] = 1
    assert torch.allclose(nl(h, seg), T.static_next_latent(nl, h, seg), atol=1e-5)
    assert torch.allclose(nl(h), T.static_next_latent(nl, h), atol=1e-5)
    one = torch.zeros(1, 40, dtype=torch.long)
    assert torch.allclose(nl(h[:1], one), T.static_next_latent(nl, h[:1], one), atol=1e-5)


def test_static_joint_loss_equals_joint_loss():
    m = _model()
    m.train()
    ids, seg, lm = _batch(m.cfg)
    nl = NextLatent(m.cfg.width)
    random.seed(3)
    cyc = random.randint(1, m.cfg.cycles)                 # joint_loss draws its cycles from `random` first
    g1 = torch.Generator().manual_seed(9)
    random.seed(3)
    want, info = joint_loss(m, ids, tldm_weight=0.7, segments=seg, loss_mask=lm, generator=g1, next_latent=nl)
    g2 = torch.Generator().manual_seed(9)
    split = int(torch.randint(1, ids.shape[1] - 16 + 1, (1,), generator=g2))
    got, terms = T.static_joint_loss(m, ids, cyc, split, g2, tldm_weight=0.7, segments=seg, loss_mask=lm, next_latent=nl)
    assert abs(float(terms["causal"]) - info["causal"]) < 1e-5
    assert torch.allclose(want, got, atol=1e-4), (float(want), float(got))


def test_patched_model_trains_the_same_step():
    a, b = _model(), _model()
    T.patch_for_xla(b)
    ids, seg, lm = _batch(a.cfg)
    for m in (a, b):
        m.train()
        g = torch.Generator().manual_seed(5)
        loss, _ = T.static_joint_loss(m, ids, 2, 20, g, segments=seg, loss_mask=lm)
        loss.backward()
    for (n, pa), (_, pb) in zip(a.named_parameters(), b.named_parameters()):
        if pa.grad is not None:
            assert torch.allclose(pa.grad, pb.grad, atol=1e-5), n


def test_splits_fit_the_rows():
    r = random.Random(0)
    for t in (513, 2047):
        for _ in range(30):
            s = T.pick_split(r, t)
            assert 1 <= s <= t - 16


def test_the_private_round_counter_moves_the_window(tmp_path, monkeypatch):
    src, dst = tmp_path / "live", tmp_path / "state"
    src.mkdir()
    (src / "selfimprove_ledger.jsonl").write_text('{"a":1}\n{"a":2}\n', encoding="utf-8")
    monkeypatch.setenv("QALAM_ARTICLES", "100")
    monkeypatch.setattr(T, "AHEAD", 5)
    assert T.prepare_round_counter(src, dst) == 2
    assert len((dst / "selfimprove_ledger.jsonl").read_text(encoding="utf-8").splitlines()) == 7
    import os
    assert os.environ["QALAM_OFFSET"] == str(100 * (1 + 7))


def test_the_round_adopts_a_tpu_copy_only_when_the_held_rows_say_it_is_better(tmp_path, monkeypatch):
    import selfimprove as si

    from qalam.checkpoint import load_checkpoint, save_checkpoint
    from qalam.config import config_hash
    live, other = _model(), _model()
    with torch.no_grad():
        next(other.parameters()).add_(0.01)
    cfg = live.cfg
    state, copy = tmp_path / "state", tmp_path / "copy"
    state.mkdir(), copy.mkdir()
    save_checkpoint(copy / "ckpt.pt", other, 500, parent_sha=None, meta={"config_hash": config_hash(cfg), "tokenizer_sha256": "t"})
    monkeypatch.setattr(si, "STATE", state)
    monkeypatch.setenv("QALAM_TPU_COPY_DIR", str(copy))
    loss = {"live": 2.0, "other": 1.0}
    monkeypatch.setattr(si, "mean_loss", lambda m, held: loss["live" if m is live else "other"])
    domains = {"ar": {"held": None}, "en": {"held": None}}
    loss["other"] = 3.0                                              # worse: refused
    got, step, _ = si.adopt_tpu(live, domains, cfg, 100, None, "t")
    assert got is live and step == 100
    (state / "tpu_seen.json").unlink()
    loss["other"] = 1.0
    got, step, _ = si.adopt_tpu(live, domains, cfg, 100, None, "t")
    assert got is not live and step == 500 and load_checkpoint(state / "ckpt.pt")[1]["step"] == 500
    assert si.adopt_tpu(live, domains, cfg, 100, None, "t")[0] is live          # measured once


def test_the_gpu_loop_trains_and_writes_a_copy(tmp_path):
    import time

    from qalam.checkpoint import save_checkpoint
    from qalam.config import config_hash
    model = _model()
    cfg = model.cfg
    save_checkpoint(tmp_path / "ckpt.pt", model, 10, parent_sha=None, meta={"config_hash": config_hash(cfg)})
    g = torch.Generator().manual_seed(1)
    rows = {"ids": torch.randint(5, 200, (8, 65), generator=g), "segments": torch.zeros(8, 65, dtype=torch.long), "loss_mask": torch.ones(8, 65, dtype=torch.long)}
    import selfimprove as si
    torch.save({d: {"train": rows} for d in [*si.MIX, "long"]}, tmp_path / "domains.pt")
    T.train_gpu({"device": "cpu", "domains": str(tmp_path / "domains.pt"), "ckpt": str(tmp_path / "ckpt.pt"), "out": str(tmp_path / "trained.pt"), "start_step": 10,
                 "lr": 1e-4, "long_every": 0, "next_latent": True, "t_end": time.time() + 60, "max_steps": 2})
    blob = torch.load(tmp_path / "trained.pt", weights_only=False)
    assert blob["steps"] == 2 and any(not torch.equal(v, model.state_dict()[k]) for k, v in blob["state"].items())
