"""Sham's automatic self-update coordinator (owner's order 2026-12-01: run the whole cycle without anyone's intervention, so it continues even if the assistant is gone).

One TICK of a state machine, run by `.github/workflows/sham-self-update-auto.yml` every 30 minutes. Each tick reads the state (a JSON file on the branch `sham-self-update-state`), looks at the
runs of `sham-transplant-trial` it started earlier (found by their tag in the run name), and moves ONE donor one stage forward:

  scan     k parallel read-only runs, every (layer, family, alpha) blended into the head at a tiny alpha, PAIRED against the head on frozen windows 0..511
  select   per (layer, family) the best alpha that is BETTER beyond the corrected band AND at least MIN_GAIN lower loss (a detectable but useless change is not a win)
  confirm  the selection re-measured on windows 512..1535 that selection never saw; only components that are BETTER again survive (winner's-curse guard)
  compose  the survivors applied together to one copy, tested ONCE on windows 1536+; the run itself publishes the NEXT VERSION of the live line only if that verdict is BETTER and the line
           did not move meanwhile (the previous Kaggle version is the rollback). Nothing is applied otherwise.
  sync     after a live update: `sham-modelscope` pushes the weights to the Studio that serves the bot and the Mini App.
Donors: the queue in the state (Sham's own training lines ONLY — owner 2026-12-30: Sham 1 is original, no outside donor). One donor at a time; a failed run is retried once, then the donor is recorded as failed and the next starts.
Never distillation, never a whole-model replacement, no secret is printed (the coordinator only calls the GitHub REST API through `gh`). The decisions are pure functions, unit-tested.
"""
from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import time

REPO = os.environ.get("GITHUB_REPOSITORY", "jonsnow-org/ttbik")
BASE_BRANCH = "claude/free-services-marketplace-h6rwk2"
STATE_BRANCH = "sham-self-update-state"
STATE_PATH = "state.json"
WORKFLOW = "sham-transplant-trial.yml"
ALPHAS = "0.02,0.05,0.1"          # sham-checkpoint's MLP gains were still growing at 0.05 (2026-12-01): the grid must reach past the best value
MIN_GAIN = 1e-4
MAX_COMPONENTS = 12
CHUNK = 7
N_LAYERS = 21
DEFAULT_QUEUE = [
    {"id": "sham-cpu-track-checkpoint-v2", "kind": "line"},
    {"id": "sham-research-track-checkpoint-v2", "kind": "line"},
    {"id": "sham-checkpoint", "kind": "line"},
    {"id": "sham-chat-checkpoint", "kind": "line"},
    {"id": "sham-multimodal-checkpoint", "kind": "line"},
]
HF_REPAIR_STEPS = "60"          # a short training of the donor's pieces alone, before they are measured
# Owner 2027-01-02: outside donors are SEARCHED for (sham_donor_search.py), never named here; each is taken apart, repaired and measured before any merge.
HEAD_DIM, HEAD_GROUP = 64, 3    # Sham 1's line: d768, 12 heads, 4 key/value groups (the trial itself re-reads the real config and skips what does not fit)
DONORS_PER_ROUND = 2
LINE_RE = re.compile(r"layer\s+(\d+)\s+(mlp|attn)\s+alpha\s+([0-9.]+)\s*: diff\s+([+-][0-9.]+) \(SE\s+([0-9.]+).*-> (BETTER|WORSE|no detectable change)")


# ---- pure decisions (unit-tested) -------------------------------------------------------------------------------------------------------------------------------------------------------------
def parse_tests(log: str) -> list:
    """-> [{"layer": 0-based, "family", "alpha", "diff", "se", "verdict"}] from a frozen-scan log (the printed layer number is 1-based)."""
    out = []
    for m in LINE_RE.finditer(log):
        out.append({"layer": int(m.group(1)) - 1, "family": m.group(2), "alpha": m.group(3), "diff": float(m.group(4)), "se": float(m.group(5)), "verdict": m.group(6)})
    return out


