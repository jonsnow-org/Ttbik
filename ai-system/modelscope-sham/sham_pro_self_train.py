"""Sham Pro (شام برو) trains itself and keeps its knowledge current (owner t116u/t117u, 2026-12-02): Sham Pro's OWN code, no import from Sham 1, Nova or anyone else, no foreign weight or code.

Same shape as the cycle that has run by itself for another model (read, measure, mix a little, confirm, guard, record, promote or roll back), re-written here for Sham Pro's rules:
  * TWO sources, chosen by `choose_work`: "text" (Sham Pro reads alone: its own verified runs, `sham_tldm_experience.py` rows, the mesh lessons it re-vetted, and fetched passages; only the
    surprising-but-learnable ones) and "donor" (a public model of its own family, Qwen3, is taken apart layer by layer; each (layer, family) component is blended into the body at a tiny alpha and MEASURED).
  * NOTHING enters without a number: scan -> select -> confirm (windows selection never saw) -> compose (once, on an untouched slice) -> guards (identity, Arabic, code, tools: none may worsen)
    -> (donor only) the gain must show on the gap slice -> record -> promote on the standing order -> live paired check -> automatic rollback.
  * THE T-LDM HEAD GATE STAYS: after a promotion the head's held-out accuracy (heldout and heldout2) must still be at least the 0.6 floor of `tldm/gate/thresholds.json` AND no lower than before beyond the
    Wilson half-width of its own sample; otherwise the promotion is rolled back (`head_ok`).
  * The llama.cpp decode copy the Studio builds for speed (`SHAM_GGUF`) is a serving export only: after every promotion `tick` asks the host to rebuild it and checks it PAIRED against the full weights
    (`serving_ok`); a worse copy is not published and the previous one stays.
  * No fallback to another model, ever: a failed cycle changes nothing.

This file holds the DECISIONS (pure python, tested with stubs). The heavy parts are injected through `Host`. Where it may run: only Kaggle or a cn ModelScope Studio (training place); the international
Studio only serves.
"""
from __future__ import annotations

import json
import math
import os
import tempfile
import time
from dataclasses import dataclass, field
from statistics import NormalDist
from typing import Callable

MODEL = "sham_pro"
LINEAGE = "sham-v2-live"            # THE one Sham Pro line: an update is the next version of it (never a fork, never another model)
ALLOWED_PLACES = ("kaggle", "modelscope-cn")
RESEARCH_ENV = "SHAM_PRO_SELF_TRAIN_RESEARCH"
Paired = dict                        # {"mean_diff", "se", "windows"}; mean_diff < 0 means the candidate is BETTER than Sham Pro on that slice


@dataclass
class Policy:
    alphas: tuple = (0.01, 0.02, 0.03, 0.05, 0.1)
    families: tuple = ("attn", "mlp")
    family_wise: float = 0.05            # Bonferroni over every test of a stage
    min_gain: float = 1e-4               # a win must also be this much lower loss, not merely detectable
    max_components: int = 12
    guard_slack: float = 0.0             # a guard set may rise by at most guard_slack + its own band
    serving_slack: float = 0.002         # the compressed copy may be this much worse than the full weights (plus its band) and no more


def band(se: float, n_tests: int, family_wise: float = 0.05) -> float:
    return NormalDist().inv_cdf(1 - family_wise / (2 * max(1, n_tests))) * se


def verdict(r: Paired, n_tests: int, policy: Policy) -> str:
    b = band(r["se"], n_tests, policy.family_wise)
    if r["mean_diff"] < -max(b, policy.min_gain):
        return "BETTER"
    if r["mean_diff"] > b:
        return "WORSE"
    return "no detectable change"


def where_am_i(env: dict | None = None) -> str:
    e = env if env is not None else os.environ
    if e.get("KAGGLE_KERNEL_RUN_TYPE") or e.get("KAGGLE_URL_BASE") or e.get("KAGGLE_DATA_PROXY_TOKEN"):
        return "kaggle"
    if e.get("MODELSCOPE_ENVIRONMENT") or e.get("MS_STUDIO") or e.get("SHAM_PRO_ON_MODELSCOPE_CN"):
        return "modelscope-cn"
    if e.get("GITHUB_ACTIONS") == "true":
        return "github"
    return "other"


