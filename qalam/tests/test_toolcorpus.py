"""Every tool has training episodes; each call is valid by the registry; train shapes and held-out shapes never overlap."""
import torch

from qalam import tools
from qalam.config import tiny_config
from qalam.data import pack
from qalam.toolcorpus import HELD_SHAPES, TRAIN_SHAPES, coverage, episodes

CFG = tiny_config()
ENC = lambda s: [b % CFG.text_vocab for b in s.encode("utf-8")]   # noqa: E731  (a byte-level stand-in for the tokenizer)


def test_every_tool_is_covered_per_tool_times():
    items = episodes(CFG, ENC, per_tool=4, seed=1)
    cov = coverage(items)
    assert set(cov) == set(tools.ORDER) and min(cov.values()) == 4


def test_every_call_is_valid_and_trains_only_the_call_and_the_answer():
    loaded = frozenset(s.group for s in tools.REGISTRY.values())
    sp = CFG.special_id
    for it in episodes(CFG, ENC, per_tool=2, seed=2):
        assert tools.validate(it["tool"], it["args"], loaded=loaded).ok, it["tool"]
        ids, mask = it["ids"], it["mask"]
        assert len(ids) == len(mask) and ids[0] == sp("USER")
        b, e = ids.index(sp("TOOL_BEGIN")), ids.index(sp("TOOL_END"))
        assert ids[b + 1] == tools.tool_id(CFG, it["tool"])               # one native token names the tool
        assert all(mask[b:e + 1]) and not any(mask[:b])                    # the call is trained on, the request is not
        r0, r1 = ids.index(sp("RESULT_BEGIN")), ids.index(sp("RESULT_END"))
        assert not any(mask[r0:r1 + 1]) and mask[-1] == 1                  # the tool's result is masked; the answer ends in EOS and is trained on


def test_train_and_held_out_request_shapes_are_disjoint_and_deterministic():
    assert not set(TRAIN_SHAPES) & set(HELD_SHAPES)
    a = episodes(CFG, ENC, per_tool=3, seed=5, shapes=TRAIN_SHAPES)
    b = episodes(CFG, ENC, per_tool=3, seed=5, shapes=TRAIN_SHAPES)
    h = episodes(CFG, ENC, per_tool=3, seed=5, shapes=HELD_SHAPES)
    assert [x["prompt"] for x in a] == [x["prompt"] for x in b]
    assert {x["shape"] for x in a} <= set(TRAIN_SHAPES) and {x["shape"] for x in h} <= set(HELD_SHAPES)


def test_episodes_pack_into_rows_with_the_loss_mask_kept():
    items = episodes(CFG, ENC, per_tool=1, seed=3)
    rows = pack(CFG, [x["ids"] for x in items], 64, loss_masks=[x["mask"] for x in items])
    assert rows["loss_mask"].sum() > 0 and rows["loss_mask"].sum() < rows["loss_mask"].numel()


def test_verified_episodes_are_real_and_checked():
    from qalam import toolcorpus
    from qalam.config import ModelConfig
    cfg = ModelConfig()
    enc = lambda t: [ord(c) % 200 + 5 for c in t]      # noqa: E731
    ep = toolcorpus.verified_episodes(cfg, enc, per_scenario=3, seed=5)
    assert {e["tool"] for e in ep} >= {"file_write", "file_read", "file_edit", "computer_run", "computer_search"}
    assert all(e["verified"] and sum(e["mask"]) > 0 and len(e["ids"]) == len(e["mask"]) for e in ep)
    assert all(e["shape"] == "verified" for e in ep)


def test_a_real_failure_then_another_call_is_taught():
    from qalam.config import small_config
    from qalam.toolcorpus import recovery_episodes

    cfg = small_config()
    items = recovery_episodes(cfg, lambda t: list(t.encode("utf-8")), per_scenario=2, seed=3)
    assert len(items) >= 4 and any(it["tool"] == "skill_save" for it in items)
    for it in items:
        assert it["ids"].count(cfg.special_id("FAIL")) == 1 and it["ids"].count(cfg.special_id("OK")) == 1
        assert it["ids"].index(cfg.special_id("FAIL")) < it["ids"].index(cfg.special_id("OK")) and len(it["ids"]) == len(it["mask"])