def select(tests: list, min_gain: float = MIN_GAIN, limit: int = MAX_COMPONENTS) -> list:
    """Per (layer, family): the most negative diff among BETTER tests that also gain at least min_gain. The best `limit` overall."""
    best: dict = {}
    for t in tests:
        if t["verdict"] != "BETTER" or t["diff"] > -min_gain:
            continue
        k = (t["layer"], t["family"])
        if k not in best or t["diff"] < best[k]["diff"]:
            best[k] = t
    return sorted(best.values(), key=lambda t: t["diff"])[:limit]


def survivors(selected: list, confirm_tests: list) -> list:
    """A selected component survives only if the SAME (layer, family, alpha) is BETTER again on windows it never saw."""
    ok = {(t["layer"], t["family"], t["alpha"]) for t in confirm_tests if t["verdict"] == "BETTER" and t["diff"] < 0}
    return [t for t in selected if (t["layer"], t["family"], t["alpha"]) in ok]


def compose_spec(items: list) -> str:
    return ",".join(f"{t['layer']}:{t['family']}:{t['alpha']}" for t in items)


def compose_outcome(log: str) -> dict:
    """What a compose run did: the verdict on unseen windows and whether the live line was updated."""
    v = re.search(r"COMPOSE verdict[^:]*: (BETTER|WORSE|no detectable change) \(diff ([+-][0-9.]+)", log)
    g = "GUARD-FAILED" in log
    return {"verdict": "GUARD-FAILED" if g else (v.group(1) if v else ""), "diff": float(v.group(2)) if v else None, "applied": "live line updated:" in log and "ROLLED BACK automatically" not in log,
            "moved": "the live line moved" in log, "rolled_back": "ROLLED BACK automatically" in log}


def layer_chunks(n_layers: int = N_LAYERS, size: int = CHUNK) -> list:
    return [",".join(str(i) for i in range(a, min(a + size, n_layers))) for a in range(0, n_layers, size)]


def trial_inputs(donor: dict, layers: str, alphas: str, offset: int, windows: int, tag: str, compose: str = "", apply_live: bool = False) -> dict:
    d = {"probe": "3", "frozen": "1", "wiring": "dense", "repair_steps": "0", "graft": "0", "layers": layers, "alphas": alphas, "frozen_offset": str(offset),
         "frozen_windows": str(windows), "tag": tag}
    if donor["kind"] == "line":
        d["donor_dataset"] = donor["id"]
        d["donors"] = "none"
    else:
        d["donors"] = donor["id"]
        d["repair_steps"] = HF_REPAIR_STEPS
    if compose:
        d["compose"] = compose
        d["frozen"] = "0"
        if apply_live:
            d["apply_live"] = "1"
    return d


def next_step(state: dict, runs: list) -> str:
    """The pure part of a tick: given the donor's stage and the status of its runs -> one of wait | advance | retry | fail."""
    if not runs:
        return "advance"
    if any(r["status"] != "completed" for r in runs):
        return "wait"
    bad = [r for r in runs if r["conclusion"] != "success"]
    if not bad:
        return "advance"
    return "fail" if state.get("retried") else "retry"


# ---- GitHub through `gh api` (REST only) -------------------------------------------------------------------------------------------------------------------------------------------------------
def gh(*args: str, check: bool = True) -> str:
    r = subprocess.run(["gh", "api", *args], capture_output=True, text=True, timeout=120)
    if r.returncode and check:
        raise RuntimeError(f"gh api {' '.join(args[:2])} failed: {r.stderr.strip()[:300]}")
    return r.stdout


