"""Read-only inventory of the owner's existing Lightning account and studios.

This probe never starts/stops a Studio, runs a shell command, writes files,
changes ports, or requests GPU. It exists to protect the existing Sham
workspace while checking whether a separate Nova CPU endpoint is possible.
"""
from __future__ import annotations

import os
import sys

from lightning_access import patch_whoami, why

TARGET_TEAMSPACE = os.environ.get(
    "SHAM_LIGHTNING_TEAMSPACE", "document-intelligence-upgrade-project"
)
TARGET_STUDIO = os.environ.get("SHAM_LIGHTNING_STUDIO", "fantastic-bronze-a104f")


def say(value: str) -> None:
    print(value, flush=True)


def main() -> int:
    if not (
        (os.environ.get("LIGHTNING_USER_ID") and os.environ.get("LIGHTNING_API_KEY"))
        or os.environ.get("LIGHTNING_AUTH_TOKEN")
    ):
        say("LIGHTNING_CREDENTIALS=missing (secret values were not printed)")
        return 2

    try:
        from lightning_sdk import Studio, Teamspace
        from lightning_sdk.api.teamspace_api import TeamspaceApi
    except Exception as exc:
        say(f"LIGHTNING_SDK_IMPORT=failed ({type(exc).__name__}: {str(exc)[:180]})")
        return 3

    patch_whoami()
    try:
        api = TeamspaceApi()
        client = api._client
        memberships = client.projects_service_list_memberships().memberships or []
        say(f"LIGHTNING_AUTH=ok | memberships={len(memberships)}")

        orgs = client.organizations_service_list_organizations().organizations or []
        target_found = False
        total_studios = 0

        for membership in memberships:
            name = str(getattr(membership, "name", "") or "")
            if TARGET_TEAMSPACE and name != TARGET_TEAMSPACE:
                continue
            project_id = getattr(membership, "project_id", None)
            if not project_id:
                continue

            project = client.projects_service_get_project(project_id)
            owner_id = getattr(project, "owner_id", None)
            org_name = next(
                (str(getattr(org, "name", "")) for org in orgs
                 if getattr(org, "id", None) == owner_id),
                "",
            )
            owner_type = str(getattr(project, "owner_type", "") or "")
            teamspace_name = f"{org_name}/{name}" if org_name else name
            spaces = (
                client.cloud_space_service_list_cloud_spaces(project_id=project_id).cloudspaces
                or []
            )
            total_studios += len(spaces)
            say(
                f"TEAMSPACE={teamspace_name} owner_type={owner_type} "
                f"studios={len(spaces)}"
            )

            for space in spaces:
                space_name = str(getattr(space, "name", "") or "")
                status = str(getattr(space, "status", "unknown") or "unknown")
                say(f"STUDIO name={space_name} status={status}")
                if space_name != TARGET_STUDIO:
                    continue

                target_found = True
                try:
                    teamspace = (
                        Teamspace(name=f"{org_name}/{name}")
                        if org_name else Teamspace(name=name)
                    )
                    studio = Studio(name=space_name, teamspace=teamspace)
                    say(
                        "TARGET_STUDIO="
                        f"{space_name} status={getattr(studio, 'status', status)} "
                        f"machine={getattr(studio, 'machine', 'unknown')} "
                        f"auto_sleep={getattr(studio, 'auto_sleep', 'unknown')}"
                    )
                except Exception as exc:
                    say(
                        "TARGET_STUDIO_METADATA=failed "
                        f"({type(exc).__name__}: {why(exc)[:220]})"
                    )

        say(
            f"READ_ONLY_PROBE_DONE target_found={str(target_found).lower()} "
            f"total_studios={total_studios}"
        )
        if not memberships:
            say("No accessible Lightning teamspace memberships were returned.")
            return 4
        return 0
    except Exception as exc:
        say(f"LIGHTNING_API=failed ({type(exc).__name__}: {why(exc)[:260]})")
        return 5


if __name__ == "__main__":
    sys.exit(main())