def cycle_allowed(env: dict | None = None) -> tuple:
    e = env if env is not None else os.environ
    place = where_am_i(e)
    if place in ALLOWED_PLACES:
        return True, place
    if e.get(RESEARCH_ENV) == "1":
        return True, f"research experiment on {place} (no promotion)"
    return False, f"Sham Pro's self-training cycle runs only on Kaggle or a cn Studio, not on {place}"


Evaluate = Callable[[dict, str], Paired]      # (spec {layer: {family: alpha}}, slice name) -> paired comparison with Sham Pro on that slice


@dataclass
class Cycle:
    source: str                                # "donor:<id>" | "text"
    started: float = field(default_factory=time.time)
    scan: list = field(default_factory=list)
    selected: dict = field(default_factory=dict)
    confirmed: dict = field(default_factory=dict)
    final: dict = field(default_factory=dict)
    guards: dict = field(default_factory=dict)
    novelty: dict = field(default_factory=dict)
    decision: str = "open"
    reason: str = ""


def run_cycle(source: str, layers: list, evaluate: Evaluate, guard_sets: list, policy: Policy | None = None, gap_set: str | None = None,
              cache: dict | None = None, stop: Callable[[], bool] | None = None) -> Cycle:
    """`evaluate(spec, slice)` blends `spec` into Sham Pro and compares PAIRED with Sham Pro on `slice` ("scan" | "confirm" | "final" | a guard set | the gap set).
    -> the Cycle: "candidate" (every stage passed) or "no-change" (with the reason). Nothing is applied here."""
    p = policy or Policy()
    c = Cycle(source)
    tests = [(l, f, a) for l in layers for f in p.families for a in p.alphas]
    best: dict = {}
    cache = {} if cache is None else cache
    fresh = 0
    for l, f, a in tests:
        key = f"{l}:{f}:{a}"
        if key not in cache:
            # A scan longer than the machine's session is measured over several runs: what was measured is kept, and at least one new test is made per run so it always advances.
            if fresh and stop and stop():
                c.decision, c.reason = "partial", f"scan measured {len(cache)} of {len(tests)} tests; the next run continues"
                return c
            cache[key] = evaluate({l: {f: a}}, "scan")
            fresh += 1
        r = cache[key]
        t = {"layer": l, "family": f, "alpha": a, **r, "verdict": verdict(r, len(tests), p)}
        c.scan.append(t)
        if t["verdict"] == "BETTER" and ((l, f) not in best or t["mean_diff"] < best[(l, f)]["mean_diff"]):
            best[(l, f)] = t
    ranked = sorted(best.items(), key=lambda kv: kv[1]["mean_diff"])[: p.max_components]
    c.selected = {k: v["alpha"] for k, v in ranked}
    if not c.selected:
        c.decision, c.reason = "no-change", "no (layer, family, alpha) was BETTER on the scan slice"
        return c
    for (l, f), a in c.selected.items():                       # winner's-curse guard: each survivor again, alone, on windows the selection never saw
        if verdict(evaluate({l: {f: a}}, "confirm"), len(c.selected), p) == "BETTER":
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
    if gap_set:                                                  # new knowledge only: the gain must be where Sham Pro is WEAK, not on text it already predicts
        rg = evaluate(spec, gap_set)
        c.novelty = {**rg, "verdict": verdict(rg, 1, p)}
        if c.novelty["verdict"] != "BETTER":
            c.decision, c.reason = "no-change", "the gain is not on what Sham Pro lacked (gap slice not BETTER): it would only duplicate what Sham Pro already has"
            return c
    c.decision, c.reason = "candidate", "scan, confirmation, final and every guard passed" + (" and the gain is on the gap slice" if gap_set else "")
    return c


