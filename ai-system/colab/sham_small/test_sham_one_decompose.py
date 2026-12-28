"""The one line's take-apart / measure / repair / merge path (sham_one_line.decompose_merge), on a tiny model with synthetic windows (no network, CPU, seconds)."""
import copy
import sys
import unittest
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from model import ShamSmall, ShamSmallConfig  # noqa: E402
import sham_one_line as L  # noqa: E402

V, T = 64, 24


def tiny() -> ShamSmall:
    torch.manual_seed(0)
    return ShamSmall(ShamSmallConfig(vocab_size=V, d_model=32, n_layers=3, n_heads=4, n_kv_heads=2, mlp_hidden=64, max_seq_len=T))


def pattern_windows(n: int, period: int, seed: int) -> torch.Tensor:
    g = torch.Generator().manual_seed(seed)
    start = torch.randint(0, period, (n, 1), generator=g)
    return (start + torch.arange(T)) % period + 1                     # a learnable, periodic stream


def train(model, windows, steps=150, lr=3e-3):
    opt = torch.optim.AdamW(model.parameters(), lr=lr)
    model.train()
    for i in range(steps):
        x = windows[(i * 8) % (len(windows) - 8):][:8]
        _, loss = model(x, labels=x)
        loss.backward()
        opt.step()
        opt.zero_grad()
    return model


def sets_for(period_main: int, period_guard: int) -> dict:
    s = {n: {"kind": "fixed", "windows": pattern_windows(48, period_main, k)} for k, n in enumerate(("scan", "confirm", "final"), 1)}
    s["guard:other"] = {"kind": "fixed", "windows": pattern_windows(48, period_guard, 9)}
    return s


