#!/usr/bin/env python3
"""Read-only inventory of existing Lightning teamspaces and Studios.

No Studio is created, started, stopped, uploaded to, or modified. Credential
values are never printed. This is the free programmatic-access path used to
decide whether GitHub Actions can reach the owner's Lightning account.
"""
from __future__ import annotations

import json
import os
import sys

from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ai-system" / "lightning"))

def safe(obj, *names, default=None):
    for name in names:
        value = getattr(obj, name, None)
        if value is not None:
            return value
        if isinstance(obj, dict) and obj.get(name) is not None:
            return obj[name]
    return default

def main() -> int:
    user_id = (os.environ.get("LIGHTNING_USER_ID") or "").strip()
    api_key = (os.environ.get("LIGHTNING_API_KEY") or "").strip()
    auth_token = (os.environ.get("LIGHTNING_AUTH_TOKEN") or "").strip()
    print("CREDENTIALS=" + json.dumps({
        "user_id_present": bool(user_id),
        "api_key_present": bool(api_key),
        "auth_token_present": bool(auth_token),
    }), flush=True)
    if not ((user_id and api_key) or (user_id and auth_token)):
        print("RESULT=missing_programmatic_login_pair", flush=True)
        return 2

    try:
        from lightning_access import patch_whoami, why
        patch_whoami()
        from lightning_sdk.api.teamspace_api import TeamspaceApi
        client = TeamspaceApi()._client
        memberships = client.projects_service_list_memberships().memberships or []
        print(f"AUTHENTICATED_MEMBERSHIPS={len(memberships)}", flush=True)
        orgs = client.organizations_service_list_organizations().organizations or []
        org_map = {
            getattr(org, "id", None): getattr(org, "name", "")
            for org in orgs
        }
        studios_seen = 0
        new_studios = []
        for membership in memberships:
            project_id = safe(membership, "project_id")
            teamspace_name = safe(membership, "name", default="")
            if not project_id:
                continue
            project = client.projects_service_get_project(project_id)
            owner_id = safe(project, "owner_id")
            org_name = org_map.get(owner_id, "")
            spaces = client.cloud_space_service_list_cloud_spaces(project_id=project_id).cloudspaces or []
            print(f"TEAMSPACE={org_name}/{teamspace_name} STUDIOS={len(spaces)}", flush=True)
            for space in spaces:
                name = str(safe(space, "name", default="") or "")
                status = str(safe(space, "status", default="unknown") or "unknown")
                machine = str(safe(space, "machine", "machine_name", default="unknown") or "unknown")
                # Do not advertise the retired Sham 1 training workspaces as candidates.
                if name in {"fantastic-bronze-a104f", "nova-small-training"}:
                    print(f"LEGACY_IGNORED name={name} status={status}", flush=True)
                    continue
                studios_seen += 1
                print(f"STUDIO name={name} status={status} machine={machine} teamspace={teamspace_name}", flush=True)
                new_studios.append(name)
        nova = (os.environ.get("NOVA_LIGHTNING_STUDIO") or "").strip()
        sham = (os.environ.get("SHAM_PRO_LIGHTNING_STUDIO") or "").strip()
        if nova:
            print("NOVA_TARGET_FOUND=" + str(nova in new_studios).lower(), flush=True)
        if sham:
            print("SHAM_PRO_TARGET_FOUND=" + str(sham in new_studios).lower(), flush=True)
        print(f"INVENTORY_COMPLETE studios={studios_seen}", flush=True)
        return 0
    except Exception as exc:
        from lightning_access import why
        print(f"LIGHTNING_ACCESS_FAILED={type(exc).__name__}: {why(exc)[:300]}", flush=True)
        return 5

if __name__ == "__main__":
    raise SystemExit(main())