def ledger_line(c: Cycle, extra: dict | None = None) -> str:
    d = {"model": MODEL, "source": c.source, "started": c.started, "decision": c.decision, "reason": c.reason,
         "selected": {f"{l}:{f}": a for (l, f), a in c.selected.items()}, "confirmed": {f"{l}:{f}": a for (l, f), a in c.confirmed.items()},
         "final": c.final, "guards": c.guards, "novelty": c.novelty, "scan_tests": len(c.scan), "scan_better": sum(1 for t in c.scan if t["verdict"] == "BETTER"), **(extra or {})}
    return json.dumps(d, ensure_ascii=False, sort_keys=True)


def is_stale(cycle_base_step: int, live_step: int) -> bool:
    """The line moved since the cycle measured it: that result no longer describes the head, it is re-run, never applied."""
    return live_step != cycle_base_step


@dataclass
class StandingOrder:
    auto_promote: bool = True
    max_promotions_per_week: int = 2
    min_hours_between: float = 24.0
    max_total_alpha: float = 0.10        # blend weights of ONE (layer, family) never add up beyond this across cycles: knowledge accumulates, the model is never replaced
    sources: tuple = ("text", "donor")
    min_days_between_donors: float = 7.0
    reading_threshold: int = 24          # verified passages / runs that must be waiting before Sham Pro reads alone


def cumulative_alpha(history: list, layer, family: str) -> float:
    return sum(h.get("confirmed", {}).get(f"{layer}:{family}", 0.0) for h in history if h.get("promoted"))


def should_promote(c: Cycle, order: StandingOrder, history: list, now: float | None = None) -> tuple:
    now = now or time.time()
    if not order.auto_promote:
        return False, "the standing order does not allow automatic promotion"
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
    p = policy or Policy()
    b = band(after_vs_before["se"], 1, p.family_wise)
    if after_vs_before["mean_diff"] > b:
        return True, f"the promoted weights are worse by {after_vs_before['mean_diff']:+.5f} (band {b:.5f}): roll back"
    return False, "no regression beyond the band"


def serving_ok(compressed_vs_full: Paired, policy: Policy | None = None) -> tuple:
    """The compressed serving copy against the FULL weights it was made from, paired on frozen windows. Worse than serving_slack + its band -> not published, the previous serving copy stays."""
    p = policy or Policy()
    mean_diff = compressed_vs_full.get("mean_diff")
    se = compressed_vs_full.get("se")
    if mean_diff is None or se is None or not math.isfinite(mean_diff) or not math.isfinite(se):
        return False, "invalid serving metric (NaN/inf or missing): keep the previous serving copy"
    limit = p.serving_slack + band(se, 1, p.family_wise)
    if mean_diff > limit:
        return False, f"the compressed copy is worse than the full weights by {compressed_vs_full['mean_diff']:+.5f} (limit {limit:.5f}): keep the previous serving copy"
    return True, "the compressed copy is within its limit"


HEAD_FLOOR = 0.6                      # tldm/gate/thresholds.json: heldout and heldout2 must both stay at or above it


