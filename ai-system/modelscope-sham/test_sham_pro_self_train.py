"""Offline checks of Sham Pro's self-training decisions (python -m unittest ai-system/modelscope-coder/tests/test_sham_pro_self_train.py): stubs only, no model, no network."""
import importlib.util
import json
import os
import sys
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("sham_pro_self_train", os.path.join(os.path.dirname(os.path.abspath(__file__)), "sham_pro_self_train.py"))
S = importlib.util.module_from_spec(spec)
sys.modules["sham_pro_self_train"] = S
spec.loader.exec_module(S)

KAGGLE = {"KAGGLE_KERNEL_RUN_TYPE": "Batch"}


def good(spec_, sl):                      # a blend that really helps on every slice
    return {"mean_diff": -0.002, "se": 0.0002, "windows": 512}


def only_scan(spec_, sl):                 # wins the scan, never replicates
    return {"mean_diff": -0.002, "se": 0.0002} if sl == "scan" else {"mean_diff": 0.0, "se": 0.0002}


def guard_bad(spec_, sl):
    return {"mean_diff": 0.01, "se": 0.0002} if sl == "arabic" else good(spec_, sl)


def no_gap(spec_, sl):
    return {"mean_diff": 0.0, "se": 0.0002} if sl == "gap" else good(spec_, sl)


class Cycle(unittest.TestCase):
    def test_pass(self):
        c = S.run_cycle("donor:x", [3], good, ["arabic", "code"], gap_set="gap")
        self.assertEqual(c.decision, "candidate", c.reason)
        self.assertTrue(c.confirmed and c.final["verdict"] == "BETTER")

    def test_scan_noise_is_rejected(self):
        self.assertEqual(S.run_cycle("d", [3], only_scan, []).decision, "no-change")

    def test_guard_blocks(self):
        c = S.run_cycle("d", [3], guard_bad, ["arabic"])
        self.assertEqual(c.decision, "no-change")
        self.assertIn("arabic", c.reason)

    def test_gap_blocks_duplicate_knowledge(self):
        c = S.run_cycle("d", [3], no_gap, [], gap_set="gap")
        self.assertEqual(c.decision, "no-change")
        self.assertIn("lacked", c.reason)

    def test_no_gain_is_not_a_win(self):
        flat = lambda s, sl: {"mean_diff": -1e-5, "se": 1e-6}          # detectable but below min_gain
        self.assertEqual(S.run_cycle("d", [3], flat, []).decision, "no-change")


class Rules(unittest.TestCase):
    def test_places(self):
        self.assertTrue(S.cycle_allowed(KAGGLE)[0])
        self.assertFalse(S.cycle_allowed({"GITHUB_ACTIONS": "true"})[0])
        ok, why = S.cycle_allowed({"GITHUB_ACTIONS": "true", S.RESEARCH_ENV: "1"})
        self.assertTrue(ok and why.startswith("research"))

    def test_serving_copy_gate(self):
        self.assertTrue(S.serving_ok({"mean_diff": 0.001, "se": 0.0005})[0])
        self.assertFalse(S.serving_ok({"mean_diff": 0.02, "se": 0.0005})[0])

    def test_promotion_limits(self):
        c = S.run_cycle("d", [3], good, [])
        o = S.StandingOrder()
        now = 1_000_000.0
        self.assertTrue(S.should_promote(c, o, [], now)[0])
        self.assertFalse(S.should_promote(c, o, [{"promoted": True, "at": now - 3600}], now)[0])           # too soon
        capped = [{"promoted": True, "at": now - 30 * 86400, "confirmed": {"3:mlp": 0.1, "3:attn": 0.1}}]
        self.assertFalse(S.should_promote(c, o, capped, now)[0])                                           # alpha cap

    def test_stale_and_rollback(self):
        self.assertTrue(S.is_stale(1, 2) and not S.is_stale(2, 2))
        self.assertTrue(S.rollback_needed({"mean_diff": 0.01, "se": 0.0005})[0])
        self.assertFalse(S.rollback_needed({"mean_diff": -0.001, "se": 0.0005})[0])

    def test_reading_picks_learnable_only(self):
        idx = S.surprising([0.1, 0.5, 2.0, 3.0, 50.0, 2.5, 0.2, 1.0, 1.5, 2.2], keep_fraction=0.4)
        self.assertNotIn(4, idx)                                         # the extreme tail is noise
        self.assertNotIn(0, idx)                                         # what Sham Pro already predicts well is not read again
        self.assertEqual(S.gap_windows([2, 2, 2], [1, 2, 1.97]), [0])

    def test_choose_work(self):
        o = S.StandingOrder()
        self.assertEqual(S.choose_work({"reading_pending": 30}, o, 1e9)["kind"], "text")
        self.assertEqual(S.choose_work({"donors": ["a", "b"], "done_donors": ["a"]}, o, 1e9)["donor"], "b")
        self.assertIsNone(S.choose_work({"donors": ["a"], "done_donors": ["a"]}, o, 1e9))
        self.assertIsNone(S.choose_work({"donors": ["a"], "last_donor_at": 1e9 - 3600}, o, 1e9))


