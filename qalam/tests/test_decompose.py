"""Qalam's own take-apart / measure / repair / merge path (qalam/src/qalam/decompose.py): the weight arithmetic is exact and reversible, a helpful component is merged, a harmful one is repaired away."""
import copy
import random

import torch

from qalam import Qalam
from qalam.config import tiny_config
from qalam.data import pack
from qalam.decompose import Blender, Policy, components, decompose_round, live_check, merge, paired, parse_key, rollback, row_losses
from qalam.lora import weights_hash
from qalam.training import joint_loss


def rows(cfg, seed, n_docs=24, length=40, vocab_lo=0, vocab_hi=24):
    rng = random.Random(seed)
    docs = [[rng.randrange(vocab_lo, vocab_hi) for _ in range(length)] for _ in range(n_docs)]
    return pack(cfg, docs, 32)


def trained_copy(model, data, steps=40, lr=3e-3):
    cand = copy.deepcopy(model)
    opt = torch.optim.AdamW(cand.parameters(), lr=lr)
    cand.train()
    for i in range(steps):
        idx = torch.randint(0, data["ids"].shape[0], (4,))
        opt.zero_grad()
        loss, _ = joint_loss(cand, data["ids"][idx], tldm_weight=0.0, segments=data["segments"][idx], loss_mask=data["loss_mask"][idx] * (data["segments"][idx] >= 0))
        loss.backward()
        opt.step()
    return cand


def setup(seed=0):
    torch.manual_seed(seed)
    cfg = tiny_config()
    live = Qalam(cfg)
    train = rows(cfg, 1)
    cand = trained_copy(live, train)
    slices = {n: rows(cfg, 10 + i) for i, n in enumerate(("scan", "confirm", "final", "guard_a"))}
    return cfg, live, cand, slices


def test_every_parameter_belongs_to_exactly_one_component():
    live = Qalam(tiny_config())
    comps = components(live)
    seen = [n for names in comps.values() for n in names]
    assert sorted(seen) == sorted(n for n, _ in live.named_parameters()) and len(seen) == len(set(seen))
    fams = {f for (_, f) in comps}
    assert {"attn", "experts", "shared", "router", "norm", "tldm", "embed"} <= fams


def test_blend_then_restore_is_exact_and_alpha_one_equals_the_candidate_component():
    cfg, live, cand, _ = setup()
    before = weights_hash(live)
    bl = Blender(live, cand.state_dict())
    bl.blend({(0, "attn"): 0.5, (1, "experts"): 1.0})
    assert weights_hash(live) != before
    p_live, p_cand = dict(live.named_parameters()), dict(cand.named_parameters())
    for n in components(live)[(1, "experts")]:
        assert torch.allclose(p_live[n], p_cand[n])                       # alpha 1.0: exactly the candidate's component
    bl.restore()
    assert weights_hash(live) == before                                    # bit for bit


def test_a_round_on_a_copy_that_learned_the_data_finds_components_and_merges_then_rolls_back_exactly():
    cfg, live, cand, slices = setup()
    guards = ["guard_a"]
    rnd, bl = decompose_round(live, cand.state_dict(), slices, guards, Policy(alphas=(0.25, 0.5, 1.0)), candidate="test copy")
    assert rnd.scan and rnd.decision in ("candidate", "no-change")
    if rnd.decision == "candidate":
        assert rnd.spec and rnd.final["verdict"] == "BETTER"
        before = weights_hash(live)
        new_hash, snap = merge(live, bl, rnd)
        assert new_hash != before
        ok, res = live_check(live, snap, slices["final"])
        assert isinstance(ok, bool) and res["windows"] > 1
        assert rollback(live, snap) == before                              # the replaced weights come back bit for bit


