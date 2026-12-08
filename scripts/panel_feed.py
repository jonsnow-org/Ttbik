#!/usr/bin/env python3
"""Builds feed.json for the Mini App owner panel (src/lib/panelFeed.ts reads it from the public branch `panel-data`).
Runs inside GitHub Actions with the run's own GITHUB_TOKEN (never expires, unlike the panel's personal token). Read only: it lists workflow runs and keeps the status lines of three logs."""
import json
import os
import re
import subprocess
import sys

REPO = os.environ.get("GITHUB_REPOSITORY", "jonsnow-org/Ttbik")
WATCHED = ["sham-restarter.yml", "sham-kaggle-inspect.yml", "sham-trainer-status.yml", "sham-cpu-trainer.yml", "sham-decoder-refine.yml", "sham-self-update-auto.yml"]
NOTEBOOK = re.compile(r"^(دفتر \d+|Nova 1:|status: |=====|المسارات|عدد الدفاتر)")
STUDIO = re.compile(r"(\[studio-guard\]|^[\w.-]+:\s*\{)")


def gh(path: str, raw: bool = False) -> str:
    cmd = ["gh", "api", "--allow-escape-sequences", path] if not raw else ["gh", "api", "--allow-escape-sequences", path, "-H", "Accept: application/vnd.github+json"]       # job logs carry ANSI colour codes: gh refuses them without this flag
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        print(f"gh api {path.split('?')[0]} failed ({r.returncode}): {r.stderr.strip()[:200]}", file=sys.stderr)
    return r.stdout if r.returncode == 0 else ""


def runs(wf: str, success: bool = False) -> list[dict]:
    out = gh(f"repos/{REPO}/actions/workflows/{wf}/runs?per_page=10{'&status=success' if success else ''}")
    try:
        return [{"id": x["id"], "created_at": x["created_at"], "status": x["status"], "conclusion": x.get("conclusion"), "event": x.get("event"), "html_url": x.get("html_url")} for x in json.loads(out).get("workflow_runs", [])]
    except ValueError:
        return []


def log_lines(run_id: int, keep) -> str:
    jobs = gh(f"repos/{REPO}/actions/runs/{run_id}/jobs")
    try:
        job = json.loads(jobs)["jobs"][0]["id"]
    except (ValueError, KeyError, IndexError):
        return ""
    text = gh(f"repos/{REPO}/actions/jobs/{job}/logs")
    kept = []
    for line in text.splitlines():
        line = re.sub(r"\x1b\[[0-9;]*m", "", line)
        bare = re.sub(r"^\S+Z\s", "", line).strip()
        if keep(bare):
            kept.append(line.strip())
    return "\n".join(kept[:200])


def main() -> int:
    feed = {"at": __import__("datetime").datetime.utcnow().isoformat() + "Z", "runs": {}, "logs": {}}
    for wf in WATCHED:
        feed["runs"][wf] = runs(wf)
    feed["runs"]["sham-trainer-status.yml?success"] = runs("sham-trainer-status.yml", success=True)
    for key, keep in (("sham-restarter.yml", NOTEBOOK.search), ("sham-kaggle-inspect.yml", NOTEBOOK.search), ("sham-trainer-status.yml?success", STUDIO.search)):
        latest = next((r for r in feed["runs"].get(key) or [] if r["status"] == "completed"), None)       # a run still in progress has no log to read yet
        if latest:
            feed["logs"][str(latest["id"])] = log_lines(latest["id"], keep)
    json.dump(feed, open(sys.argv[1] if len(sys.argv) > 1 else "feed.json", "w", encoding="utf-8"), ensure_ascii=False)
    print(f"feed: {sum(len(v) for v in feed['runs'].values())} runs, {len(feed['logs'])} logs")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