class OneLine(unittest.TestCase):
    def test_pieces_cover_every_size_without_repeats(self):
        m = tiny()
        groups = L.param_groups(m)
        self.assertEqual(sorted(groups), ["L0:attn", "L0:mlp", "L1:attn", "L1:mlp", "L2:attn", "L2:mlp", "embed"])
        self.assertTrue(all(n in dict(m.named_parameters()) for ns in groups.values() for n in ns))
        self.assertEqual(sum(len(v) for v in groups.values()), len(list(m.named_parameters())))      # every parameter in exactly one component
        lv = L.taking_apart_levels(list(groups))
        self.assertEqual(lv["L0:attn"], ["L0:attn"])
        self.assertEqual(sorted(lv["L1:*"]), ["L1:attn", "L1:mlp"])
        self.assertEqual(sorted(lv["*:mlp"]), ["L0:mlp", "L1:mlp", "L2:mlp"])
        self.assertEqual(sorted(lv["*:*"]), sorted(groups))
        self.assertNotIn("L0:*:x", lv)

    def test_blend_is_exactly_reversible(self):
        base, cand = tiny(), train(tiny(), pattern_windows(64, 7, 1), steps=20)
        before = {k: v.clone() for k, v in base.state_dict().items()}
        bl = L.Blender(base, cand.state_dict())
        bl.blend({"L1:mlp": 0.5, "embed": 1.0})
        self.assertFalse(torch.equal(base.state_dict()["layers.1.mlp.up_proj.weight"], before["layers.1.mlp.up_proj.weight"]))
        bl.restore()
        for k, v in base.state_dict().items():
            self.assertTrue(torch.equal(v, before[k]), k)

    def test_a_trained_copy_is_merged_and_the_line_improves(self):
        base = tiny()
        cand = train(copy.deepcopy(base), pattern_windows(96, 7, 1), steps=200)
        sets = sets_for(7, 7)
        before = {k: v.clone() for k, v in base.state_dict().items()}
        r = L.decompose_merge(base, cand.state_dict(), sets, alphas=(1.0,), log=lambda *_: None)
        for k, v in base.state_dict().items():                                      # the call itself never changes the line
            self.assertTrue(torch.equal(v, before[k]), k)
        self.assertEqual(r["decision"], "candidate", r["reason"])
        loss_before = float(L.fixed_losses(base, sets["final"]["windows"]).mean())
        L.apply_spec(base, cand.state_dict(), r["spec"])
        loss_after = float(L.fixed_losses(base, sets["final"]["windows"]).mean())
        self.assertLess(loss_after, loss_before - 0.05)

    def test_a_copy_that_got_worse_leaves_the_line_alone(self):
        base = train(tiny(), pattern_windows(96, 7, 1), steps=150)                   # the line knows the stream; the copy is that line plus noise
        noisy = copy.deepcopy(base)
        with torch.no_grad():
            for p in noisy.parameters():
                p.add_(torch.randn_like(p) * 0.05)
        r = L.decompose_merge(base, noisy.state_dict(), sets_for(7, 7), alphas=(1.0,), log=lambda *_: None)
        self.assertEqual(r["decision"], "no-change")
        self.assertEqual(r["spec"], {})

    def test_a_guard_that_gets_worse_stops_the_merge_or_repairs_it(self):
        base = train(tiny(), pattern_windows(96, 5, 3), steps=120)                  # the line already knows the guard's stream (period 5)
        cand = train(copy.deepcopy(base), pattern_windows(96, 7, 1), steps=250, lr=6e-3)   # the copy learns period 7 and forgets period 5
        r = L.decompose_merge(base, cand.state_dict(), sets_for(7, 5), alphas=(1.0,), log=lambda *_: None)
        if r["decision"] == "candidate":                                            # accepted only if the guard held (after dropping the pieces that hurt it)
            g = r["guards"]["guard:other"]
            self.assertLessEqual(g["mean_diff"], g["limit"])
        else:
            self.assertEqual(r["spec"], {})
            self.assertTrue(r["reason"])

    def test_ragged_dialogue_rows_can_guard(self):
        m = tiny()
        rows = [(list(range(1, 15)), [-100] * 6 + list(range(7, 15))) for _ in range(6)]
        l1 = L.ragged_losses(m, rows)
        self.assertEqual(len(l1), 6)
        self.assertTrue(torch.all(l1 > 0))

    def test_deadline_stops_the_scan_without_breaking(self):
        base = tiny()
        cand = train(copy.deepcopy(base), pattern_windows(64, 7, 1), steps=30)
        r = L.decompose_merge(base, cand.state_dict(), sets_for(7, 7), alphas=(1.0,), deadline=0.0, log=lambda *_: None)
        self.assertEqual(r["decision"], "no-change")

    def test_hard_deadline_stops_every_stage_and_leaves_the_line_alone(self):
        base = tiny()
        cand = train(copy.deepcopy(base), pattern_windows(96, 7, 1), steps=200)
        before = {k: v.clone() for k, v in base.state_dict().items()}
        r = L.decompose_merge(base, cand.state_dict(), sets_for(7, 7), alphas=(1.0,), hard_deadline=0.0, log=lambda *_: None)
        self.assertEqual(r["decision"], "no-change")
        self.assertIn("time ran out", r["reason"])
        self.assertEqual(r["spec"], {})
        for k, v in base.state_dict().items():
            self.assertTrue(torch.equal(v, before[k]), k)


class Groups(unittest.TestCase):
    def test_shares_are_kept_and_a_small_group_is_cycled_not_exhausted(self):
        a = [torch.zeros(1, 4)] * 50
        b = [(torch.ones(1, 4, dtype=torch.long), torch.ones(1, 4, dtype=torch.long))] * 3       # a small group (media), far fewer batches than its share needs
        mixed = L.mix_groups({"text": (a, 0.7), "media": (b, 0.3), "empty": ([], 0.5)}, 100, seed=1, log=lambda *_: None)
        self.assertEqual(len(mixed), 100)
        n_media = sum(1 for x in mixed if isinstance(x, tuple))
        self.assertEqual(n_media, 30)                                   # 30% of 100, although the group only has 3 batches
        # spread, not clumped: the media batches are not all in the last third
        self.assertGreater(sum(1 for x in mixed[:50] if isinstance(x, tuple)), 5)

    def test_nothing_to_mix_is_empty(self):
        self.assertEqual(L.mix_groups({"x": ([], 1.0)}, 10, log=lambda *_: None), [])