def test_a_component_that_hurts_a_guard_is_repaired_away():
    cfg, live, cand, slices = setup(3)
    import qalam.decompose as D
    comps = components(live)
    helpful, harmful = (0, "attn"), (1, "attn")
    base_params = {n: p.detach().clone() for n, p in live.named_parameters()}

    def blended(model, key):
        ps = dict(model.named_parameters())
        return any(not torch.equal(ps[n], base_params[n]) for n in comps[key])

    def fake_losses(model, data, batch=8, cycles=None):
        n = data["ids"].shape[0]
        guard = data is slices["guard_a"]
        loss = 2.0 + (0.4 if (guard and blended(model, harmful)) else 0.0) - (0.0 if guard else 0.3 * (blended(model, helpful) + blended(model, harmful)))
        return [loss + 0.0001 * (i % 3) for i in range(n)]

    real = D.row_losses
    D.row_losses = fake_losses
    try:
        rnd, _ = D.decompose_round(live, cand.state_dict(), slices, ["guard_a"], Policy(alphas=(1.0,), max_components=8), candidate="stub")
    finally:
        D.row_losses = real
    assert rnd.decision == "candidate", (rnd.decision, rnd.reason)
    assert "0:attn" in rnd.spec and "1:attn" not in rnd.spec                  # the helpful one stays, the harmful one is gone
    assert [r["component"] for r in rnd.repaired] == ["1:attn"] and rnd.repaired[0]["guard"] == "guard_a"


def test_parse_key_and_paired_edges():
    assert parse_key("3:attn") == (3, "attn") and parse_key("t:tldm") == ("t", "tldm")
    assert paired([1.0], [1.0])["se"] == 1.0                               # too few windows: no claim
    assert paired([0.9, 0.8, 0.85], [1.0, 1.0, 1.0])["mean_diff"] < 0


def test_taking_apart_levels_has_every_size_without_repeats():
    from qalam.decompose import taking_apart_levels
    keys = [(0, "attn"), (0, "mlp"), (1, "attn"), (1, "mlp")]
    lv = taking_apart_levels(keys)
    assert lv["0:attn"] == [(0, "attn")]                 # one component
    assert lv["0:*"] == [(0, "attn"), (0, "mlp")]        # a whole block
    assert lv["*:mlp"] == [(0, "mlp"), (1, "mlp")]       # one family across every block
    assert lv["*:*"] == keys                             # the whole copy
    one = taking_apart_levels([(0, "attn")])             # a piece that would repeat another is left out
    assert list(one) == ["0:attn"]


def test_when_the_composed_set_fails_a_confirmed_piece_that_holds_alone_is_merged():
    """Qalam round 2 (2026-12-09): the union carried the embeddings, which hurt a guard; with no repair left the round used to give up although other pieces were real gains."""
    cfg, live, cand, slices = setup(3)
    import qalam.decompose as D
    comps = components(live)
    embed, layer0 = ("e", "embed"), (0, "attn")
    base_params = {n: p.detach().clone() for n, p in live.named_parameters()}

    def blended(model, key):
        ps = dict(model.named_parameters())
        return any(not torch.equal(ps[n], base_params[n]) for n in comps[key])

    def fake_losses(model, data, batch=8, cycles=None):
        n = data["ids"].shape[0]
        guard = data is slices["guard_a"]
        loss = 2.0 + (0.4 if (guard and blended(model, embed)) else 0.0) - (0.0 if guard else 0.3 * (blended(model, embed) + blended(model, layer0)))
        return [loss + 0.0001 * (i % 3) for i in range(n)]

    real = D.row_losses
    D.row_losses = fake_losses
    try:
        rnd, _ = D.decompose_round(live, cand.state_dict(), slices, ["guard_a"], Policy(alphas=(1.0,), max_components=12, max_repairs=0), candidate="stub")
    finally:
        D.row_losses = real
    assert rnd.decision == "candidate", (rnd.decision, rnd.reason)
    assert "passed alone" in rnd.reason
    assert "e:embed" not in rnd.spec and any(k.startswith("0:") for k in rnd.spec)       # the embeddings stayed out, a layer-0 piece went in