class Head(unittest.TestCase):
    def test_head_gate(self):
        ok = {"heldout": (0.8, 36), "heldout2": (0.7, 42)}
        self.assertTrue(S.head_ok(ok, ok)[0])
        self.assertFalse(S.head_ok(ok, {"heldout": (0.55, 36), "heldout2": (0.7, 42)})[0])          # below the 0.6 floor
        self.assertFalse(S.head_ok({"heldout": (0.95, 36), "heldout2": (0.9, 42)}, {"heldout": (0.7, 36), "heldout2": (0.9, 42)})[0])   # a real fall
        self.assertTrue(S.head_ok({"heldout": (0.8, 36), "heldout2": (0.7, 42)}, {"heldout": (0.78, 36), "heldout2": (0.69, 42)})[0])   # inside the band
        self.assertFalse(S.head_ok(ok, {"heldout": (0.8, 36)})[0])                                  # never approved blind


class Tick(unittest.TestCase):
    def host(self, ev=good, works=True, after=-0.001, comp=0.0005, live=lambda: 7, log=None, head=None):
        calls = log if log is not None else []
        return S.Host(
            evaluate_for=lambda w: ev, layers_for=lambda w: [3], guard_sets=lambda: ["arabic"], gap_set_for=lambda w: None, live_step=live,
            apply=lambda c: calls.append("apply") or "v7",
            after_vs_before=lambda: {"mean_diff": after, "se": 0.0005}, rollback=lambda to: calls.append("rollback:" + to),
            regenerate_serving_copy=lambda: calls.append("regen"), compressed_vs_full=lambda: {"mean_diff": comp, "se": 0.0005},
            publish_serving_copy=lambda: calls.append("publish"), serving_works=lambda: (works, "smoke"),
            head_accuracy=head or (lambda: {"heldout": (0.8, 36), "heldout2": (0.7, 42)})), calls

    def run_tick(self, h, state=None):
        d = tempfile.mkdtemp()
        sp, lp = os.path.join(d, "state.json"), os.path.join(d, "ledger.jsonl")
        if state is not None:
            json.dump(state, open(sp, "w"))
        return S.tick(sp, lp, h, env=KAGGLE, now=2e9), sp, lp

    def test_full_round_trains_full_then_regenerates_and_publishes_compressed(self):
        h, calls = self.host()
        out, sp, lp = self.run_tick(h, {"donors": ["Qwen/Qwen3-1.7B"], "done_donors": []})
        self.assertTrue(out["promoted"] and out["serving_published"], out)
        self.assertEqual(calls, ["apply", "regen", "publish"])          # full weights first, the compressed copy is regenerated after, never before
        self.assertEqual(json.loads(open(lp).read())["model"], "sham_pro")
        self.assertEqual(json.load(open(sp))["done_donors"], ["Qwen/Qwen3-1.7B"])

    def test_copy_that_does_not_answer_is_not_published(self):
        h, calls = self.host(works=False)
        out, _, _ = self.run_tick(h, {"donors": ["Qwen/x"], "done_donors": []})
        self.assertTrue(out["promoted"] and not out["serving_published"], out)
        self.assertNotIn("publish", calls)
        self.assertEqual(out["serving_why"], "smoke")

    def test_no_smoke_test_configured_never_publishes(self):
        h, calls = self.host()
        h.serving_works = S.Host.__dataclass_fields__["serving_works"].default
        out, _, _ = self.run_tick(h, {"donors": ["Qwen/x"], "done_donors": []})
        self.assertFalse(out["serving_published"])
        self.assertNotIn("publish", calls)

    def test_publish_refusal_is_reported_not_assumed(self):
        h, calls = self.host()
        h.publish_serving_copy = lambda: (False, "no upload target configured")
        out, _, _ = self.run_tick(h, {"donors": ["Qwen/x"], "done_donors": []})
        self.assertTrue(out["promoted"] and not out["serving_published"])
        self.assertEqual(out["serving_why"], "no upload target configured")

    def test_bad_compressed_copy_is_not_published(self):
        h, calls = self.host(comp=0.05)
        out, *_ = self.run_tick(h, {"donors": ["d"], "done_donors": []})
        self.assertTrue(out["promoted"] and not out["serving_published"])
        self.assertNotIn("publish", calls)

    def test_regression_rolls_back_and_never_regenerates(self):
        h, calls = self.host(after=0.05)
        out, *_ = self.run_tick(h, {"donors": ["d"], "done_donors": []})
        self.assertEqual(out["decision"], "rolled-back")
        self.assertEqual(calls, ["apply", "rollback:v7"])

    def test_head_drop_rolls_back(self):
        seq = iter([{"heldout": (0.8, 36), "heldout2": (0.7, 42)}, {"heldout": (0.5, 36), "heldout2": (0.7, 42)}])
        h, calls = self.host(head=lambda: next(seq))
        out, *_ = self.run_tick(h, {"donors": ["d"], "done_donors": []})
        self.assertEqual(out["decision"], "rolled-back")
        self.assertEqual(calls, ["apply", "rollback:v7"])

    def test_deferred_promotion_measures_the_head_on_the_candidate(self):
        h, calls = self.host(head=lambda: calls.append("head:live") or {"heldout": (0.8, 36), "heldout2": (0.7, 42)})
        h.promote_pending = lambda: calls.append("promote")
        h.head_accuracy_pending = lambda: calls.append("head:candidate") or {"heldout": (0.5, 36), "heldout2": (0.7, 42)}
        out, *_ = self.run_tick(h, {"donors": ["d"], "done_donors": []})
        self.assertEqual(out["decision"], "rolled-back")                       # the candidate's head fell: caught although the live parent did not change
        self.assertEqual(calls, ["head:live", "apply", "head:candidate", "rollback:v7"])

    def test_deferred_promotion_without_a_candidate_measure_is_never_approved(self):
        h, calls = self.host()
        h.promote_pending = lambda: calls.append("promote")
        out, *_ = self.run_tick(h, {"donors": ["d"], "done_donors": []})
        self.assertEqual(out["decision"], "rolled-back")
        self.assertNotIn("promote", calls)

    def test_a_donor_that_does_not_help_is_used_once_not_forever(self):
        h, calls = self.host(after=0.05)                                        # rolled back
        out, sp, _ = self.run_tick(h, {"donors": ["a", "b"], "done_donors": []})
        self.assertEqual(out["decision"], "rolled-back")
        st = json.load(open(sp))
        self.assertEqual(st["done_donors"], ["a"])                            # the next tick moves on to "b"
        self.assertEqual(S.choose_work(st, S.StandingOrder(min_days_between_donors=0), 3e9)["donor"], "b")

    def test_a_reading_with_nothing_to_learn_resets_the_counter(self):
        h, _ = self.host(ev=lambda spec, sl: {"mean_diff": 0.0, "se": 0.001, "windows": 64})
        out, sp, _ = self.run_tick(h, {"reading_pending": 30})
        self.assertFalse(out["promoted"])
        self.assertEqual(json.load(open(sp))["reading_pending"], 0)

    def test_a_good_candidate_refused_only_for_timing_is_kept(self):
        h, _ = self.host()
        out, sp, _ = self.run_tick(h, {"donors": ["d"], "done_donors": [], "history": [{"promoted": True, "at": 2e9 - 3600}]})
        self.assertTrue(out["reason"].startswith("too soon"), out)
        self.assertEqual(json.load(open(sp)).get("done_donors"), [])

    def test_stale_line_is_remeasured_next_tick(self):
        steps = iter([1, 2])
        h, calls = self.host(live=lambda: next(steps))
        out, sp, _ = self.run_tick(h, {"donors": ["d"], "done_donors": []})
        self.assertFalse(out["promoted"])
        self.assertEqual(calls, [])
        self.assertIsNotNone(json.load(open(sp))["in_flight"])             # resumes by itself

    def test_wrong_place_does_nothing(self):
        h, calls = self.host()
        d = tempfile.mkdtemp()
        out = S.tick(os.path.join(d, "s.json"), os.path.join(d, "l"), h, env={"GITHUB_ACTIONS": "true"})
        self.assertEqual(out["did"], "nothing")
        self.assertEqual(calls, [])

    def test_research_never_promotes(self):
        h, calls = self.host()
        d = tempfile.mkdtemp()
        json.dump({"donors": ["d"]}, open(os.path.join(d, "s.json"), "w"))
        out = S.tick(os.path.join(d, "s.json"), os.path.join(d, "l"), h, env={"GITHUB_ACTIONS": "true", S.RESEARCH_ENV: "1"}, now=2e9)
        self.assertEqual(out["decision"], "candidate")
        self.assertEqual(calls, [])