def load_state() -> tuple:
    out = gh(f"repos/{REPO}/contents/{STATE_PATH}?ref={STATE_BRANCH}", check=False)
    if not out.strip() or '"message"' in out[:40]:
        sha = json.loads(gh(f"repos/{REPO}/git/ref/heads/{BASE_BRANCH}"))["object"]["sha"]
        gh("-X", "POST", f"repos/{REPO}/git/refs", "-f", f"ref=refs/heads/{STATE_BRANCH}", "-f", f"sha={sha}", check=False)
        return {"queue": [dict(d) for d in DEFAULT_QUEUE], "current": None, "history": []}, None
    j = json.loads(out)
    return json.loads(base64.b64decode(j["content"]).decode()), j["sha"]


def save_state(state: dict, sha) -> None:
    body = base64.b64encode(json.dumps(state, ensure_ascii=False, indent=1).encode()).decode()
    args = ["-X", "PUT", f"repos/{REPO}/contents/{STATE_PATH}", "-f", "message=sham self-update state", "-f", f"content={body}", "-f", f"branch={STATE_BRANCH}"]
    if sha:
        args += ["-f", f"sha={sha}"]
    gh(*args)


def studio_sync_enabled() -> bool:
    """ModelScope deployment is opt-in only; both owner accounts are blocked (2026-12-02)."""
    return os.environ.get("MODELSCOPE_DEPLOY_ENABLED", "").strip() == "1"


def dispatch(workflow: str, inputs: dict) -> None:
    args = ["-X", "POST", f"repos/{REPO}/actions/workflows/{workflow}/dispatches", "-f", f"ref={BASE_BRANCH}"]
    for k, v in inputs.items():
        args += ["-f", f"inputs[{k}]={v}"]
    gh(*args)


def runs_with_tag(workflow: str, tag: str) -> list:
    out = json.loads(gh(f"repos/{REPO}/actions/workflows/{workflow}/runs?per_page=60"))
    return [{"id": r["id"], "status": r["status"], "conclusion": r["conclusion"], "title": r["display_title"]} for r in out["workflow_runs"] if tag in (r["display_title"] or "")]


def run_log(run_id: int) -> str:
    """The run's result text: the `sham-result` annotation (REST, small) first; the job log is only a fallback, because downloading logs hit 503 'Egress is over the account limit' (2026-12-01).
    Raises when neither can be read: an unreadable run must never look like 'nothing beat the head'."""
    jobs = json.loads(gh(f"repos/{REPO}/actions/runs/{run_id}/jobs"))["jobs"]
    if not jobs:
        return ""
    jid = jobs[0]["id"]
    try:
        notes = json.loads(gh(f"repos/{REPO}/check-runs/{jid}/annotations?per_page=50"))
        text = "\n".join(n.get("message", "") for n in notes if "sham-result" in (n.get("title") or ""))
        if text.strip():
            return text
    except Exception:                                                       # noqa: BLE001
        pass
    last = ""
    for attempt in range(6):                                              # the log store answers 503 "Egress is over the account limit" in bursts: wait and ask again
        try:
            try:
                return gh("--allow-escape-sequences", f"repos/{REPO}/actions/jobs/{jid}/logs")   # the runner's newer gh refuses output holding terminal escape sequences (job logs carry colour codes) unless told
            except RuntimeError as e1:
                if "unknown flag" not in str(e1):
                    raise
                return gh(f"repos/{REPO}/actions/jobs/{jid}/logs")                                 # an older gh has no such flag and no such refusal
        except RuntimeError as e:
            last = str(e)
            time.sleep(45)
    raise RuntimeError(last)


def head_moving() -> bool:
    """True while an earlier compose run is still in flight (never two writers at once)."""
    out = json.loads(gh(f"repos/{REPO}/actions/workflows/{WORKFLOW}/runs?per_page=30&status=in_progress"))
    return any("compose" in (r["display_title"] or "") for r in out["workflow_runs"])


def finish(state: dict, note: str) -> None:
    c = state["current"]
    state["history"].append({"donor": c["donor"]["id"], "note": note, "at": int(time.time()), "stage": c["stage"]})
    state["history"] = state["history"][-60:]
    state["current"] = None


