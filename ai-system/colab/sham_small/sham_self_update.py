"""Sham keeps itself up to date from donor models (owner's order 2026-12-01): the cycle that was run by hand on 2026-11-30/12-01, as Sham's own code.

The cycle (one donor per cycle; many cycles accumulate, never one big transplant):
  1. SCAN     every (layer, family, alpha) of the donor's decomposed layers is blended into Sham at a tiny alpha and compared PAIRED, window by window, with Sham on a frozen held-out slice.
  2. SELECT   per (layer, family) the best alpha that is BETTER beyond the Bonferroni-corrected band.
  3. CONFIRM  the selection is re-measured on windows it never saw; only what replicates in the same direction survives (a winner's-curse guard).
  4. COMPOSE  the survivors are applied together to one copy of Sham and tested ONCE on a third, untouched slice. No gain there -> the cycle ends with nothing changed.
  5. GUARD    the composed copy may not be worse than Sham on any guard set (languages / domains) beyond that set's own band.
  6. RECORD   one ledger line per cycle: donor, spec, every number, the decision. A pass produces a CANDIDATE (a separate artifact); promoting a candidate to the live checkpoint is a separate, logged step
              (`promote`) that keeps the previous checkpoint as the rollback target. Nothing foreign enters as it is: only blends of repaired donor components at small alpha.

This file holds the DECISIONS (pure python, tested with stubs). The heavy parts (decomposition, windows, forward passes) are injected as callables, so the same logic runs on a CPU runner,
a Kaggle notebook or a Studio. Owner constraints kept here: no distillation, no training on another model's outputs, CPU and free, no secrets, one donor per cycle.
"""
from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass, field
from statistics import NormalDist
from typing import Callable

Paired = dict            # {"mean_diff", "se", "sigma_diff", "windows"}; mean_diff < 0 means the candidate is BETTER than Sham


@dataclass
class Policy:
    alphas: tuple = (0.01, 0.02, 0.03, 0.04)
    families: tuple = ("attn", "mlp")
    family_wise: float = 0.05            # Bonferroni over every test of a stage
    min_gain: float = 1e-4               # a "win" must also be at least this much lower loss (not just detectable)
    max_components: int = 12             # never compose more than this many (layer, family) pairs in one cycle
    guard_slack: float = 0.0             # a guard set may rise by at most guard_slack + its own 95% band
    scan_windows: int = 512
    confirm_windows: int = 1024
    final_windows: int = 512


def band(se: float, n_tests: int, family_wise: float = 0.05) -> float:
    """Half-width of the two-sided interval that is correct for all `n_tests` at once (Bonferroni)."""
    z = NormalDist().inv_cdf(1 - family_wise / (2 * max(1, n_tests)))
    return z * se


def verdict(r: Paired, n_tests: int, policy: Policy) -> str:
    b = band(r["se"], n_tests, policy.family_wise)
    if r["mean_diff"] < -max(b, policy.min_gain):
        return "BETTER"
    if r["mean_diff"] > b:
        return "WORSE"
    return "no detectable change"


# WHERE the cycle runs (owner 2026-12-01): ONLY on Kaggle or on a cn ModelScope Studio. Never as a recurring job on GitHub runners (those stay for one-off research experiments, which set
# SHAM_SELF_UPDATE_RESEARCH=1 and never promote anything).
ALLOWED_PLACES = ("kaggle", "modelscope-cn")


def where_am_i(env: dict | None = None) -> str:
    """"kaggle" | "modelscope-cn" | "github" | "other", from the environment the platforms set."""
    import os
    e = env if env is not None else os.environ
    if e.get("KAGGLE_KERNEL_RUN_TYPE") or e.get("KAGGLE_URL_BASE") or e.get("KAGGLE_DATA_PROXY_TOKEN"):
        return "kaggle"
    if e.get("MODELSCOPE_ENVIRONMENT") or e.get("SHAM_ON_MODELSCOPE") or e.get("MODELSCOPE_DOMAIN") or e.get("MS_STUDIO"):
        return "modelscope-cn"
    if e.get("GITHUB_ACTIONS") == "true":
        return "github"
    return "other"