def wilson_half_width(p: float, n: int, z: float = 1.96) -> float:
    if n <= 0:
        return 1.0
    return z * (p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5 / (1 + z * z / n)


def head_ok(before: dict, after: dict, floor: float = HEAD_FLOOR) -> tuple:
    """before/after = {"heldout": (acc, n), "heldout2": (acc, n)}: the T-LDM head measured on the live body before and after a promotion. Each set must stay >= floor and
    not fall below its earlier value by more than the Wilson half-width of its own sample (a small gate set cannot see smaller changes, so it must not be trusted to approve them)."""
    for k in ("heldout", "heldout2"):
        if k not in after:
            return False, f"the head gate {k} was not measured: a promotion is never approved blind"
        if k not in before:
            return False, f"the head gate {k} has no baseline measurement: cannot verify Wilson band"
        (a, n), (b, _) = after[k], before[k]
        if a < floor:
            return False, f"head {k} {a:.3f} is below the floor {floor}"
        if a < b - wilson_half_width(b, n):
            return False, f"head {k} fell from {b:.3f} to {a:.3f} (beyond its Wilson band)"
    return True, "the T-LDM head gate holds"


def choose_work(state: dict, order: StandingOrder, now: float | None = None) -> dict | None:
    """What Sham Pro does next by itself. Reading first when enough verified text waits; otherwise the next donor once the interval has passed. None = nothing now."""
    now = now or time.time()
    if "text" in order.sources and state.get("reading_pending", 0) >= order.reading_threshold:
        return {"kind": "text", "pending": state["reading_pending"]}
    if "donor" in order.sources and now - state.get("last_donor_at", 0) >= order.min_days_between_donors * 86400:
        d = next((x for x in state.get("donors", []) if x not in set(state.get("done_donors", []))), None)
        if d:
            return {"kind": "donor", "donor": d}
    return None


def surprising(passage_losses: list, keep_fraction: float = 0.5, noise_cut: float = 0.98) -> list:
    """Reading: which passages are worth learning from. Not what Sham Pro already predicts well (it knows it), not the extreme tail (noise, garbled or off-language text)."""
    order = sorted(range(len(passage_losses)), key=lambda i: -passage_losses[i])
    if not order:
        return []
    cut = sorted(passage_losses)[int(noise_cut * (len(passage_losses) - 1))]
    order = [i for i in order if passage_losses[i] <= cut]
    return order[: max(1, int(keep_fraction * len(passage_losses)))]


def gap_windows(own_bpb: list, other_bpb: list, margin: float = 0.05) -> list:
    """Indices of texts where the donor clearly predicts better than Sham Pro (bits per byte, comparable across tokenizers): what Sham Pro lacks."""
    return [i for i, (s_, d_) in enumerate(zip(own_bpb, other_bpb)) if d_ < s_ - margin]


# ---------------------------------------------------------------- the state machine (one TICK; safe to kill at any point and run again)
@dataclass
class Host:
    """What the platform provides. Every member is a callable; none of them is in this file."""
    evaluate_for: Callable[[dict], Evaluate]                     # work -> Evaluate (candidate blended into the live body, compared with it)
    layers_for: Callable[[dict], list]
    guard_sets: Callable[[], list]
    gap_set_for: Callable[[dict], str | None]
    live_step: Callable[[], int]
    apply: Callable[[Cycle], str]                                # writes the NEXT FULL version of the line; returns the id of the version it replaces (the rollback target)
    after_vs_before: Callable[[], Paired]                        # live paired check of the promoted full weights against the replaced ones
    rollback: Callable[[str], None]
    regenerate_serving_copy: Callable[[], None]                  # rebuild the llama.cpp decode copy of the live weights; serving only
    compressed_vs_full: Callable[[], Paired]
    publish_serving_copy: Callable[[], object]                   # -> (published: bool, why: str) (None = published)
    serving_works: Callable[[], tuple] = lambda: (False, "no smoke test configured: nothing is published blind")   # the copy must really answer (start it, ask it, check the answer)
    head_accuracy: Callable[[], dict] = lambda: {}               # the head on the LIVE body: {"heldout": (acc, n), "heldout2": (acc, n)}
    log: Callable[[str], None] = lambda s: None
    promote_pending: Callable[[], None] | None = None             # hosts that write the candidate first and make it live only after every gate (apply() does not promote)
    cache_id: Callable[[dict], str] | None = None                # names what a scan was measured on (donor, line step, windows): a different one never reuses its numbers
    head_accuracy_pending: Callable[[], dict] | None = None      # such a host must measure the head on the CANDIDATE: the live body is still the parent, so measuring it twice approves blind

def _load(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"history": [], "donors": [], "done_donors": [], "reading_pending": 0, "last_donor_at": 0, "in_flight": None}


def _save(path: str, state: dict) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path) or ".")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False)
    os.replace(tmp, path)                                        # atomic: a kill never leaves half a state file