class Mix(unittest.TestCase):
    def test_the_mixture_has_text_dialogue_search_and_correction(self):
        import sham_chat as C
        enc = lambda s: [(ord(c) % 50) + 5 for c in str(s)][:40]
        pairs = [(f"سؤال {i}", f"جواب {i} " * 3) for i in range(40)]
        orig = (C.load_arabic_dialogues, C.load_wiki_articles, C.load_arabic_conversations)
        try:
            C.load_arabic_dialogues = lambda progress, n, plan=None: (pairs, dict(progress, cidar=n))
            C.load_arabic_conversations = lambda progress, n, plan=None, **k: ([[("a", "b"), ("c", "d")]] * 5, progress)
            C.load_wiki_articles = lambda n, skip: [(f"عنوان {i}", ("فقرة طويلة جدا " * 12 + "\n") * 3) for i in range(6)]
            text = [torch.randint(5, 50, (4, 32)) for _ in range(20)]
            mixed, holdout, prog = L.build_mix(type("Tok", (), {"encode": staticmethod(enc)}), {}, 1, text, 60, max_len=64, chat_batch=4, log=lambda *_: None)
        finally:
            C.load_arabic_dialogues, C.load_wiki_articles, C.load_arabic_conversations = orig
        kinds = {"text" if torch.is_tensor(b) else "dialogue" for b in mixed}
        self.assertEqual(len(mixed), 60)                               # exactly the session's batch budget, whatever each group's own size
        self.assertEqual(kinds, {"text", "dialogue"})
        self.assertGreater(len(holdout), 0)
        self.assertTrue(all(isinstance(ids, list) and isinstance(lab, list) for ids, lab in holdout))
        self.assertEqual(prog["cidar"], 6000)                         # the dialogue sources' progress travels with the line
        self.assertEqual(prog["search_skip"], 6)


class DateExamplesTest(unittest.TestCase):
    def test_the_line_trains_on_the_date_line_the_served_chat_uses(self):
        seen = []
        rows = L.date_examples(lambda t: seen.append(t) or [5] * min(len(t), 40), n=12, seed=3)
        self.assertEqual(len(rows), 12)
        self.assertTrue(any(t.startswith("التاريخ اليوم: ") for t in seen))


class CrawlDataTest(unittest.TestCase):
    def test_the_crawled_corpora_become_text_batches(self):
        import tempfile
        from pathlib import Path
        d = tempfile.mkdtemp()
        Path(d, "text").mkdir()
        Path(d, "text", "gh_1.txt").write_text("def add(a, b):\n    return a + b\n\n" * 50, encoding="utf-8")
        docs = L.crawl_texts(0, names=["x", "broken"], fetch=lambda n: d if n == "x" else (_ for _ in ()).throw(OSError()), log=lambda *a: None)
        self.assertTrue(docs and docs[0].startswith("def add"))
        batches = L.crawl_batches(lambda t: [ord(c) % 200 for c in t], docs, batch=2, max_len=16)
        self.assertEqual(tuple(batches[0].shape), (2, 16))
        self.assertIn("crawl", L.MIX_SHARES)
        self.assertAlmostEqual(sum(L.MIX_SHARES.values()), 1.0, places=6)


class DonorRoundTest(unittest.TestCase):
    def test_a_donor_of_another_shape_changes_nothing(self):
        import checkpoint as CK
        line = torch.nn.Linear(4, 4)
        other = torch.nn.Linear(3, 3)
        real = CK.load_checkpoint
        CK.load_checkpoint = lambda path, **kw: (other, 5, {})
        try:
            state, res = L.donor_round(line, "x", {}, 0.0, log=lambda *a: None)
        finally:
            CK.load_checkpoint = real
        self.assertEqual((state, res["decision"]), ({}, "no-change"))


if __name__ == "__main__":
    unittest.main()


class WholeCopyCheck(unittest.TestCase):
    """2026-12-12 (owner: five months of Sham 1 sessions without real progress): the take-apart merge ran out of time on Kaggle's CPU and every session's training was dropped."""

    def test_a_better_copy_passes_at_once_and_the_line_is_untouched(self):
        line = tiny()
        before = {k: v.clone() for k, v in line.state_dict().items()}
        cand = train(copy.deepcopy(line), pattern_windows(256, 7, 1), steps=120)
        r = L.whole_copy_check(line, {k: v.detach().clone() for k, v in cand.state_dict().items()}, sets_for(7, 7), log=lambda *_: None)
        self.assertEqual(r["decision"], "candidate", r["reason"])
        self.assertEqual(set(r["spec"]), set(L.param_groups(line)))
        self.assertTrue(all(torch.equal(before[k], v) for k, v in line.state_dict().items()))      # measuring changes nothing
        L.apply_spec(line, {k: v.detach() for k, v in cand.state_dict().items()}, r["spec"])
        self.assertTrue(all(torch.allclose(cand.state_dict()[k], v) for k, v in line.state_dict().items()))

    def test_a_copy_that_breaks_a_guard_does_not_pass(self):
        line = train(tiny(), pattern_windows(256, 5, 2), steps=150)                 # the line knows the guard's pattern
        cand = train(copy.deepcopy(line), pattern_windows(256, 7, 1), steps=200, lr=1e-2)
        r = L.whole_copy_check(line, {k: v.detach().clone() for k, v in cand.state_dict().items()}, sets_for(7, 5), log=lambda *_: None)
        self.assertEqual(r["decision"], "no-change")
        self.assertIn("guard:other", r["reason"])

    def test_out_of_time_is_no_change(self):
        line = tiny()
        r = L.whole_copy_check(line, dict(line.state_dict()), sets_for(7, 7), deadline=0.0, log=lambda *_: None)
        self.assertEqual(r["decision"], "no-change")


