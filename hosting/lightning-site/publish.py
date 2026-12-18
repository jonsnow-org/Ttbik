#!/usr/bin/env python3
"""Writes model-endpoints/lightning-site.json ({url, phase, t, host, rev}) for the gate (cloudflare/site-gate REGISTRY_ORIGINS lightning=lightning-site).
The gate uses the address only while phase is "ready" and the record is under 10 minutes old. Usage: publish.py <url> <phase> <rev> [name]
(name: lightning-site, or lightning-media for the media engine read by src/lib/mediaFrontDoor.ts)"""
import base64, json, os, sys, time, urllib.request

REPO = os.environ.get("GITHUB_REPOSITORY", "jonsnow-org/ttbik")


def main() -> int:
    token = os.environ.get("GITHUB_TOKEN", "")
    if not token or len(sys.argv) < 4:
        return 1
    url, phase, rev = sys.argv[1], sys.argv[2], sys.argv[3]
    name = sys.argv[4] if len(sys.argv) > 4 and sys.argv[4] in ("lightning-site", "lightning-media") else "lightning-site"
    rec = {"url": url, "phase": phase, "t": int(time.time()), "host": "lightning", "rev": rev[:12]}
    api = f"https://api.github.com/repos/{REPO}/contents/{name}.json"
    h = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "User-Agent": "sham-ai-studio"}
    sha = ""
    try:
        sha = json.loads(urllib.request.urlopen(urllib.request.Request(api + "?ref=model-endpoints", headers=h), timeout=20).read()).get("sha", "")
    except Exception:  # noqa: BLE001
        pass
    data = {"message": f"{name} {phase}", "branch": "model-endpoints", "content": base64.b64encode(json.dumps(rec).encode()).decode()}
    if sha:
        data["sha"] = sha
    try:
        urllib.request.urlopen(urllib.request.Request(api, data=json.dumps(data).encode(), method="PUT", headers={**h, "Content-Type": "application/json"}), timeout=30)
        return 0
    except Exception:  # noqa: BLE001
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
