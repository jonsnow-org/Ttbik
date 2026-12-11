import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lineage as L  # noqa: E402


def entry(step, right, bpb_ar=0.81, bpb_en=0.89, ok=True, donor=L.DONOR, valid=40):
    return {"step": step, "donor": donor, "gate": {"ok": ok}, "tools_before": {"cases": 40, "valid": 40, "right": 34}, "tools_after": {"cases": 40, "valid": valid, "right": right},
            "bpb_before": {"ar": 0.81, "en": 0.89}, "bpb_after": {"ar": bpb_ar, "en": bpb_en}}


class Adopt(unittest.TestCase):
    def test_the_current_lineage_is_not_adopted(self):
        # measured 2026-12-10: tools 34 -> 36, Arabic bits/byte 0.808 -> 0.854: not better enough, and Arabic got worse
        h = [entry(144, 32), entry(471, 36, bpb_ar=0.8535, bpb_en=0.9066)]
        h[0]["bpb_before"] = {"ar": 0.808, "en": 0.891}
        ok, why, step = L.adopt(h)
        self.assertFalse(ok)
        self.assertEqual(step, 471)

    def test_a_measurably_better_lineage_is_adopted(self):
        ok, why, step = L.adopt([entry(144, 34), entry(900, 38, bpb_ar=0.82, bpb_en=0.90)])
        self.assertTrue(ok, why)
        self.assertEqual(step, 900)

    def test_each_refusal(self):
        self.assertFalse(L.adopt([])[0])
        self.assertFalse(L.adopt([entry(1, 34), entry(2, 40, ok=False)])[0])
        self.assertFalse(L.adopt([entry(1, 34), entry(2, 40, donor="Qwen/Other")])[0])
        self.assertFalse(L.adopt([entry(1, 34), entry(2, 40, valid=38)])[0])
        self.assertFalse(L.adopt([entry(1, 34), entry(2, 35)])[0])
        self.assertFalse(L.adopt([entry(1, 34), entry(2, 40, bpb_en=0.95)])[0])

    def test_choose_falls_back_to_the_pristine_body_when_the_history_cannot_be_read(self):
        orig = L.fetch_history
        L.fetch_history = lambda env=None: []
        try:
            self.assertEqual(L.choose()[:2], (L.PRISTINE, L.PRISTINE))
        finally:
            L.fetch_history = orig



class DonorSwitch(unittest.TestCase):
    def test_the_1p7b_lineage_never_overrides_the_4b_donor(self):
        # the served lineage today: trained on Qwen3-1.7B and better than THAT donor; against the 4B donor it is "trained on another donor"
        h = [entry(144, 34, donor="Qwen/Qwen3-1.7B"), entry(900, 40, donor="Qwen/Qwen3-1.7B")]
        self.assertFalse(L.adopt(h)[0])
        self.assertTrue(L.adopt(h, L.DONOR_OF[L.FALLBACK])[0])
        orig = L.fetch_history
        L.fetch_history = lambda env=None: h
        try:
            self.assertEqual(L.choose()[0], L.PRISTINE)                     # the 4B body serves
            self.assertEqual(L.choose(None, L.FALLBACK)[0], L.FALLBACK)     # switched off by the guards: the 1.7B body serves pristine (the lineage now trains on the 4B donor)
        finally:
            L.fetch_history = orig
        self.assertEqual(L.PRISTINE, "sham-pro-body-4b-q40")
        self.assertEqual(L.SAME_WEIGHTS[L.PRISTINE], "sham-pro-body-4b-q4")
        self.assertEqual(L.DONOR, "Qwen/Qwen3-4B-Instruct-2507")


class FourB(unittest.TestCase):
    def test_the_lineage_is_the_4b_tools_stage(self):
        self.assertEqual(L.LINEAGE, "sham-pro-4b-tools-checkpoint")
        self.assertEqual(L.LINEAGE_GGUF, "sham-pro-4b-tools-checkpoint-gguf")
        self.assertEqual(L.LINEAGE_DONOR, L.DONOR_OF[L.PRISTINE])

    def test_a_4b_lineage_never_serves_on_the_1p7b_fallback(self):
        orig = L.fetch_history
        L.fetch_history = lambda env=None: [entry(1, 30), entry(2, 38)]
        try:
            self.assertEqual(L.choose()[0], L.LINEAGE)
            self.assertEqual(L.choose(None, L.FALLBACK)[0], L.FALLBACK)
        finally:
            L.fetch_history = orig

    def test_arithmetic_must_not_fall(self):
        h = [entry(1, 30), entry(2, 38)]
        h[0]["reason_before"], h[1]["reason_after"] = {"cases": 20, "right": 14}, {"cases": 20, "right": 13}
        ok, why, _ = L.adopt(h)
        self.assertFalse(ok)
        self.assertIn("arithmetic", why)
        h[1]["reason_after"] = {"cases": 20, "right": 14}
        self.assertTrue(L.adopt(h)[0])


class ArabicGate(unittest.TestCase):
    def test_arabic_answers_must_not_fall(self):
        h = [entry(1, 30), entry(2, 38)]
        h[0]["arabic_before"], h[1]["arabic_after"] = {"cases": 16, "right": 12}, {"cases": 16, "right": 11}
        ok, why, _ = L.adopt(h)
        self.assertFalse(ok)
        self.assertIn("Arabic", why)
        h[1]["arabic_after"] = {"cases": 16, "right": 13}
        self.assertTrue(L.adopt(h)[0])


class LineageGguf(unittest.TestCase):
    def test_only_the_same_step(self):
        self.assertTrue(L.gguf_matches({"gguf": "sham_body.q4_k_m.gguf", "lineage_step": 7}, 7))
        self.assertFalse(L.gguf_matches({"gguf": "sham_body.q4_k_m.gguf", "lineage_step": 6}, 7))
        self.assertFalse(L.gguf_matches({"lineage_step": 7}, 7))
        self.assertFalse(L.gguf_matches({}, -1))


if __name__ == "__main__":
    unittest.main()