class ChatLeadsTheGate(unittest.TestCase):
    """2026-12-27 (owner: «من انت» answered with unrelated words): the gate measured Wikipedia only; a copy that learnt to answer but lost 1% on Wikipedia was refused."""

    def run_gate(self, rel: dict, gate: str = "chat"):
        import os
        names = list(rel)
        sets = {n: {"kind": "fixed", "windows": torch.full((2, 4), i, dtype=torch.long)} for i, n in enumerate(names)}
        state = {"on": False}

        class FakeBlender:
            def __init__(self, live, cand):
                self.groups = {"embed": ["w"]}
            def blend(self, spec):
                state["on"] = True
            def restore(self):
                state["on"] = False

        def fake_losses(model, st):
            name = names[int(st["windows"][0, 0])]
            return torch.tensor([4.0 * (1 + rel[name]) if state["on"] else 4.0])

        orig = (L.Blender, L.set_losses, os.environ.get("SHAM_GATE"))
        try:
            L.Blender, L.set_losses = FakeBlender, fake_losses
            os.environ["SHAM_GATE"] = gate
            return L.whole_copy_check(None, {"w": torch.zeros(1)}, sets, log=lambda *_: None)
        finally:
            L.Blender, L.set_losses = orig[0], orig[1]
            os.environ.pop("SHAM_GATE", None) if orig[2] is None else os.environ.__setitem__("SHAM_GATE", orig[2])

    def test_a_copy_that_answers_better_passes_although_wikipedia_is_two_percent_worse(self):
        r = self.run_gate({"final": 0.02, "guard:arabic": 0.025, "guard:dialogue": -0.03, "target:identity": -0.20})
        self.assertEqual(r["decision"], "candidate", r["reason"])
        self.assertEqual(r["gate"], "chat")

    def test_the_old_rule_refuses_the_same_copy(self):
        r = self.run_gate({"final": 0.02, "guard:arabic": 0.025, "guard:dialogue": -0.03, "target:identity": -0.20}, gate="wiki")
        self.assertEqual(r["decision"], "no-change")

    def test_identity_alone_cannot_lead_when_held_out_dialogue_does_not_improve(self):
        r = self.run_gate({"final": 0.02, "guard:dialogue": 0.0, "target:identity": -0.40})
        self.assertEqual(r["decision"], "no-change")
        self.assertIn("final", r["reason"])

    def test_chat_cannot_buy_a_large_wikipedia_loss(self):
        r = self.run_gate({"final": 0.05, "guard:dialogue": -0.05, "target:identity": -0.30})
        self.assertEqual(r["decision"], "no-change")

    def test_a_copy_no_worse_anywhere_still_passes(self):
        r = self.run_gate({"final": -0.001, "guard:arabic": 0.0, "guard:dialogue": 0.0, "target:identity": 0.0})
        self.assertEqual(r["decision"], "candidate", r["reason"])


class Identity(unittest.TestCase):
    def test_every_smalltalk_question_becomes_one_row_and_who_are_you_is_there(self):
        import sham_chat as C
        enc = lambda s: [(ord(c) % 50) + 5 for c in str(s)][:60]
        rows = L.smalltalk_examples(enc)
        self.assertEqual(len(rows), sum(len(q) for q, _a, _f in C.SMALLTALK))
        who = enc("من أنت؟")
        self.assertTrue(any(ids[2:2 + len(who)] == who for ids, _lab in rows))
        self.assertTrue(all(any(x != -100 for x in lab) for _ids, lab in rows))     # every row has an answer to learn