def cycle_allowed(env: dict | None = None) -> tuple:
    """-> (allowed, why). The cycle (and above all a promotion) runs on Kaggle or a cn Studio; anywhere else only as a research experiment that cannot promote."""
    import os
    e = env if env is not None else os.environ
    place = where_am_i(e)
    if place in ALLOWED_PLACES:
        return True, place
    if e.get("SHAM_SELF_UPDATE_RESEARCH") == "1":
        return True, f"research experiment on {place} (no promotion)"
    return False, f"the self-update cycle runs only on Kaggle or a cn Studio, not on {place}"


Evaluate = Callable[[dict, str], Paired]       # (spec {layer: {family: alpha}}, slice name) -> paired comparison with Sham on that slice


@dataclass
class Cycle:
    donor: str
    started: float = field(default_factory=time.time)
    scan: list = field(default_factory=list)
    selected: dict = field(default_factory=dict)       # {(layer, family): alpha}
    confirmed: dict = field(default_factory=dict)
    final: dict = field(default_factory=dict)
    guards: dict = field(default_factory=dict)
    decision: str = "open"
    reason: str = ""
    novelty: dict = field(default_factory=dict)


def run_cycle(donor: str, layers: list, evaluate: Evaluate, guard_sets: list, policy: Policy | None = None, gap_set: str | None = None) -> Cycle:
    """`evaluate(spec, slice)` blends `spec` ({layer: {family: alpha}}) into Sham and returns the paired comparison on `slice` ("scan" | "confirm" | "final" | a guard set name).
    Returns the Cycle with its decision: "candidate" (all stages passed) or "no-change" (with the reason)."""
    p = policy or Policy()
    c = Cycle(donor)
    tests = [(l, f, a) for l in layers for f in p.families for a in p.alphas]
    for l, f, a in tests:
        r = evaluate({l: {f: a}}, "scan")
        c.scan.append({"layer": l, "family": f, "alpha": a, **r, "verdict": verdict(r, len(tests), p)})
    best: dict = {}
    for t in c.scan:
        if t["verdict"] == "BETTER" and (t["layer"], t["family"]) not in best or (t["verdict"] == "BETTER" and t["mean_diff"] < best[(t["layer"], t["family"])]["mean_diff"]):
            best[(t["layer"], t["family"])] = t
    ranked = sorted(best.items(), key=lambda kv: kv[1]["mean_diff"])[: p.max_components]
    c.selected = {k: v["alpha"] for k, v in ranked}
    if not c.selected:
        c.decision, c.reason = "no-change", "no (layer, family, alpha) was BETTER on the scan slice"
        return c
    for (l, f), a in c.selected.items():                      # confirmation: each survivor again, alone, on windows the selection never saw
        r = evaluate({l: {f: a}}, "confirm")
        if verdict(r, len(c.selected), p) == "BETTER":
            c.confirmed[(l, f)] = a
    if not c.confirmed:
        c.decision, c.reason = "no-change", "nothing replicated on the confirmation slice (the scan wins were selection noise)"
        return c
    spec: dict = {}
    for (l, f), a in c.confirmed.items():
        spec.setdefault(l, {})[f] = a
    r = evaluate(spec, "final")
    c.final = {"spec": {str(k): v for k, v in spec.items()}, **r, "verdict": verdict(r, 1, p)}
    if c.final["verdict"] != "BETTER":
        c.decision, c.reason = "no-change", "the composed copy is not BETTER on the untouched final slice"
        return c
    for g in guard_sets:
        rg = evaluate(spec, g)
        c.guards[g] = {**rg, "limit": p.guard_slack + band(rg["se"], len(guard_sets), p.family_wise)}
        if rg["mean_diff"] > c.guards[g]["limit"]:
            c.decision, c.reason = "no-change", f"guard set {g!r} got worse by {rg['mean_diff']:+.5f} (limit {c.guards[g]['limit']:.5f})"
            return c
    if gap_set:                                    # NEW knowledge only: the gain must show on the slice where Sham is WEAK (the donor knows it, Sham does not), not just on text Sham already predicts
        rg = evaluate(spec, gap_set)
        c.novelty = {**rg, "verdict": verdict(rg, 1, p), "share_of_total_gain": (rg["mean_diff"] / c.final["mean_diff"]) if c.final["mean_diff"] else 0.0}
        if c.novelty["verdict"] != "BETTER":
            c.decision, c.reason = "no-change", "the gain is not on what Sham lacked (gap slice not BETTER): it would only duplicate what Sham already has"
            return c
    c.decision, c.reason = "candidate", "scan, confirmation, final and every guard set passed" + (" and the gain is on the gap slice" if gap_set else "")
    return c


