#!/usr/bin/env python3
"""One look at every training path (owner 2026-12-31: watch both models' training in every path). Read only: it pushes and changes nothing.

For each watched notebook: its Kaggle status, and for one that failed or was cancelled the last lines of its own log. Then Qalam's GitHub round (public release) and the two
served hosts (branch model-endpoints). A line starting with ⚠ needs somebody. A failure must never hide: the audio codec had died in every session before anyone read it."""
from __future__ import annotations

import json
import re
import sys
import time
import urllib.request

RAW = "https://raw.githubusercontent.com/jonsnow-org/Ttbik/model-endpoints"
LEDGER = "https://github.com/jonsnow-org/Ttbik/releases/download/qalam-state/selfimprove_ledger.jsonl"
_NOISE = re.compile(r"NbConvert|mistune|SyntaxWarning|re\.sub|^\s*[\^~]+\s*$|papermill|cells\[i\]|# Escape")
BAD = {"ERROR", "CANCEL_ACKNOWLEDGED", "CANCELLED"}
_SECRET = re.compile(r"(?i)(token|key|secret|password)([\"' :=]+)[A-Za-z0-9_\-]{12,}")


def tail(api, slug: str, lines: int = 25) -> list[str]:
    raw = api.kernels_logs(slug)
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
        text = "".join(str(x.get("data", x)) if isinstance(x, dict) else str(x) for x in data)
    except (ValueError, TypeError):
        text = str(raw)
    keep = [x for x in text.splitlines() if x.strip() and not _NOISE.search(x)]           # the notebook runner's own frames hid the real error
    return [_SECRET.sub(r"\1\2***", x.rstrip())[:220] for x in keep][-lines:]


def notebooks(api, slugs: list[str], log=print) -> int:
    bad = 0
    for slug in slugs:
        name = slug.split("/")[1]
        try:
            st = api.kernels_status(slug).status
            status = getattr(st, "name", str(st)).split(".")[-1].upper()
        except Exception as exc:  # noqa: BLE001 - a notebook not on the account yet is said, not fatal
            log(f"  {name}: no status ({type(exc).__name__})")
            continue
        log(f"{'⚠ ' if status in BAD else '  '}{name}: {status}")
        if status in BAD:
            bad += 1
            try:
                for line in tail(api, slug):
                    log("      " + line)
            except Exception as exc:  # noqa: BLE001
                log(f"      (its log could not be read: {type(exc).__name__})")
    return bad


def qalam_round(get, log=print) -> int:
    try:
        last = json.loads(get(LEDGER).decode("utf-8").strip().splitlines()[-1])
    except Exception as exc:  # noqa: BLE001
        log(f"⚠ qalam round ledger unreadable ({type(exc).__name__})")
        return 1
    hours = (time.time() - last.get("t", 0)) / 3600
    log(f"{'⚠ ' if hours > 12 else '  '}qalam last round: {last.get('decision')} {last.get('reason') or ''} | step {last.get('step_after')} | {hours:.1f} h ago")
    log("      " + " ".join(f"{d}={v:.3f}" for d, v in (last.get("loss_after") or {}).items()))
    return int(hours > 12)


def qalam_run(get, log=print) -> int:
    """The last finished GitHub round: a failed one is said (the ledger alone stays quiet about it for hours; two rounds died of memory before anyone saw)."""
    try:
        runs = json.loads(get("https://api.github.com/repos/jonsnow-org/Ttbik/actions/workflows/qalam-selfimprove.yml/runs?status=completed&per_page=1"))["workflow_runs"]
        if runs and runs[0].get("conclusion") != "success":
            log(f"⚠ qalam round run {runs[0]['id']} ({runs[0].get('created_at')}): {runs[0].get('conclusion')}")
            return 1
    except Exception as exc:  # noqa: BLE001
        log(f"  qalam round runs unreadable ({type(exc).__name__})")
    return 0


def hosts(get, log=print) -> int:
    bad = 0
    for model in ("sham1", "qalam"):
        try:
            d = json.loads(get(f"{RAW}/{model}.json?ts={int(time.time())}"))
            age = int(time.time() - d.get("t", 0))
            ok = d.get("phase") == "ready" and age < 900
            log(f"{'  ' if ok else '⚠ '}host {model}: {d.get('phase')} ({age} s ago)")
            bad += not ok
        except Exception as exc:  # noqa: BLE001
            log(f"⚠ host {model}: unreadable ({type(exc).__name__})")
            bad += 1
    return bad


def main() -> int:
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from sham_restarter import EXTRA_KERNELS
    from kaggle.api.kaggle_api_extended import KaggleApi
    api = KaggleApi()
    api.authenticate()

    def get(url: str) -> bytes:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "training-watch"}), timeout=60) as r:
            return r.read()

    print("== notebooks")
    bad = notebooks(api, sorted(EXTRA_KERNELS))
    print("== Qalam's GitHub round")
    bad += qalam_round(get) + qalam_run(get)
    print("== served hosts")
    bad += hosts(get)
    print(f"== {bad} thing(s) need somebody")
    return 0


if __name__ == "__main__":
    sys.exit(main())
