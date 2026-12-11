"""Which body Sham Pro serves: the pristine Qwen3 body, or the trained lineage the Kaggle tools / media notebooks publish (dataset `sham-v2-checkpoint`).

The notebooks train low-rank adapters and media rows on the SAME donor (Qwen/Qwen3-1.7B) and publish a full checkpoint with a history (`v2_history.json`: what each session measured and whether the
measured gate accepted it). Owner 2026-12-10: we test, then apply directly; the measured gate is the test. A trained checkpoint is served only when, against the FIRST entry of its history (the donor before any
training), it is measurably better and nothing it must keep got worse:
  * the gate of its last session accepted it, on the same donor;
  * tool choice (40 fixed cases) is at least MIN_TOOL_GAIN right answers better, and every call is still well formed;
  * Arabic and English bits-per-byte are not worse than the donor's by more than BPB_SLACK (2%).
Otherwise the pristine body keeps serving. Pure functions here; `fetch_history` is the only network call."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

# 2026-12-11 (owner's hand-off): the trained lineage is the tools stage on the SERVED donor (kaggle_notebooks/sham_pro_4b_tools: Qwen3-4B-Instruct-2507, low-rank adapters, bfloat16).
# The old Qwen3-1.7B lineage (sham-v2-checkpoint) never beat its donor and cannot serve on the 4B body; its notebooks are paused (sham_restarter.PAUSED).
LINEAGE = "sham-pro-4b-tools-checkpoint"
# Owner 2026-12-10 (a better donor, then apply everything to it): Qwen3-4B-Instruct-2507 scored 67/80 against Qwen3-1.7B's 42/80 on the fixed 80-item eval (docs/DONOR_EVAL.md:
# Arabic 33 vs 16, Sham tool calls 15 vs 10), measured on ARM with 2 threads through llama.cpp, 3.4 GB peak. It is the donor now: a lineage trained on another donor never replaces it.
PRISTINE = "sham-pro-body-4b-q40"    # Qwen3-4B-Instruct-2507 built in Sham's class + its llama.cpp q4_0 file (build_body.py, checked against PyTorch): Q4_0 is repacked online by
                                     # llama.cpp for the N1's dotprod kernels, faster than q4_k_m at the same eval score (docs/DONOR_EVAL.md)
SAME_WEIGHTS = {"sham-pro-body-4b-q40": "sham-pro-body-4b-q4"}   # the same bf16 body with another llama.cpp file: the T-LDM head trained on one serves the other
DONOR = "Qwen/Qwen3-4B-Instruct-2507"
LINEAGE_DONOR = DONOR          # the donor the lineage trains on: it competes only with a pristine body of the same donor
# The previous donor body is the fallback the Oracle guards stage when the 4B body cannot be carried (hosting/oracle/run.sh body_off): there the old rule holds (its own trained lineage
# serves when it beats the 1.7B donor), so a fallback is exactly what served before the switch.
FALLBACK = "sham-pro-body-1p7b-q4"
DONOR_OF = {PRISTINE: DONOR, "sham-pro-body-4b-q4": DONOR, FALLBACK: "Qwen/Qwen3-1.7B"}
LINEAGE_GGUF = LINEAGE + "-gguf"      # the lineage's llama.cpp file, built by build_body.py kaggle:<LINEAGE> <LINEAGE>-gguf --gguf=q4_0, stamped with the step it was built from
MIN_TOOL_GAIN = 2
BPB_SLACK = 1.02


def adopt(history: list, donor: str = DONOR) -> tuple[bool, str, int]:
    """(serve the trained lineage?, why in one line, its step). `donor`: the donor of the pristine body it competes with; a lineage trained on another donor never serves."""
    if not history:
        return False, "no history", 0
    first, last = history[0], history[-1]
    step = int(last.get("step") or 0)
    if last.get("donor") != donor or first.get("donor") != donor:
        return False, f"trained on another donor ({last.get('donor')})", step
    if not (last.get("gate") or {}).get("ok"):
        return False, "the last session's gate did not accept it", step
    before, after = first.get("tools_before") or {}, last.get("tools_after") or {}
    if not before or not after:
        return False, "no tool measurement", step
    if after.get("valid") != after.get("cases"):
        return False, "some tool calls are not well formed", step
    if int(after.get("right", 0)) < int(before.get("right", 0)) + MIN_TOOL_GAIN:
        return False, f"tool choice {after.get('right')}/{after.get('cases')} is not {MIN_TOOL_GAIN} better than the donor's {before.get('right')}", step
    r0, r1 = first.get("reason_before") or {}, last.get("reason_after") or {}
    if r0 and r1 and int(r1.get("right", 0)) < int(r0.get("right", 0)):        # fixed arithmetic set (2026-12-11: 17 × 23 answered 401): never serve a body that got worse at it
        return False, f"arithmetic {r1.get('right')}/{r1.get('cases')} is worse than the donor's {r0.get('right')}", step
    a0, a1 = first.get("arabic_before") or {}, last.get("arabic_after") or {}
    if a0 and a1 and int(a1.get("right", 0)) < int(a0.get("right", 0)):        # one-word Arabic answers (2026-12-11: «الدمشق»): never serve a body that got worse at them
        return False, f"Arabic answers {a1.get('right')}/{a1.get('cases')} are worse than the donor's {a0.get('right')}", step
    b0, b1 = first.get("bpb_before") or {}, last.get("bpb_after") or {}
    for lang in ("ar", "en"):
        if lang in b0 and lang in b1 and float(b1[lang]) > float(b0[lang]) * BPB_SLACK:
            return False, f"{lang} bits/byte {float(b1[lang]):.4f} is worse than the donor's {float(b0[lang]):.4f}", step
    return True, f"tools {before.get('right')}→{after.get('right')}/{after.get('cases')}, step {step}", step


def fetch_history(env: dict | None = None) -> list:
    """The lineage's v2_history.json from Kaggle ([] when it cannot be read)."""
    tmp = Path(tempfile.mkdtemp(prefix="lineage_"))
    try:
        subprocess.run(["kaggle", "datasets", "download", "-d", f"jonsnowjonsnow/{LINEAGE}", "-f", "v2_history.json", "-p", str(tmp), "--unzip", "-q"],
                       check=True, capture_output=True, timeout=300, env=env)
        return json.loads((tmp / "v2_history.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return []


def gguf_matches(info: dict, step: int) -> bool:
    """The lineage's llama.cpp file is used only when it was built from exactly the step being served (an older file would decode another set of weights)."""
    return bool(info.get("gguf")) and int(info.get("lineage_step") or -1) == int(step)


def choose(env: dict | None = None, pristine: str = PRISTINE) -> tuple[str, str, str]:
    """(dataset to serve, a marker that changes when a better trained version appears, why). `pristine`: the body the guards staged (PRISTINE, or FALLBACK when switched off)."""
    if DONOR_OF.get(pristine, DONOR) != LINEAGE_DONOR:
        return pristine, pristine, f"the trained lineage is on {LINEAGE_DONOR}, not on this body's donor"
    ok, why, step = adopt(fetch_history(env), DONOR_OF.get(pristine, DONOR))
    return (LINEAGE, f"{LINEAGE}@{step}", why) if ok else (pristine, pristine, why)


if __name__ == "__main__":
    print(*choose(), sep="\n")
    sys.exit(0)