def ledger_line(c: Cycle) -> str:
    """One JSON line per cycle for the append-only ledger (the owner's report is read from it)."""
    d = {"donor": c.donor, "started": c.started, "decision": c.decision, "reason": c.reason,
         "selected": {f"{l}:{f}": a for (l, f), a in c.selected.items()}, "confirmed": {f"{l}:{f}": a for (l, f), a in c.confirmed.items()},
         "final": c.final, "guards": c.guards, "novelty": c.novelty, "scan_tests": len(c.scan), "scan_better": sum(1 for t in c.scan if t["verdict"] == "BETTER")}
    return json.dumps(d, ensure_ascii=False, sort_keys=True)


LINEAGE = "sham-merged-checkpoint"      # THE one Sham: an update becomes the next version of this same line (owner 2026-12-01: the current Sham IS the old Sham, no separate model, no fork)


def is_stale(cycle_base_step: int, live_step: int) -> bool:
    """A cycle measured its candidate against the line's head at `cycle_base_step`. If the line moved on since (training or another merge advanced it), the result no longer describes the head:
    it is NOT applied, the cycle is re-run on the new head (cheap). This keeps one line, never a fork."""
    return live_step != cycle_base_step


@dataclass
class StandingOrder:
    """The owner's standing order of 2026-12-01: Sham promotes a passing candidate to the live checkpoint ON ITS OWN, without asking each time, under these conditions. Every limit below is a brake
    the owner can tighten; none of them needs a person to be present."""
    auto_promote: bool = True
    max_promotions_per_week: int = 2
    min_hours_between: float = 24.0
    max_total_alpha: float = 0.10          # the blend weights of ONE (layer, family) never add up beyond this across cycles: knowledge accumulates, the model is never replaced
    rollback_band_windows: int = 512       # live paired check after a promotion, on this many frozen windows
    sources: tuple = ("donor", "text")     # where Sham looks for something to learn: a donor's decomposed weights, or text it read


def cumulative_alpha(history: list, layer, family: str) -> float:
    """Sum of the alphas already promoted into this (layer, family), from the ledger's promotion records."""
    return sum(h.get("confirmed", {}).get(f"{layer}:{family}", 0.0) for h in history if h.get("promoted"))


def should_promote(c: Cycle, order: StandingOrder, history: list, now: float | None = None, live_step: int | None = None) -> tuple:
    """-> (bool, reason). A candidate is promoted only if the cycle passed every stage, the order allows it, the weekly and spacing limits hold, and no (layer, family) would exceed max_total_alpha."""
    now = now or time.time()
    if not order.auto_promote:
        return False, "the standing order does not allow automatic promotion"
    if live_step is not None and getattr(c, "base_step", None) is not None and is_stale(c.base_step, live_step):
        return False, f"stale cycle: base_step {c.base_step} != live_step {live_step}"
    if c.decision != "candidate":
        return False, f"the cycle did not pass ({c.reason})"
    promos = [h for h in history if h.get("promoted")]
    if promos and now - max(h["at"] for h in promos) < order.min_hours_between * 3600:
        return False, "too soon after the last promotion"
    if sum(1 for h in promos if now - h["at"] < 7 * 86400) >= order.max_promotions_per_week:
        return False, "the weekly promotion limit is reached"
    for (l, f), a in c.confirmed.items():
        if cumulative_alpha(history, l, f) + a > order.max_total_alpha + 1e-12:
            return False, f"({l}, {f}) would exceed the total alpha cap {order.max_total_alpha}"
    return True, "all conditions of the standing order hold"


def rollback_needed(after_vs_before: Paired, policy: Policy | None = None) -> tuple:
    """The live check after a promotion: the promoted checkpoint compared PAIRED with the one it replaced on frozen windows. WORSE beyond its own 95% band -> roll back automatically."""
    p = policy or Policy()
    b = band(after_vs_before["se"], 1, p.family_wise)
    if after_vs_before["mean_diff"] > b:
        return True, f"the promoted checkpoint is worse by {after_vs_before['mean_diff']:+.5f} (band {b:.5f}): roll back"
    return False, "no regression beyond the band"