def _retry_later(out: dict) -> bool:
    """A candidate that passed every gate but was refused only because of timing (too soon after the last promotion, the weekly limit) is tried again later."""
    r = str(out.get("reason", ""))
    return out.get("decision") == "candidate" and not out.get("promoted") and (r.startswith("too soon") or r.startswith("the weekly promotion limit"))


def tick(state_path: str, ledger_path: str, host: Host, order: StandingOrder | None = None, policy: Policy | None = None, env: dict | None = None, now: float | None = None, dry_run: bool = False,
         stop: Callable[[], bool] | None = None) -> dict:
    """One step of Sham Pro's self-training. Resumes by itself: an interrupted cycle is simply measured again (it changed nothing), so no manual restart is ever needed."""
    order, policy = order or StandingOrder(), policy or Policy()
    ok, place = cycle_allowed(env)
    if not ok:
        return {"did": "nothing", "why": place}
    research = place.startswith("research") or dry_run                # dry run: the whole gate runs and is recorded; nothing is applied, nothing promoted
    now = now or time.time()
    state = _load(state_path)
    work = (state.get("in_flight") or {}).get("work") or choose_work(state, order, now)
    if not work:
        return {"did": "nothing", "why": "no work is due"}
    state["in_flight"] = {"work": work, "at": now}
    _save(state_path, state)
    base = host.live_step()
    c = run_cycle(work["kind"] + (":" + work["donor"] if work.get("donor") else ""), host.layers_for(work), host.evaluate_for(work), host.guard_sets(), policy, host.gap_set_for(work),
                  cache=(cache := dict((state.get("scan_cache") or {}).get(cid := (host.cache_id(work) if host.cache_id else ""), {})) if host.cache_id else None), stop=stop)
    if c.decision == "partial":                                      # nothing is decided yet: the source stays in flight and no verdict is written to the ledger
        state["scan_cache"] = {cid: cache} if host.cache_id else {}
        _save(state_path, state)
        publish_status(state_path, ledger_path)
        return {"did": "cycle", "decision": c.decision, "reason": c.reason, "promoted": False}
    state.pop("scan_cache", None)
    out: dict = {"did": "cycle", "decision": c.decision, "reason": c.reason, "promoted": False}
    extra: dict = {}
    if c.decision == "candidate" and is_stale(base, host.live_step()):
        c.decision, c.reason = "no-change", "the line moved during the cycle: re-run on the new head"
        out.update(decision=c.decision, reason=c.reason)
        state["in_flight"] = {"work": work, "at": now}                  # kept: the next tick measures it again on the new head
    else:
        state["in_flight"] = None
    if c.decision == "candidate" and research:
        out["reason"] = "the gate PASSED; not applied (dry run / research: no publish target for the new weights)"
        extra["gate_passed_not_applied"] = True
    if c.decision == "candidate" and not research:
        go, why = should_promote(c, order, state.get("history", []), now)
        out["reason"] = why if not go else c.reason
        if go:
            head_before = host.head_accuracy()
            rollback_to = host.apply(c)
            bad, bwhy = rollback_needed(host.after_vs_before(), policy)
            if not bad:
                measure_after = host.head_accuracy_pending if getattr(host, "promote_pending", None) is not None else host.head_accuracy
                if measure_after is None:
                    hok, hwhy = False, "the head gate cannot measure the candidate before it is live: a promotion is never approved blind"
                else:
                    hok, hwhy = head_ok(head_before, measure_after())
                bad, bwhy = (not hok), hwhy
            if bad:
                host.rollback(rollback_to)
                extra.update(rolled_back=True, rollback_reason=bwhy)
                out.update(decision="rolled-back", reason=bwhy)
            else:
                rec = {"promoted": True, "at": now, "candidate": c.source, "rollback_to": rollback_to, "lineage": LINEAGE,
                       "confirmed": {f"{l}:{f}": a for (l, f), a in c.confirmed.items()}}
                if getattr(host, "promote_pending", None) is not None:
                    host.promote_pending()
                host.regenerate_serving_copy()                           # serving export of the NEW full weights, every round
                sok, swhy = serving_ok(host.compressed_vs_full(), policy)
                works, wwhy = host.serving_works() if sok else (False, "not tried: the compressed copy did not pass its measure")
                published, pwhy = False, swhy if not sok else wwhy
                if sok and works:                                         # published ONLY when measured within its limit AND the copy really answers; "published" is never assumed
                    res = host.publish_serving_copy()
                    published, pwhy = res if isinstance(res, tuple) else (bool(res) if res is not None else True, "published")
                rec["serving"] = {"published": published, "why": pwhy, "measured": sok, "works": works}
                state.setdefault("history", []).append(rec)
                out.update(promoted=True, serving_published=published, serving_why=pwhy)
                extra.update(rec)
    if state.get("in_flight") is None and not research and not _retry_later(out):
        # the source is used up once its cycle reached a verdict (promoted, rolled back, no change, refused for good). Marking it only on promotion
        # made a donor or a reading that never helps come back on every tick forever (each tick a full 4B load) and kept every later donor waiting.
        if work["kind"] == "donor":
            state.setdefault("done_donors", []).append(work["donor"])
            state["last_donor_at"] = now
        else:
            state["reading_pending"] = 0
    with open(ledger_path, "a", encoding="utf-8") as f:
        f.write(ledger_line(c, extra) + "\n")
    _save(state_path, state)
    publish_status(state_path, ledger_path)
    return out


