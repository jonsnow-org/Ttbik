#!/usr/bin/env python3
"""Keep the owner's single free Lightning Studio awake and both services answering.

Run from GitHub Actions on a schedule, or by hand:

    LIGHTNING_API_KEY=... ONE_STUDIO_NAME=ecstatic-kirch-421 python ai-system/lightning/one_studio_keepalive.py

What it does, in order:
  1. resolves the Studio (explicit ONE_STUDIO_NAME, otherwise the one non-retired Studio in the teamspace),
  2. starts it when the free 4-hour session ended and it went to sleep,
  3. probes Nova (7860) and Sham Pro (7861) through their Gradio status call with the bearer token
     that already lives in the Studio's own 0600 file (no token is read from the environment or printed),
  4. when a service is down, pulls the repo, stages Sham Pro assets only if they are missing, and runs
     hosting/lightning-one-studio/publish_both.sh detached, then waits for both to answer again.

Free CPU only. It never deletes a Studio, never changes ports, and never stops a running process.
"""
from __future__ import annotations

import json
import os
import sys
import time

TEAMSPACE = os.environ.get("ONE_STUDIO_TEAMSPACE", "document-intelligence-upgrade-project").strip()
OWNER = os.environ.get("ONE_STUDIO_OWNER", "").strip()
STUDIO_NAME = os.environ.get("ONE_STUDIO_NAME", "").strip()
# Spaces that must never be woken or deployed into again.
RETIRED = {"nova-small-training"}
START_WAIT = int(os.environ.get("ONE_STUDIO_START_WAIT", "900") or 900)
READY_WAIT = int(os.environ.get("ONE_STUDIO_READY_WAIT", "3600") or 3600)
POLL = int(os.environ.get("ONE_STUDIO_POLL", "60") or 60)

NOVA_TOKEN = "~/nova-lightning/nova.token"
NOVA_PATH = "/gradio_api/call/v2/status"
SHAM_TOKEN = "~/sham-pro-lightning/sham-pro.token"
SHAM_PATH = "/gradio_api/call/status"
LAUNCH = (
    "mkdir -p ~/one-studio; cd ~/Ttbik && git pull --ff-only >/dev/null 2>&1; "
    "flock -n ~/one-studio/launch.lock "
    "bash hosting/lightning-one-studio/publish_both.sh >> ~/one-studio/keepalive.log 2>&1"
)
STAGE_SHAM = (
    "cd ~/Ttbik && bash hosting/sham-pro-lightning/prepare_assets.sh "
    ">> ~/one-studio/keepalive.log 2>&1"
)


def say(message: str) -> None:
    print(f"[one-studio] {message}", flush=True)


def error(message: str) -> None:
    print(f"::error::{message}", flush=True)


def probe_command(port: int, token_file: str, path: str) -> str:
    """A single shell line whose last output is the HTTP status code of the Gradio status call."""
    return (
        f'token=$(cat {token_file} 2>/dev/null); '
        'curl -s -o /dev/null -w "%{http_code}" --max-time 20 '
        '-H "Authorization: Bearer $token" -H "Content-Type: application/json" '
        f'-d "{{}}" http://127.0.0.1:{port}{path}'
    )


def probe(studio, port: int, token_file: str, path: str) -> str:
    try:
        out = studio.run(probe_command(port, token_file, path))
    except Exception as exc:  # a dead Studio is reported, not raised
        return f"error:{type(exc).__name__}"
    lines = [line.strip() for line in str(out).splitlines() if line.strip()]
    return lines[-1] if lines else "empty"


def both_ready(studio) -> tuple[bool, bool]:
    return (
        probe(studio, 7860, NOVA_TOKEN, NOVA_PATH) == "200",
        probe(studio, 7861, SHAM_TOKEN, SHAM_PATH) == "200",
    )


def resolve_studio():
    from lightning_sdk import Studio, Teamspace

    teamspace = Teamspace(TEAMSPACE, org=OWNER) if OWNER else Teamspace(TEAMSPACE)
    if STUDIO_NAME:
        return Studio(name=STUDIO_NAME, teamspace=teamspace, create_ok=False)

    listed = getattr(teamspace, "studios", None)
    if callable(listed):
        listed = listed()
    rows = []
    for item in listed or []:
        name = str(getattr(item, "name", "") or "").strip()
        if name and name not in RETIRED:
            rows.append((name, str(getattr(item, "status", "") or "").strip()))
    say("studios in the teamspace: " + json.dumps(rows))
    if not rows:
        raise SystemExit(
            "no usable Studio in this teamspace; set the ONE_STUDIO_NAME variable to the Studio name"
        )
    running = [name for name, status in rows if status.lower() == "running"]
    return Studio(name=(running or [rows[0][0]])[0], teamspace=teamspace, create_ok=False)


