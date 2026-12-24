#!/usr/bin/env python3
"""Writes model-endpoints/lightning-site.json ({url, phase, t, host, rev}) for the gate (cloudflare/site-gate REGISTRY_ORIGINS lightning=lightning-site).
The gate uses the address only while phase is "ready" and the record is under 10 minutes old. Usage: publish.py <url> <phase> <rev> [name]
(name: lightning-site, or lightning-media for the media engine read by src/lib/mediaFrontDoor.ts)"""
import base64, json, os, re, sys, time, urllib.request

REPO = os.environ.get("GITHUB_REPOSITORY", "jonsnow-org/ttbik")


def main() -> int:
    token = os.environ.get("GITHUB_TOKEN", "")
    if not token or len(sys.argv) < 4:
        return 1
    url, phase, rev = sys.argv[1], sys.argv[2], sys.argv[3]
    name = sys.argv[4] if len(sys.argv) > 4 and sys.argv[4] in ("lightning-site", "lightning-media") else "lightning-site"
    rec = {"url": url, "phase": phase, "t": int(time.time()), "host": "lightning", "rev": rev[:12]}
    # the last lines of the script's own log (and, while it is not ready, the server's or engine's: once ready they could hold users' requests), so a copy that stays "starting" says why without the Studio report.
    # Long runs of letters and digits are masked and each line is cut, as in report.py: no value of the settings can leave this way.
    note = os.environ.get("NOTE", "")
    if note:
        rec["note"] = [re.sub(r"[A-Za-z0-9_\-+/=:]{28,}", "<masked>", l)[:160] for l in note.splitlines() if l.strip()][-8:]
    api = f"https://api.github.com/repos/{REPO}/contents/{name}.json"
    h = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "User-Agent": "sham-ai-studio"}
    # 2026-12-24: the studio's log said only "publish failed" (five times in one morning) and the cause was swallowed. Now: up to three tries, each with a freshly read sha
    # (a stale sha is a 409/422 on the contents API), and the reason (HTTP code or error class, never a token) goes to stderr, which site.sh writes into its own log.
    why = "no attempt"
    for attempt in range(3):
        sha = ""
        try:
            sha = json.loads(urllib.request.urlopen(urllib.request.Request(api + f"?ref=model-endpoints&_={int(time.time())}", headers=h), timeout=20).read()).get("sha", "")
        except Exception as e:  # noqa: BLE001
            why = f"read sha: {type(e).__name__} {getattr(e, 'code', '')}"
        data = {"message": f"{name} {phase}", "branch": "model-endpoints", "content": base64.b64encode(json.dumps(rec).encode()).decode()}
        if sha:
            data["sha"] = sha
        try:
            urllib.request.urlopen(urllib.request.Request(api, data=json.dumps(data).encode(), method="PUT", headers={**h, "Content-Type": "application/json"}), timeout=30)
            return 0
        except Exception as e:  # noqa: BLE001
            why = f"put: {type(e).__name__} {getattr(e, 'code', '')}"
            if getattr(e, "code", 0) in (401, 403, 404):          # not a race: another try cannot help
                break
            time.sleep(2 + attempt * 3)
    print(f"publish.py: {why}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
