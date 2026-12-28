"""Offline checks of Sham Pro's evolution coordinator (slot, version registry, one coordinated step) with a stub host: no model, no network."""
import importlib.util
import json
import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sham_pro_self_train as S  # noqa: E402
import sham_pro_evolve as E  # noqa: E402

KAGGLE = {"KAGGLE_KERNEL_RUN_TYPE": "Batch"}


class SlotTests(unittest.TestCase):
    def test_one_holder_at_a_time(self):
        with tempfile.TemporaryDirectory() as d:
            a = E.slot(d, "legacy:head-train").acquire()
            with self.assertRaises(E.SlotBusy):
                E.slot(d, "evolve:cycle").acquire()
            a.release()
            E.slot(d, "evolve:cycle").acquire().release()

    def test_dead_holder_is_taken_over(self):
        with tempfile.TemporaryDirectory() as d:
            a = E.Slot(d, "old", ttl=0.05).acquire()
            time.sleep(0.1)
            E.Slot(d, "new", ttl=0.05).acquire().release()
            a.release()                                   # the old token no longer owns it: must not remove the new holder's file

    def test_release_only_by_owner(self):
        with tempfile.TemporaryDirectory() as d:
            a = E.slot(d, "a").acquire()
            b = E.slot(d, "b")
            b.release()
            self.assertTrue(os.path.exists(a.path))


class RegistryTests(unittest.TestCase):
    def test_versions_and_rollback(self):
        with tempfile.TemporaryDirectory() as d:
            r = E.Registry(d)
            r.seed("/m/v0")
            self.assertEqual(r.live()["id"], "v0")
            self.assertEqual(r.live_step(), 0)
            r.promote("v1", "v0", "donor:x", "/m/v1", {"a": 1})
            self.assertEqual((r.live()["id"], r.live_step(), r.next_id()), ("v1", 1, "v2"))
            r.rollback("v0", "v1", "worse")
            self.assertEqual(r.live()["path"], "/m/v0")
            self.assertEqual([e.get("status") for e in r.entries()], ["live", "live", "rolled_back"])


class FakeHost:
    def __init__(self, root, regress=False):
        self.reg, self.regress, self.rolled = E.Registry(root), regress, None
        self.pending = None

    def evaluate_for(self, work):
        return lambda spec, sl: {"mean_diff": -0.003, "se": 0.0003, "windows": 64}

    def layers_for(self, work): return [1, 2]
    def guard_sets(self): return ["g"]
    def gap_set_for(self, work): return "gap"
    def live_step(self): return self.reg.live_step()

    def apply(self, c):
        parent = self.reg.live()["id"]
        self.pending = (self.reg.next_id(), parent)
        return parent

    def after_vs_before(self):
        return {"mean_diff": 0.05 if self.regress else -0.001, "se": 0.001, "windows": 64}

    def promote_pending(self):
        # the real TorchHost promotes only here, after the audit and head gates pass (bdd3f87); the fake follows the same order
        vid, parent = self.pending
        self.reg.promote(vid, parent, "donor", "/m/" + vid, {})

    def rollback(self, to):
        self.rolled = to
        self.reg.rollback(to, self.pending[0], "regressed")

    def head_accuracy(self): return {"heldout": (0.9, 100), "heldout2": (0.9, 100)}
    def head_accuracy_pending(self):
        self.head_measured = self.pending[0]                                # the candidate, never the still-live parent
        return {"heldout": (0.9, 100), "heldout2": (0.9, 100)}
    def regenerate_serving_copy(self): pass
    def compressed_vs_full(self): return {"mean_diff": 0.0, "se": 0.001, "windows": 64}
    def publish_serving_copy(self): return True, "published"
    def serving_works(self): return True, "answered"