def status_of(studio) -> str:
    try:
        return str(getattr(studio, "status", "") or "").strip()
    except Exception as exc:
        return f"unknown:{type(exc).__name__}"


def ensure_running(studio) -> None:
    state = status_of(studio)
    say(f"studio status: {state or 'unknown'}")
    if state.lower() == "running":
        return
    say("the free session ended and the Studio went to sleep; starting it again")
    studio.start()
    deadline = time.time() + START_WAIT
    while time.time() < deadline:
        time.sleep(15)
        state = status_of(studio)
        if state.lower() == "running":
            say("studio is running")
            return
    raise SystemExit(f"studio did not reach Running within {START_WAIT}s")


def wait_for_services(studio, nova: bool, sham: bool) -> tuple[bool, bool]:
    deadline = time.time() + READY_WAIT
    last = (nova, sham)
    while time.time() < deadline:
        time.sleep(POLL)
        last = both_ready(studio)
        say(f"probe: nova={'ok' if last[0] else 'down'} sham_pro={'ok' if last[1] else 'down'}")
        if last[0] and last[1]:
            return last
    return last


def summarise(payload: dict) -> None:
    text = "```json\n" + json.dumps(payload, indent=2) + "\n```\n"
    print(text)
    path = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if path:
        try:
            with open(path, "a", encoding="utf-8") as handle:
                handle.write("## Lightning one-studio keep-alive\n\n" + text)
        except OSError as exc:
            say(f"could not write the job summary: {type(exc).__name__}")


def run() -> int:
    if not os.environ.get("LIGHTNING_API_KEY", "").strip():
        error(
            "LIGHTNING_API_KEY is missing. Lightning account: Settings -> Keys -> Programmatic Login, "
            "then add LIGHTNING_API_KEY (and LIGHTNING_USER_ID when shown) as a repository secret."
        )
        return 2

    studio = resolve_studio()
    name = getattr(studio, "name", "") or STUDIO_NAME
    report = {"studio": name, "action": "none", "nova": None, "sham_pro": None}

    ensure_running(studio)
    time.sleep(20)
    nova, sham = both_ready(studio)
    report["nova"], report["sham_pro"] = nova, sham
    if nova and sham:
        say("both services already answer; nothing was started")
        summarise(report)
        return 0

    token = os.environ.get("MODELSCOPE_TOKEN", "").strip()
    if token:
        studio.set_env({"MODELSCOPE_TOKEN": token})
        say("ModelScope token stored in the Studio environment (value never printed)")

    if not sham:
        try:
            staged = studio.run(
                "test -s ~/sham-pro-lightning/assets/final_merged.pt && echo yes || echo no"
            )
        except Exception as exc:
            staged = f"unknown:{type(exc).__name__}"
        if "yes" not in str(staged):
            say("Sham Pro assets are missing; staging them from ModelScope")
            report["action"] = "stage_assets+launch"
            try:
                studio.run_and_detach(STAGE_SHAM, timeout=30)
            except Exception as exc:
                say(f"staging command could not be detached: {type(exc).__name__}")
        else:
            report["action"] = "launch"
    else:
        report["action"] = "launch"

    say("running hosting/lightning-one-studio/publish_both.sh inside the Studio")
    try:
        studio.run_and_detach(LAUNCH, timeout=30)
    except Exception as exc:
        error(f"could not start the launcher: {type(exc).__name__}")
        summarise(report)
        return 1

    nova, sham = wait_for_services(studio, nova, sham)
    report["nova"], report["sham_pro"] = nova, sham
    summarise(report)
    if nova and sham:
        return 0
    error("the Studio is awake but a service did not answer; read ~/one-studio/keepalive.log inside it")
    return 1


def selftest() -> int:
    """No network, no credentials: proves the probes and the launcher lines are what we think they are."""
    nova = probe_command(7860, NOVA_TOKEN, NOVA_PATH)
    sham = probe_command(7861, SHAM_TOKEN, SHAM_PATH)
    checks = {
        "nova_port": "127.0.0.1:7860" in nova,
        "nova_path": NOVA_PATH in nova,
        "sham_port": "127.0.0.1:7861" in sham,
        "sham_path": SHAM_PATH in sham,
        "token_from_file_only": "nova.token" in nova and "sham-pro.token" in sham,
        "no_token_env": "MODELSCOPE_TOKEN" not in nova + sham and "LIGHTNING_API_KEY" not in nova + sham,
        "launcher": "publish_both.sh" in LAUNCH,
        "retired": "nova-small-training" in RETIRED,
        "teamspace": TEAMSPACE == "document-intelligence-upgrade-project",
    }
    print(json.dumps(checks, indent=2))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    if "--selftest" in sys.argv[1:]:
        raise SystemExit(selftest())
    raise SystemExit(run())