# ---------------------------------------------------------------- read-only status for the owner panel (Mini App is UI only: this is where the numbers come from)
def _read_ledger(ledger_path: str, limit: int = 200) -> list:
    rows: list = []
    try:
        with open(ledger_path, encoding="utf-8") as f:
            for line in f:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        return []
    return rows[-limit:]


def status_summary(state_path: str, ledger_path: str, now: float | None = None) -> dict:
    """What the owner panel shows for THIS model: the current version of its line, the last round, the acceptance numbers and the round history. Read-only; changes nothing."""
    now = now or time.time()
    state = _load(state_path)
    rows = _read_ledger(ledger_path)
    history = [h for h in state.get("history", []) if h.get("promoted")]

    def row(r: dict) -> dict:
        fin = r.get("final") or {}
        return {"at": r.get("started"), "source": r.get("source"), "decision": "rolled-back" if r.get("rolled_back") else r.get("decision"),
                "reason": str(r.get("rollback_reason") or r.get("reason") or "")[:240], "promoted": bool(r.get("promoted")),
                "mean_diff": fin.get("mean_diff"), "se": fin.get("se"), "verdict": fin.get("verdict"),
                "guards_ok": all(g.get("mean_diff", 0) <= g.get("limit", 0) for g in (r.get("guards") or {}).values()) if r.get("guards") else None,
                "novelty": (r.get("novelty") or {}).get("verdict"),
                "serving_published": (r.get("serving") or {}).get("published")}

    rounds = [row(r) for r in rows]
    return {"model": MODEL, "lineage": LINEAGE, "version": len(history), "generated_at": now,
            "rounds": len(rows), "promoted": sum(1 for r in rounds if r["promoted"]), "rolled_back": sum(1 for r in rounds if r["decision"] == "rolled-back"),
            "no_change": sum(1 for r in rounds if r["decision"] == "no-change"),
            "last_round": rounds[-1] if rounds else None, "last_promotion_at": max((h["at"] for h in history), default=None),
            "history": rounds[-20:], "in_flight": bool(state.get("in_flight")), "reading_pending": state.get("reading_pending", 0),
            "donors_done": len(state.get("done_donors", [])), "donors_queued": max(0, len(state.get("donors", [])) - len(state.get("done_donors", [])))}


def publish_status(state_path: str, ledger_path: str, out_path: str | None = None) -> str:
    """Writes `status.json` beside the state file (atomic). Never raises: the panel's number must not be able to break a training round."""
    out = out_path or os.path.join(os.path.dirname(state_path) or ".", "status.json")
    try:
        _save(out, status_summary(state_path, ledger_path))
    except Exception:
        pass
    return out
