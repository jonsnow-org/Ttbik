"""sham_self_update decisions, tested with stub evaluators (no torch, no network)."""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
os.environ.setdefault('KAGGLE_KERNEL_RUN_TYPE', 'Batch')                  # the promotion tests run as if on Kaggle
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


def _passed_cycle(gain=None):
    return S.run_cycle("d", [9], make_eval(gain or {(9, "attn"): 0.0013}), ["en"])


def test_standing_order_promotes_by_itself_under_limits():
    c = _passed_cycle()
    order = S.StandingOrder()
    ok, _ = S.should_promote(c, order, [], now=1000.0)
    assert ok
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "l.jsonl")
        r = S.promote("cand1", "live0", path, cycle=c, order=order, history=[])
        assert r["promoted"] and r["rollback_to"] == "live0" and r["confirmed"] == {"9:attn": 0.03}
    # too soon, weekly cap, cumulative alpha cap
    hist = [dict(r, at=1000.0)]
    assert not S.should_promote(c, order, hist, now=1000.0 + 3600)[0]
    hist2 = [dict(r, at=1000.0), dict(r, at=1000.0 + 90000)]
    assert "weekly" in S.should_promote(c, order, hist2, now=1000.0 + 180000)[1]
    big = [dict(r, at=1.0, confirmed={"9:attn": 0.09})]
    assert "cap" in S.should_promote(c, order, big, now=10 ** 7)[1]
    # no promotion when the cycle did not pass, or the order forbids it
    bad = S.run_cycle("d", [9], make_eval({}), ["en"])
    assert not S.should_promote(bad, order, [], now=1000.0)[0]
    assert not S.should_promote(c, S.StandingOrder(auto_promote=False), [], now=1000.0)[0]


def test_rollback_after_a_live_regression():
    assert S.rollback_needed(paired(0.002, se=0.0003))[0] is True
    assert S.rollback_needed(paired(-0.001, se=0.0003))[0] is False
    assert S.rollback_needed(paired(0.0001, se=0.0003))[0] is False


def test_sham_chooses_its_own_work():
    order = S.StandingOrder()
    st = {"donors": ["a", "b"], "done_donors": {"a"}, "reading_pending": 30, "reading_threshold": 24, "last_cycle_at": 0, "min_days": 7}
    assert S.choose_work(st, order, now=10 ** 7) == {"kind": "text", "pending": 30}            # enough reading waits: learn from it first
    st["reading_pending"] = 3
    assert S.choose_work(st, order, now=10 ** 7) == {"kind": "donor", "donor": "b"}           # else the next donor
    st["last_cycle_at"] = 10 ** 7 - 3600
    assert S.choose_work(st, order, now=10 ** 7) is None                                       # not before the interval
    assert S.choose_work(dict(st, last_cycle_at=0, done_donors={"a", "b"}), order, now=10 ** 7) is None


def test_gain_that_is_not_on_the_gap_is_not_new_knowledge():
    gain = {(9, "attn"): 0.0013}
    base = make_eval(gain)

    def only_known_text(spec, sl):
        return paired(0.0) if sl == "gap" else base(spec, sl)               # Sham already does well on everything the blend improves; the gap slice shows nothing
    c = S.run_cycle("dup", [9], only_known_text, ["en"], gap_set="gap")
    assert c.decision == "no-change" and "duplicate" in c.reason

    def on_the_gap(spec, sl):
        r = base(spec, sl)
        return paired(r["mean_diff"] * 3) if sl == "gap" else r
    c2 = S.run_cycle("new", [9], on_the_gap, ["en"], gap_set="gap")
    assert c2.decision == "candidate" and c2.novelty["verdict"] == "BETTER" and c2.novelty["share_of_total_gain"] > 1


def test_gap_windows_and_surprising_passages():
    assert S.gap_windows([1.0, 1.0, 1.0], [0.9, 0.99, 1.2]) == [0]
    losses = [0.5, 3.0, 2.0, 9.9, 1.0, 2.5]                              # 9.9 is garbage (noise tail), 0.5 / 1.0 are already known
    got = S.surprising(losses, keep_fraction=0.5, noise_cut=0.8)
    assert 3 not in got and 0 not in got and got[0] == 1 and len(got) == 3


def test_the_cycle_runs_only_on_kaggle_or_a_cn_studio():
    assert S.where_am_i({"KAGGLE_KERNEL_RUN_TYPE": "Batch"}) == "kaggle"
    assert S.where_am_i({"MODELSCOPE_ENVIRONMENT": "studio"}) == "modelscope-cn"
    assert S.where_am_i({"GITHUB_ACTIONS": "true"}) == "github"
    assert S.cycle_allowed({"KAGGLE_KERNEL_RUN_TYPE": "Batch"})[0] is True
    ok, why = S.cycle_allowed({"GITHUB_ACTIONS": "true"})
    assert not ok and "Kaggle or a cn Studio" in why
    ok, why = S.cycle_allowed({"GITHUB_ACTIONS": "true", "SHAM_SELF_UPDATE_RESEARCH": "1"})
    assert ok and why.startswith("research")


def test_promotion_is_refused_on_github_and_in_research():
    c = _passed_cycle()
    saved = {k: os.environ.pop(k, None) for k in ("KAGGLE_KERNEL_RUN_TYPE",)}
    try:
        os.environ["GITHUB_ACTIONS"] = "true"
        with tempfile.TemporaryDirectory() as d:
            r = S.promote("c", "l", os.path.join(d, "x"), cycle=c, order=S.StandingOrder(), history=[])
            assert r["promoted"] is False and "Kaggle or a cn Studio" in r["why"]
            os.environ["SHAM_SELF_UPDATE_RESEARCH"] = "1"
            r = S.promote("c", "l", os.path.join(d, "x"), cycle=c, order=S.StandingOrder(), history=[])
            assert r["promoted"] is False and "research" in r["why"]
    finally:
        os.environ.pop("GITHUB_ACTIONS", None)
        os.environ.pop("SHAM_SELF_UPDATE_RESEARCH", None)
        for k, v in saved.items():
            if v is not None:
                os.environ[k] = v


def test_one_line_never_a_fork():
    assert S.LINEAGE == "sham-merged-checkpoint"
    assert S.is_stale(61555, 61555) is False and S.is_stale(61555, 61800) is True       # the head moved: re-run, never apply an old measurement
    c = _passed_cycle()
    with tempfile.TemporaryDirectory() as d:
        r = S.promote("c", "l", os.path.join(d, "x"), cycle=c, order=S.StandingOrder(), history=[])
        assert r["promoted"] and r["lineage"] == "sham-merged-checkpoint"


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
    print("sham_self_update tests OK")