def add_found_donors(state: dict, discover=None) -> None:
    """New compatible donors go to the front of the queue; a hub that cannot be reached leaves the round as it is and the search is tried again."""
    if discover is None:
        from sham_donor_search import discover
    try:
        found = discover(HEAD_DIM, HEAD_GROUP, exclude=state.get("donors_tried", []), limit=DONORS_PER_ROUND)
    except Exception as exc:  # noqa: BLE001
        print(f"donor search failed: {type(exc).__name__}: {str(exc)[:160]}", flush=True)
        return
    if not found:
        return
    state["searched"] = True
    queued = {q["id"] for q in state["queue"]}
    state["queue"][:0] = [{"id": f["id"], "kind": "hf"} for f in found if f["id"] not in queued]
    print("donor search found: " + ", ".join(f"{f['id']} ({f['fit']})" for f in found), flush=True)


def tick(state: dict) -> str:
    cur = state.get("current")
    if not cur:
        if not state["queue"]:
            state["queue"] = [dict(d) for d in DEFAULT_QUEUE]          # a full round is done: start the next (each donor is re-measured on the new head; blends accumulate only where they still win)
            state["searched"] = False
        if not state.get("searched"):                                   # once per round of the queue
            add_found_donors(state)
        donor = state["queue"].pop(0)
        if donor["kind"] == "hf":
            state.setdefault("donors_tried", []).append(donor["id"])      # measured once: the next search brings new ones
        stamp = time.strftime("%m%d%H%M")
        cur = state["current"] = {"donor": donor, "stage": "scan", "tag": f"auto-{stamp}-{donor['id'].split('/')[-1][:24]}-scan", "retried": False}
        for chunk in layer_chunks():
            dispatch(WORKFLOW, trial_inputs(donor, chunk, ALPHAS, 0, 512, cur["tag"]))
        return f"started scan of {donor['id']}"
    runs = runs_with_tag(WORKFLOW, cur["tag"])
    act = next_step(cur, runs)
    if act == "wait":
        return f"waiting: {cur['donor']['id']} {cur['stage']} ({sum(r['status'] == 'completed' for r in runs)}/{len(runs)} runs done)"
    if act == "fail":
        finish(state, "failed twice")
        return "donor failed twice; next donor on the next tick"
    if act == "retry":
        cur["retried"] = True
        cur["tag"] += "r"
        redo = cur.get("redo") or {}
        if cur["stage"] == "scan":
            for chunk in layer_chunks():
                dispatch(WORKFLOW, trial_inputs(cur["donor"], chunk, ALPHAS, 0, 512, cur["tag"]))
        elif cur["stage"] == "confirm":
            dispatch(WORKFLOW, trial_inputs(cur["donor"], redo["layers"], redo["alphas"], 512, 1024, cur["tag"]))
        elif cur["stage"] == "compose":
            dispatch(WORKFLOW, trial_inputs(cur["donor"], redo["layers"], redo["alphas"], 1536, 512, cur["tag"], redo["spec"], True))
        return f"retrying {cur['stage']}"
    donor = cur["donor"]
    if cur["stage"] == "scan":
        tests = [t for r in runs for t in parse_tests(run_log(r["id"]))]
        if not tests:                                           # nothing parsed is a failure to read, not a result
            cur["empty"] = cur.get("empty", 0) + 1
            if cur["empty"] < 3:
                return f"scan logs held no test lines (attempt {cur['empty']}); will read again"
            finish(state, "scan logs held no test lines three times")
            return "scan unreadable; donor skipped"
        sel = select(tests)
        cur["scanned"] = len(tests)
        if not sel:
            finish(state, f"no component beat the head by >= {MIN_GAIN} ({len(tests)} tests)")
            return f"{donor['id']}: nothing selected"
        cur.update(stage="confirm", selected=sel, retried=False, tag=cur["tag"].replace("-scan", "") + "-confirm")
        layers = ",".join(str(x) for x in sorted({t["layer"] for t in sel}))
        alphas = ",".join(sorted({t["alpha"] for t in sel}))
        cur["redo"] = {"layers": layers, "alphas": alphas}
        dispatch(WORKFLOW, trial_inputs(donor, layers, alphas, 512, 1024, cur["tag"]))
        return f"selected {len(sel)}; confirming"
    if cur["stage"] == "confirm":
        tests = [t for r in runs for t in parse_tests(run_log(r["id"]))]
        if not tests:
            cur["empty"] = cur.get("empty", 0) + 1
            if cur["empty"] < 3:
                return f"confirm logs held no test lines (attempt {cur['empty']}); will read again"
            finish(state, "confirm logs held no test lines three times")
            return "confirm unreadable; donor skipped"
        keep = survivors(cur["selected"], tests)
        if not keep:
            finish(state, f"selection did not replicate ({len(cur['selected'])} selected)")
            return f"{donor['id']}: selection did not replicate"
        if head_moving():
            return "another compose is running; waiting"
        spec = compose_spec(keep)
        layers = ",".join(str(x) for x in sorted({t["layer"] for t in keep}))
        cur.update(stage="compose", retried=False, spec=spec, tag=cur["tag"].replace("-confirm", "") + "-compose", redo={"layers": layers, "alphas": ALPHAS, "spec": spec})
        dispatch(WORKFLOW, trial_inputs(donor, layers, ALPHAS, 1536, 512, cur["tag"], spec, True))
        return f"composing {len(keep)} components and applying if BETTER"
    if cur["stage"] == "compose":
        res = compose_outcome("\n".join(run_log(r["id"]) for r in runs))
        if res["applied"]:
            if studio_sync_enabled():
                dispatch("sham-modelscope.yml", {})
                note = f"APPLIED to the Kaggle live line: {cur.get('spec')} (diff {res['diff']}); Studio sync explicitly enabled"
                result = "applied to Kaggle; Studio sync dispatched by explicit owner enablement"
            else:
                note = f"APPLIED to the Kaggle live line: {cur.get('spec')} (diff {res['diff']}); ModelScope Studio sync deferred because provider accounts are blocked"
                result = "applied to Kaggle; ModelScope sync deferred (provider blocked)"
            finish(state, note)
            return result
        finish(state, f"not applied: verdict {res['verdict'] or 'none'}{' (the line moved)' if res['moved'] else ''}")
        return "compose not applied"
    return "unknown stage"