class RunTests(unittest.TestCase):
    ORDER = S.StandingOrder(sources=("donor",), min_days_between_donors=0, min_hours_between=0)

    def test_busy_slot_means_nothing_runs(self):
        with tempfile.TemporaryDirectory() as d:
            with E.slot(d, "legacy:lora"):
                out = E.run(d, "/m/v0", "", ["d1"], order=self.ORDER, env=KAGGLE, host_factory=lambda: FakeHost(d))
            self.assertEqual(out["did"], "nothing")
            self.assertIn("busy", out["why"])

    def test_cycle_promotes_and_registers(self):
        with tempfile.TemporaryDirectory() as d:
            out = E.run(d, "/m/v0", "", ["d1"], order=self.ORDER, env=KAGGLE, host_factory=lambda: FakeHost(d))
            self.assertTrue(out["promoted"], out)
            self.assertEqual(E.Registry(d).live()["id"], "v1")
            self.assertFalse(os.path.exists(os.path.join(d, "evolve.lock")))        # the slot is always released

    def test_head_gate_measures_the_candidate_not_the_live_parent(self):
        with tempfile.TemporaryDirectory() as d:
            hosts = []
            E.run(d, "/m/v0", "", ["d1"], order=self.ORDER, env=KAGGLE, host_factory=lambda: hosts.append(FakeHost(d)) or hosts[-1])
            self.assertEqual(hosts[0].head_measured, "v1")

    def test_dry_run_runs_the_gate_but_applies_nothing_and_writes_status(self):
        with tempfile.TemporaryDirectory() as d:
            out = E.run(d, "/m/v0", "", ["d1"], order=self.ORDER, env=KAGGLE, host_factory=lambda: FakeHost(d), dry_run=True)
            self.assertFalse(out["promoted"])
            self.assertIn("PASSED", out["reason"])
            self.assertEqual(E.Registry(d).live()["id"], "v0")
            st = json.load(open(os.path.join(d, "status.json")))
            self.assertEqual((st["rounds"], st["promoted"]), (1, 0))

    def test_regression_rolls_back_by_itself(self):
        with tempfile.TemporaryDirectory() as d:
            out = E.run(d, "/m/v0", "", ["d1"], order=self.ORDER, env=KAGGLE, host_factory=lambda: FakeHost(d, regress=True))
            self.assertEqual(out["decision"], "rolled-back")
            self.assertEqual(E.Registry(d).live()["id"], "v0")

    def test_not_on_the_international_studio(self):
        with tempfile.TemporaryDirectory() as d:
            out = E.run(d, "/m/v0", "", ["d1"], order=self.ORDER, env={}, host_factory=lambda: FakeHost(d))
            self.assertEqual(out["did"], "nothing")
            self.assertFalse(os.path.exists(os.path.join(d, "evolve.lock")))


class ServingTests(unittest.TestCase):
    def test_chunk_nll_from_cumulative_perplexities(self):
        import stat
        with tempfile.TemporaryDirectory() as d:
            exe = os.path.join(d, "llama-perplexity")
            with open(exe, "w") as f:                                  # a stand-in that prints llama.cpp's cumulative form: ppl_n = exp(mean nll over n chunks)
                f.write("#!/bin/sh\necho '[1]2.7182818,[2]4.4816891,[3]7.3890561,'\n")
            os.chmod(exe, os.stat(exe).st_mode | stat.S_IEXEC)
            g = E.GgufServing(d, d, "convert.py", "x.txt")
            nll = g._chunk_nll("m.gguf")
            self.assertEqual([round(x, 3) for x in nll], [1.0, 2.0, 3.0])         # totals 1, 3, 6 -> chunks 1, 2, 3


class LegacyConflict(unittest.TestCase):
    """The existing methods' slot (tldm/legacy_slot.py) and this coordinator's slot are the SAME lock: neither can run while the other holds it."""

    def test_legacy_and_cycle_exclude_each_other(self):
        sys.path.insert(0, os.path.join(HERE, "..", "tldm"))
        import legacy_slot as L
        with tempfile.TemporaryDirectory() as d:
            import threading
            held, done = threading.Event(), threading.Event()

            def legacy():                                           # another thread = another trainer
                with L.legacy_slot(d, "legacy:head-train"):
                    held.set()
                    done.wait(5)
            t = threading.Thread(target=legacy)
            t.start()
            held.wait(5)
            out = E.run(d, "/m/v0", "", ["d1"], order=RunTests.ORDER, env=KAGGLE, host_factory=lambda: FakeHost(d))
            self.assertEqual(out["did"], "nothing")
            self.assertIn("legacy:head-train", out["why"])
            done.set()
            t.join()
            self.assertTrue(E.run(d, "/m/v0", "", ["d1"], order=RunTests.ORDER, env=KAGGLE, host_factory=lambda: FakeHost(d))["promoted"])
            with E.slot(d, "evolve:cycle"):                         # and the other way round
                with self.assertRaises(L.SlotBusy):
                    with L.legacy_slot(d, "legacy:lora"):
                        pass


class DonorLoadTest(unittest.TestCase):
    def test_a_vision_donor_is_read_through_the_image_text_class(self):
        import sys
        import types
        from unittest import mock

        def causal(*a, **k):
            raise ValueError("Unrecognized configuration class <class 'Qwen3VLConfig'> for this kind of AutoModel")
        made = mock.Mock()
        fake = types.SimpleNamespace(AutoModelForCausalLM=types.SimpleNamespace(from_pretrained=causal),
                                     AutoModelForImageTextToText=types.SimpleNamespace(from_pretrained=lambda *a, **k: made))
        with mock.patch.dict(sys.modules, {"transformers": fake}):
            self.assertIs(E.load_donor("d", None), made.eval())
            fake.AutoModelForCausalLM = types.SimpleNamespace(from_pretrained=mock.Mock(side_effect=ValueError("bad weights")))
            with self.assertRaises(ValueError):
                E.load_donor("d", None)


if __name__ == "__main__":
    unittest.main()