class StatusForPanel(Tick):
    def test_status_reads_rounds_version_and_acceptance_after_a_promotion_and_a_rollback(self):
        h, _ = self.host()
        out, sp, lp = self.run_tick(h, {"donors": ["a", "b"], "done_donors": []})
        self.assertTrue(out["promoted"])
        self.assertTrue(os.path.exists(os.path.join(os.path.dirname(sp), "status.json")))          # tick publishes it beside the state
        s = S.status_summary(sp, lp)
        self.assertEqual((s["model"], s["version"], s["rounds"], s["promoted"], s["rolled_back"]), (S.MODEL, 1, 1, 1, 0))
        self.assertEqual(s["last_round"]["verdict"], "BETTER")
        self.assertTrue(s["last_round"]["guards_ok"])
        self.assertEqual(s["donors_queued"], 1)
        h2, _ = self.host(after=0.05)                                                               # the next round regresses and is rolled back
        S.tick(sp, lp, h2, S.StandingOrder(min_hours_between=0, min_days_between_donors=0), env=KAGGLE, now=2e9 + 10)
        s2 = S.status_summary(sp, lp)
        self.assertEqual((s2["rounds"], s2["promoted"], s2["rolled_back"], s2["version"]), (2, 1, 1, 1))
        self.assertEqual(s2["last_round"]["decision"], "rolled-back")

    def test_status_of_a_model_that_never_ran_is_empty_not_an_error(self):
        d = tempfile.mkdtemp()
        s = S.status_summary(os.path.join(d, "none.json"), os.path.join(d, "none.jsonl"))
        self.assertEqual((s["rounds"], s["version"], s["last_round"]), (0, 0, None))
        S.publish_status(os.path.join(d, "x", "no", "state.json"), os.path.join(d, "none.jsonl"))   # never raises


class ResumableScanTest(unittest.TestCase):
    """A scan longer than the machine's session is measured over several runs (live 2026-12-28: a CPU kernel was cancelled at 12 h and kept nothing)."""

    def test_stop_keeps_what_was_measured_and_the_next_run_continues(self):
        calls = []

        def ev(spec, name):
            calls.append((name, str(spec)))
            return {"mean_diff": 0.0, "se": 1.0, "windows": 16}

        cache: dict = {}
        first = S.run_cycle("donor:x", [0, 4], ev, [], cache=cache, stop=lambda: True)
        self.assertEqual(first.decision, "partial")
        self.assertEqual(len(cache), 1)                                 # always at least one new test, so it advances
        total = 2 * len(S.Policy().families) * len(S.Policy().alphas)
        second = S.run_cycle("donor:x", [0, 4], ev, [], cache=cache, stop=lambda: False)
        self.assertEqual(second.decision, "no-change")
        self.assertEqual(len(cache), total)
        self.assertEqual(len(calls), total)                             # nothing is measured twice
        json.dumps(cache)


if __name__ == "__main__":
    unittest.main()