def choose_work(state: dict, order: StandingOrder, now: float | None = None) -> dict | None:
    """What Sham does next, by itself. state = {"donors": [...ordered by the scout], "done_donors": set, "reading_pending": int, "reading_threshold": int, "last_cycle_at": ts, "min_days": float}.
    Reading comes first when enough text waits (it is Sham's own knowledge); otherwise the next donor when the interval since the last cycle has passed. None = nothing to do now."""
    now = now or time.time()
    if "text" in order.sources and state.get("reading_pending", 0) >= state.get("reading_threshold", 24):
        return {"kind": "text", "pending": state["reading_pending"]}
    if "donor" in order.sources and now - state.get("last_cycle_at", 0) >= state.get("min_days", 7) * 86400:
        d = next_donor(state.get("donors", []), state.get("done_donors", set()))
        if d:
            return {"kind": "donor", "donor": d}
    return None


def promote(candidate_id: str, live_id: str, ledger_path: str, owner_approved: bool = False, cycle: Cycle | None = None, order: StandingOrder | None = None, history: list | None = None, live_step: int | None = None) -> dict:
    """Promoting a candidate to the live checkpoint is its own logged step. Allowed when the owner approves this one (owner_approved) OR the standing order's conditions hold (should_promote);
    it records the checkpoint it replaces as the rollback target; this function only decides and logs, the caller moves files."""
    ok_place, place_why = cycle_allowed()
    if not ok_place or place_why.startswith("research"):
        return {"promoted": False, "why": place_why if not ok_place else "a research experiment never promotes"}
    if not owner_approved:
        if cycle is None or order is None:
            return {"promoted": False, "why": "no approval and no standing order given"}
        if cycle is not None and live_step is not None and getattr(cycle, "base_step", None) is not None and is_stale(cycle.base_step, live_step):
            return {"promoted": False, "why": f"stale cycle: base_step {cycle.base_step} != live_step {live_step}"}
        if history is None:
            import os
            history = []
            if os.path.exists(ledger_path):
                with open(ledger_path, "r", encoding="utf-8") as _f:
                    for _line in _f:
                        _line = _line.strip()
                        if _line:
                            try:
                                history.append(json.loads(_line))
                            except json.JSONDecodeError:
                                pass
        ok, why = should_promote(cycle, order, history, live_step=live_step)
        if not ok:
            return {"promoted": False, "why": why}
    rec = {"promoted": True, "candidate": candidate_id, "rollback_to": live_id, "lineage": LINEAGE, "at": time.time(), "confirmed": {f"{l}:{f}": a for (l, f), a in (cycle.confirmed.items() if cycle else [])}}
    with open(ledger_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def next_donor(candidates: list, done: set) -> str | None:
    """The first listed donor not yet used (the scout orders the list by measured marginal gain; this keeps one donor per cycle)."""
    return next((d for d in candidates if d not in done), None)


def gap_windows(sham_bpb: list, donor_bpb: list, margin: float = 0.05) -> list:
    """Indices of the texts where the DONOR clearly predicts better than Sham (bits per byte, so the two tokenizers compare): this is what Sham lacks. The gap slice is built from them."""
    return [i for i, (s_, d_) in enumerate(zip(sham_bpb, donor_bpb)) if d_ < s_ - margin]


def surprising(passage_losses: list, keep_fraction: float = 0.5, noise_cut: float = 0.98) -> list:
    """Reading: which passages are worth learning from. Not the ones Sham already predicts well (it knows them: learning them again would only duplicate), and not the extreme tail (noise,
    garbled or off-language text). Returns the indices of the surprising-but-learnable passages, most surprising first."""
    order = sorted(range(len(passage_losses)), key=lambda i: -passage_losses[i])
    if not order:
        return []
    cut = sorted(passage_losses)[min(len(passage_losses) - 1, int(noise_cut * len(passage_losses)))]
    order = [i for i in order if passage_losses[i] <= cut]
    return order[: max(1, int(keep_fraction * len(passage_losses)))]
