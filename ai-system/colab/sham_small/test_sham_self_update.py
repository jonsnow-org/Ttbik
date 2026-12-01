"""sham_self_update decisions, tested with stub evaluators (no torch, no network)."""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
import sham_self_update as S


def paired(diff, se=0.0001):
    return {"mean_diff": diff, "se": se, "sigma_diff": se * 20, "windows": 512}


def make_eval(true_gain, noise_on_scan=None, guard_bad=None):
    """true_gain: {(layer, family): best alpha gain}. The scan slice may carry extra noise (selection bias); other slices only the true gain."""
    def evaluate(spec, sl):
        total = 0.0
        for l, fams in spec.items():
            for f, a in fams.items():
                g = true_gain.get((l, f), 0.0)
                b = g / 0.0009 if g > 0 else 1.5                         # loss(a) = b (a^2 - 0.06 a): optimum a = 0.03 with gain g, like the measured curves
                total += b * (a * a - 0.06 * a) if g > 0 else b * a * a
        if sl == "scan" and noise_on_scan:
            total += noise_on_scan.get(tuple((l, f) for l, fams in spec.items() for f in fams)[0], 0.0)
        if guard_bad and sl == guard_bad[0]:
            total += guard_bad[1]
        return paired(total)
    return evaluate


def test_band_and_verdict():
    p = S.Policy()
    assert S.band(0.001, 1) > 1.9 * 0.001 and S.band(0.001, 28) > S.band(0.001, 1)
    assert S.verdict(paired(-0.002), 10, p) == "BETTER"
    assert S.verdict(paired(0.002), 10, p) == "WORSE"
    assert S.verdict(paired(-0.00002), 10, p) == "no detectable change"      # detectable but smaller than min_gain is not a win


def test_pass_makes_a_candidate():
    gain = {(9, "attn"): 0.0013, (8, "mlp"): 0.0006}
    c = S.run_cycle("donorA", [7, 8, 9], make_eval(gain), ["en", "ar"])
    assert c.decision == "candidate", c.reason
    assert (9, "attn") in c.confirmed and (8, "mlp") in c.confirmed and (7, "mlp") not in c.confirmed
    assert c.final["verdict"] == "BETTER" and set(c.guards) == {"en", "ar"}


def test_scan_noise_that_does_not_replicate_is_dropped():
    # (7, "attn") looks great ONLY on the scan slice; confirm/final slices carry the true (zero) gain
    c = S.run_cycle("donorB", [7], make_eval({}, noise_on_scan={(7, "attn"): -0.01}), [])
    assert c.selected and not c.confirmed and c.decision == "no-change" and "replicated" in c.reason


def test_nothing_better_changes_nothing():
    c = S.run_cycle("donorC", [1, 2], make_eval({}), ["en"])
    assert c.decision == "no-change" and not c.selected


def test_guard_blocks_a_regression():
    c = S.run_cycle("donorD", [9], make_eval({(9, "attn"): 0.0013}, guard_bad=("ar", 0.01)), ["en", "ar"])
    assert c.decision == "no-change" and "'ar'" in c.reason


def test_max_components_and_ledger_and_promotion():
    gain = {(l, "attn"): 0.001 + l * 1e-5 for l in range(20)}
    c = S.run_cycle("donorE", list(range(20)), make_eval(gain), [], S.Policy(max_components=5))
    assert len(c.selected) == 5
    line = json.loads(S.ledger_line(c))
    assert line["donor"] == "donorE" and line["decision"] == "candidate"
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "ledger.jsonl")
        assert S.promote("cand1", "live0", path, owner_approved=False)["promoted"] is False and not os.path.exists(path)
        r = S.promote("cand1", "live0", path, owner_approved=True)
        assert r["promoted"] and r["rollback_to"] == "live0" and os.path.exists(path)


def test_one_donor_per_cycle():
    assert S.next_donor(["a", "b", "c"], {"a"}) == "b" and S.next_donor(["a"], {"a"}) is None


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
    print("sham_self_update tests OK")
