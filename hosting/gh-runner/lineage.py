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

LINEAGE = "sham-v2-checkpoint"
PRISTINE = "sham-pro-body-1p7b-q4"   # same Qwen3-1.7B body in Sham's class + its llama.cpp q4_k_m file (2026-12-10)
DONOR = "Qwen/Qwen3-1.7B"
LINEAGE_GGUF = "sham-v2-checkpoint-gguf"      # the lineage's llama.cpp file, built by build_body.py kaggle:sham-v2-checkpoint, stamped with the step it was built from
MIN_TOOL_GAIN = 2
BPB_SLACK = 1.02


def adopt(history: list) -> tuple[bool, str, int]:
    """(serve the trained lineage?, why in one line, its step)."""
    if not history:
        return False, "no history", 0
    first, last = history[0], history[-1]
    step = int(last.get("step") or 0)
    if last.get("donor") != DONOR or first.get("donor") != DONOR:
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


def choose(env: dict | None = None) -> tuple[str, str]:
    """(dataset to serve, a marker that changes when a better trained version appears, why)."""
    ok, why, step = adopt(fetch_history(env))
    return (LINEAGE, f"{LINEAGE}@{step}", why) if ok else (PRISTINE, PRISTINE, why)


if __name__ == "__main__":
    print(*choose(), sep="\n")
    sys.exit(0)
