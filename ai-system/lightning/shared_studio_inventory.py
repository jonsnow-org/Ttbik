#!/usr/bin/env python3
"""Read-only inventory of the one approved free Lightning Studio.

This script never starts/stops the Studio, uploads/deletes files, kills processes,
prints file contents, or reads credentials from the remote filesystem.
"""
from __future__ import annotations

import os
import re
import shlex
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ai-system" / "lightning"))

TARGET_STUDIO = "fantastic-bronze-a104f"
TEAMSPACE_NAME = "document-intelligence-upgrade-project"
ORG_FALLBACK = "jonsnowx1r-lab-org"

def value(obj: Any, name: str, default: Any = None) -> Any:
    v = getattr(obj, name, None)
    if v is not None:
        return v
    if isinstance(obj, dict) and obj.get(name) is not None:
        return obj[name]
    return default

def resolve_exact_studio():
    from lightning_sdk import Studio, Teamspace
    from lightning_sdk.api.teamspace_api import TeamspaceApi

    client = TeamspaceApi()._client
    memberships = client.projects_service_list_memberships().memberships or []
    organizations = client.organizations_service_list_organizations().organizations or []
    org_by_id = {value(x, "id"): value(x, "name", "") for x in organizations}
    matches = []
    for membership in memberships:
        if value(membership, "name", "") != TEAMSPACE_NAME:
            continue
        project_id = value(membership, "project_id")
        if not project_id:
            continue
        spaces = client.cloud_space_service_list_cloud_spaces(project_id=project_id).cloudspaces or []
        for space in spaces:
            if value(space, "name", "") == TARGET_STUDIO:
                project = client.projects_service_get_project(project_id)
                org_name = org_by_id.get(value(project, "owner_id")) or ORG_FALLBACK
                matches.append((org_name, value(space, "status", "unknown"), value(space, "machine", "unknown")))
    if len(matches) != 1:
        raise RuntimeError(f"Expected exactly one existing {TARGET_STUDIO} in {TEAMSPACE_NAME}; found {len(matches)}. No Studio was created.")
    org_name, status, machine = matches[0]
    teamspace = Teamspace(name=TEAMSPACE_NAME, org=org_name)
    studio = Studio(name=TARGET_STUDIO, teamspace=teamspace, create_ok=False)
    return studio, str(status), str(machine), org_name

REMOTE = r'''set -Eeuo pipefail
printf '%s\n' '=== STUDIO IDENTITY (read-only) ==='
printf 'HOSTNAME=%s\n' "$(hostname)"
printf 'HOME=%s\n' "$HOME"
printf 'ARCH=%s\n' "$(uname -m)"
printf 'CPU_COUNT=%s\n' "$(nproc)"
printf '\n%s\n' '=== MEMORY ==='
free -h
printf '\n%s\n' '=== FILESYSTEMS ==='
df -hT "$HOME" /mnt/workspace 2>/dev/null || df -hT "$HOME"
printf '\n%s\n' '=== TOP-LEVEL DISK USAGE ==='
for root in "$HOME" /mnt/workspace; do
  if [[ -d "$root" ]]; then
    echo "-- $root"
    du -x -h -d 1 "$root" 2>/dev/null | sort -h | tail -n 45 || true
  fi
done
printf '\n%s\n' '=== MODEL / CHECKPOINT FILE INVENTORY (names and sizes only) ==='
python3 - <<'PY'
import os, re, time
from pathlib import Path

roots = [Path.home(), Path("/mnt/workspace")]
wanted_ext = {".pt", ".pth", ".gguf", ".safetensors", ".bin", ".onnx", ".zip", ".tar", ".gz"}
markers = ("sham", "nova", "model", "checkpoint", "tokenizer", "tldm", "motion", "codec", "media", "trainer", "llama")
private = re.compile(r"(^|/)(\.env(?:\.|$)|[^/]*(?:token|secret|credential|api[_-]?key)[^/]*)", re.I)
skip_dirs = {".git", "node_modules", "__pycache__", "venv", ".venv", ".cache/pip", ".npm"}
rows = []
for root in roots:
    if not root.exists():
        continue
    for base, dirs, files in os.walk(root, followlinks=False):
        rel_dir = os.path.relpath(base, root)
        depth = 0 if rel_dir == "." else rel_dir.count(os.sep) + 1
        dirs[:] = [d for d in dirs if d not in skip_dirs and depth < 6]
        for name in files:
            path = Path(base) / name
            rel = str(path)
            low = rel.lower()
            if private.search(rel):
                continue
            if path.suffix.lower() not in wanted_ext and not any(x in low for x in markers):
                continue
            try:
                st = path.stat()
                if not path.is_file():
                    continue
                rows.append((st.st_size, st.st_mtime, rel, path.suffix.lower()))
            except OSError:
                continue
rows.sort(reverse=True)
for size, mtime, path, ext in rows[:180]:
    print(f"FILE bytes={size} mtime_utc={time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(mtime))} type={ext or 'n/a'} path={path}")
print(f"INVENTORY_FILES_SHOWN={min(len(rows),180)} TOTAL_MATCHED={len(rows)}")
PY
printf '\n%s\n' '=== RELEVANT PROCESS INVENTORY (no environments or secrets) ==='
ps -eo pid=,comm=,args= | grep -Ei 'python|llama|sham|nova|gradio|train|motion' | grep -v grep | head -n 80 | sed -E 's/((token|secret|api[_-]?key)=)[^ ]+/\1[REDACTED]/Ig' || true
printf '\n%s\n' '=== READ-ONLY INVENTORY COMPLETE ==='
'''
def main() -> int:
    user_id = (os.environ.get("LIGHTNING_USER_ID") or "").strip()
    api_key = (os.environ.get("LIGHTNING_API_KEY") or "").strip()
    auth_token = (os.environ.get("LIGHTNING_AUTH_TOKEN") or "").strip()
    if not user_id or not (api_key or auth_token):
        print("BLOCKED: set LIGHTNING_USER_ID and either LIGHTNING_AUTH_TOKEN or LIGHTNING_API_KEY in private GitHub secrets.")
        return 2
    try:
        from lightning_access import patch_whoami
        patch_whoami()
        studio, listed_status, listed_machine, org_name = resolve_exact_studio()
        print(f"TARGET={org_name}/{TEAMSPACE_NAME}/{TARGET_STUDIO}")
        print(f"LISTED_STATUS={listed_status} LISTED_MACHINE={listed_machine}")
        print("MODE=READ_ONLY; NO FILES OR PROCESSES WILL BE CHANGED")
        try:
            output = studio.run(REMOTE)
        except Exception as exc:
            print(f"REMOTE_INVENTORY_NOT_RUN={type(exc).__name__}: {str(exc)[:260]}")
            print("The Studio must finish its owner-started transition before read-only commands can run.")
            return 4
        print(str(output)[-18000:])
        return 0
    except Exception as exc:
        print(f"LIGHTNING_INVENTORY_FAILED={type(exc).__name__}: {str(exc)[:300]}")
        return 5

if __name__ == "__main__":
    raise SystemExit(main())