def main() -> int:
    """One job stays alive for LOOP_MINUTES (default 330) and ticks every few minutes, then starts its own successor (workflow_dispatch by the job's token is allowed): the cycle never depends on GitHub's
    best-effort cron (its ticks came hours late on 2026-12-01) or on workflow_run. A failed tick is logged and retried after a pause; it never stops the loop."""
    end = time.time() + float(os.environ.get("LOOP_MINUTES", "0") or 0) * 60
    while True:
        try:
            state, sha = load_state()
            msg = tick(state)
            save_state(state, sha)
            print(time.strftime("%H:%M:%S"), msg, flush=True)
        except Exception as e:                                                       # noqa: BLE001
            msg = f"tick failed: {str(e)[:200]}"
            print(time.strftime("%H:%M:%S"), msg, flush=True)
            try:                                                              # leave the reason where anyone can read it (state.json), not only in a job log nobody can open
                state, sha = load_state()
                state["last_error"] = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "msg": msg}
                save_state(state, sha)
            except Exception:                                                  # noqa: BLE001
                pass
        if time.time() >= end - 300:
            break
        time.sleep(300 if msg.startswith(("waiting", "tick failed", "another compose", "scan logs", "confirm logs")) else 20)
    if end > time.time() - 600 and float(os.environ.get("LOOP_MINUTES", "0") or 0) > 0:
        try:
            dispatch("sham-self-update-auto.yml", {})
            print("successor started", flush=True)
        except Exception as e:                                                       # noqa: BLE001
            print(f"successor not started: {str(e)[:200]}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
