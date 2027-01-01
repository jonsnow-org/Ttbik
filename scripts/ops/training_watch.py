"""Training goes on while nobody watches (owner 2027-01-01). Run from the restarter's tick (every few minutes, unlike GitHub's own late schedules):
a training workflow that has not run in its interval is started, and one whose last three finished runs all failed is written into ONE issue (GitHub mails the owner),
closed again when it recovers. Each workflow keeps its own pause variable: starting a paused one does nothing."""
from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime, timezone

# workflow -> hours without a run after which it is started (a little longer than its own schedule, which gets the first chance)
WATCHED = {"sham-merge-eval.yml": 7, "sham-collector.yml": 7, "sham-cpu-trainer.yml": 7, "sham-token-shards.yml": 7, "sham-decoder-refine.yml": 13,
           "sham-bank.yml": 26, "sham1-eval.yml": 26, "sham-self-update-auto.yml": 4, "training-scoreboard.yml": 13}
REPORT_ONLY = ("qalam-selfimprove.yml", "sham1-line-mirror.yml", "sham-site-reading.yml", "evolve-push.yml")      # started by the restarter itself
BAD = ("failure", "timed_out", "cancelled", "startup_failure")
TITLE = "تنبيه آلي: مهمة تدريب تفشل متتالية"
REF = "claude/free-services-marketplace-h6rwk2"


def due(runs: list[dict], now: datetime, hours: float) -> bool:
    if any(r["status"] != "completed" for r in runs):
        return False
    if not runs:
        return True
    last = datetime.fromisoformat(runs[0]["created_at"].replace("Z", "+00:00"))
    return (now - last).total_seconds() > hours * 3600


def broken(runs: list[dict]) -> bool:
    done = [r["conclusion"] for r in runs if r["status"] == "completed" and r["conclusion"] != "skipped"][:3]
    return len(done) == 3 and all(c in BAD for c in done)


def api(*args: str) -> object:
    out = subprocess.run(["gh", "api", *args], capture_output=True, text=True, timeout=60)
    if out.returncode:
        raise RuntimeError(out.stderr.strip()[-200:])
    return json.loads(out.stdout or "null")


def main() -> int:
    repo = os.environ["GITHUB_REPOSITORY"]
    now = datetime.now(timezone.utc)
    failing = []
    for name in (*WATCHED, *REPORT_ONLY):
        try:
            runs = api(f"repos/{repo}/actions/workflows/{name}/runs?per_page=8")["workflow_runs"]
            if broken(runs):
                failing.append(f"- `{name}`: آخر ثلاث تشغيلات انتهت دون نجاح ({runs[0]['html_url']})")
            if name in WATCHED and due(runs, now, WATCHED[name]):
                api("-X", "POST", f"repos/{repo}/actions/workflows/{name}/dispatches", "-f", f"ref={REF}")
                print(f"{name}: started (overdue)")
        except Exception as exc:  # noqa: BLE001 - one workflow that cannot be read never stops the rest
            print(f"{name}: not checked ({str(exc)[:160]})")
    try:
        opened = [i for i in api(f"repos/{repo}/issues?state=open&per_page=100") if i["title"] == TITLE and "pull_request" not in i]
        body = "يكتبها المراقب آليًّا، وتُغلق حين تعود المهمة تنجح.\n\n" + "\n".join(failing)
        if failing and not opened:
            api("-X", "POST", f"repos/{repo}/issues", "-f", f"title={TITLE}", "-f", f"body={body}")
        elif failing and opened[0]["body"] != body:
            api("-X", "PATCH", f"repos/{repo}/issues/{opened[0]['number']}", "-f", f"body={body}")
        elif opened and not failing:
            api("-X", "PATCH", f"repos/{repo}/issues/{opened[0]['number']}", "-f", "state=closed")
    except Exception as exc:  # noqa: BLE001
        print(f"issue not written ({str(exc)[:160]})")
    print(f"training watch: {len(failing)} failing")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
