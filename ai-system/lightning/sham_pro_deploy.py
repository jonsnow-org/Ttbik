#!/usr/bin/env python3
"""Launch/resume the full Sham Pro pipeline on its exact existing free CPU Studio.

The GitHub runner is only a control plane: all model downloads, training and serving
run on the user's Lightning Studio. Secrets are uploaded as a short-lived file and
never interpolated into commands or printed in logs.
"""
from __future__ import annotations

import os
import shlex
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

REPO = "jonsnow-org/Ttbik"
BRANCH = "claude/free-services-marketplace-h6rwk2"
ORG_DEFAULT = "jonsnowx1r-lab-org"
LEGACY = {"fantastic-bronze-a104f", "nova-small-training"}
PORT = 7861

def say(value: str) -> None:
    print(value, flush=True)

def field(obj: Any, name: str, default: Any = None) -> Any:
    value = getattr(obj, name, None)
    if value is not None:
        return value
    if isinstance(obj, dict) and obj.get(name) is not None:
        return obj[name]
    return default

def resolve_studio(studio_name: str, teamspace_name: str, Studio: Any, Teamspace: Any):
    from lightning_sdk.api.teamspace_api import TeamspaceApi
    client = TeamspaceApi()._client
    memberships = client.projects_service_list_memberships().memberships or []
    organizations = client.organizations_service_list_organizations().organizations or []
    org_by_id = {field(org, "id"): field(org, "name", "") for org in organizations}
    matches = []
    for membership in memberships:
        if field(membership, "name", "") != teamspace_name:
            continue
        project_id = field(membership, "project_id")
        if not project_id:
            continue
        spaces = client.cloud_space_service_list_cloud_spaces(project_id=project_id).cloudspaces or []
        for space in spaces:
            if field(space, "name", "") == studio_name:
                project = client.projects_service_get_project(project_id)
                org = org_by_id.get(field(project, "owner_id")) or os.environ.get("SHAM_LIGHTNING_ORG", ORG_DEFAULT)
                matches.append((org, membership))
    if len(matches) != 1:
        raise RuntimeError(
            f"Expected one existing Studio named '{studio_name}' in teamspace "
            f"'{teamspace_name}', found {len(matches)}. No Studio was created."
        )
    org, membership = matches[0]
    teamspace = Teamspace(name=teamspace_name, org=org)
    return Studio(name=studio_name, teamspace=teamspace, create_ok=False)

def temp_file(content: str, prefix: str) -> str:
    fd, path = tempfile.mkstemp(prefix=prefix)
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(content)
    return path

def remote_setup(studio: Any, remote_repo: str, sha: str) -> str:
    quoted_repo = shlex.quote(remote_repo)
    quoted_sha = shlex.quote(sha)
    command = f"""set -Eeuo pipefail
BASE="$HOME/sham-pro-lightning"
REPO="$HOME/sham-pro-lightning/{remote_repo}"
SHA={quoted_sha}
mkdir -p "$BASE" "$HOME/.cache"
chmod 700 "$BASE" "$HOME/.cache"
if [[ -e "$REPO" && ! -d "$REPO/.git" ]]; then
  echo "REFUSED: runtime repository path exists but is not a Git checkout"
  exit 31
fi
if [[ ! -d "$REPO/.git" ]]; then
  mkdir -p "$REPO"
  git -C "$REPO" init -q
  git -C "$REPO" remote add origin https://github.com/{REPO}.git
fi
ORIGIN="$(git -C "$REPO" remote get-url origin)"
case "$ORIGIN" in
  https://github.com/{REPO}.git|https://github.com/{REPO}) ;;
  *) echo "REFUSED: unexpected Git origin"; exit 32 ;;
esac
git -C "$REPO" fetch --quiet --depth 1 origin "$SHA"
git -C "$REPO" checkout --quiet --detach FETCH_HEAD
echo "REPOSITORY_READY=$SHA"
python3 - <<'PY'
import os, shutil
u=shutil.disk_usage(os.path.expanduser("~"))
m={}
for line in open("/proc/meminfo"):
    if line.startswith(("MemTotal:", "MemAvailable:")):
        k,v,*_=line.split()
        m[k[:-1]]=int(v)*1024
print(f"CPU_ARCH={os.uname().machine} CORES={os.cpu_count()} RAM_AVAILABLE_GIB={m.get('MemAvailable',0)/2**30:.1f} DISK_FREE_GIB={u.free/2**30:.1f}")
if os.uname().machine != "x86_64": raise SystemExit("Sham Pro requires x86_64")
if (os.cpu_count() or 0) < 4: raise SystemExit("Sham Pro requires at least four CPU cores")
if m.get("MemAvailable",0) < 10*2**30: raise SystemExit("Sham Pro requires at least 10 GiB available RAM")
if u.free < 20*2**30: raise SystemExit("Sham Pro requires at least 20 GiB free disk")
PY
"""
    return str(studio.run(command))

def upload_secret(studio: Any, value: str, remote_path: str) -> None:
    local = temp_file(value, "sham-pro-modelscope-")
    try:
        studio.upload_file(local, remote_path=remote_path, progress_bar=False)
        studio.run(f"chmod 600 \"$HOME/{remote_path}\"")
    finally:
        try:
            os.unlink(local)
        except OSError:
            pass

def write_launcher(studio: Any, remote_path: str, sha: str) -> None:
    repo_path = f"$HOME/sham-pro-lightning/runtime-{sha[:12]}"
    launcher = f'''#!/usr/bin/env bash
set -Eeuo pipefail
set +x
BASE="$HOME/sham-pro-lightning"
REPO="{repo_path}"
TOKEN_FILE="$HOME/.cache/sham-pro-modelscope-token"
if [[ ! -s "$TOKEN_FILE" ]]; then
  echo "ModelScope token file is missing"
  exit 41
fi
MODELSCOPE_TOKEN="$(cat "$TOKEN_FILE")"
rm -f "$TOKEN_FILE"
export MODELSCOPE_TOKEN
export SHAM_PRO_LIGHTNING_HOME="$BASE"
export LIGHTNING_SHARED_STUDIO_MODE=1
export LIGHTNING_SHARED_STUDIO_NAME="fantastic-bronze-a104f"
export NOVA_LIGHTNING_STUDIO="fantastic-bronze-a104f"
export SHAM_PRO_LIGHTNING_STUDIO="fantastic-bronze-a104f"
export SHAM_LOCAL_MODEL_DIR="$BASE/assets"
export SHAM_FACTORY_DIR="$BASE/training"
export SHAM_FETCH_ROOT="$BASE/training/inputs"
cd "$REPO"
set +e
bash "$REPO/hosting/sham-pro-lightning/publish_full_pro.sh" >"$BASE/provision.log" 2>&1
RC=$?
set -e
unset MODELSCOPE_TOKEN
printf '%s\\n' "$RC" >"$BASE/provision.exit.tmp"
mv "$BASE/provision.exit.tmp" "$BASE/provision.exit"
chmod 600 "$BASE/provision.log" "$BASE/provision.exit" 2>/dev/null || true
exit "$RC"
'''
    local = temp_file(launcher, "sham-pro-launcher-")
    try:
        studio.upload_file(local, remote_path=remote_path, progress_bar=False)
        studio.run(f"chmod 700 \"$HOME/{remote_path}\"")
    finally:
        try:
            os.unlink(local)
        except OSError:
            pass

def inventory_studios_readonly(teamspace_name: str) -> None:
    """List candidate names only; never start, create, stop, upload or modify a Studio."""
    from lightning_sdk.api.teamspace_api import TeamspaceApi
    client = TeamspaceApi()._client
    memberships = client.projects_service_list_memberships().memberships or []
    found = 0
    for membership in memberships:
        if field(membership, "name", "") != teamspace_name:
            continue
        project_id = field(membership, "project_id")
        if not project_id:
            continue
        spaces = client.cloud_space_service_list_cloud_spaces(project_id=project_id).cloudspaces or []
        for space in spaces:
            name = str(field(space, "name", "") or "")
            if not name or name in LEGACY:
                continue
            status = str(field(space, "status", "unknown") or "unknown")
            machine = str(field(space, "machine", "unknown") or "unknown")
            print(f"EXISTING_STUDIO name={name} status={status} machine={machine}", flush=True)
            found += 1
    print(f"LIGHTNING_READONLY_INVENTORY_COMPLETE teamspace={teamspace_name} candidate_count={found}", flush=True)


def main() -> int:
    user_id = (os.environ.get("LIGHTNING_USER_ID") or "").strip()
    api_key = (os.environ.get("LIGHTNING_API_KEY") or "").strip()
    auth_token = (os.environ.get("LIGHTNING_AUTH_TOKEN") or "").strip()
    ms_token = (os.environ.get("MODELSCOPE_TOKEN") or os.environ.get("MODELSCOPE_API_TOKEN") or "").strip()
    shared_mode = (os.environ.get("LIGHTNING_SHARED_STUDIO_MODE") or "").strip() == "1"
    shared_name = (os.environ.get("LIGHTNING_SHARED_STUDIO_NAME") or "").strip()
    nova_name = (os.environ.get("NOVA_LIGHTNING_STUDIO") or (shared_name if shared_mode else "")).strip()
    sham_name = (os.environ.get("SHAM_PRO_LIGHTNING_STUDIO") or (shared_name if shared_mode else "")).strip()
    teamspace_name = (os.environ.get("SHAM_PRO_LIGHTNING_TEAMSPACE") or os.environ.get("NOVA_LIGHTNING_TEAMSPACE") or "document-intelligence-upgrade-project").strip()
    sha = (os.environ.get("GITHUB_SHA") or "").strip()
    if not (user_id and (api_key or auth_token)):
        say("BLOCKED: LIGHTNING_USER_ID and either LIGHTNING_AUTH_TOKEN or LIGHTNING_API_KEY are required as private GitHub secrets.")
        return 2
    if len(sha) != 40 or any(ch not in "0123456789abcdef" for ch in sha.lower()):
        say("BLOCKED: GITHUB_SHA is not a full commit SHA.")
        return 2

    try:
        from lightning_access import patch_whoami
        patch_whoami()
        if shared_mode:
            if shared_name != "fantastic-bronze-a104f" or nova_name != shared_name or sham_name != shared_name:
                say("BLOCKED: shared mode is restricted to the owner-approved fantastic-bronze-a104f Studio for both model identities.")
                return 2
        else:
            if not (nova_name and sham_name):
                say("Studio names are not assigned; performing a strictly read-only Lightning inventory.")
                inventory_studios_readonly(teamspace_name)
                say("BLOCKED: configure the explicitly assigned model Studios.")
                return 3
            if nova_name == sham_name or nova_name in LEGACY or sham_name in LEGACY:
                say("BLOCKED: distinct non-legacy Studios are required outside shared mode.")
                return 2
        if not ms_token:
            say("BLOCKED: MODELSCOPE_TOKEN is required as a private GitHub secret for private Sham Pro sources.")
            return 2
        from lightning_sdk import Machine, Studio, Teamspace
        studio = resolve_studio(sham_name, teamspace_name, Studio, Teamspace)
        status = str(getattr(studio, "status", "unknown"))
        say(f"TARGET_STUDIO={sham_name} TEAMSPACE={teamspace_name} STATUS={status}")
        if "running" not in status.lower():
            if "start" in status.lower():
                say("The owner-started Studio is still starting; waiting without issuing a second start request.")
                deadline = time.time() + 240
                while time.time() < deadline:
                    status = str(getattr(studio, "status", "unknown"))
                    if "running" in status.lower():
                        break
                    time.sleep(10)
                if "running" not in status.lower():
                    raise RuntimeError("The owner-started Studio did not reach running state within four minutes.")
            else:
                say("Starting the exact existing Studio on CPU only.")
                studio.start(Machine.CPU)
        machine = str(getattr(studio, "machine", "CPU"))
        if "cpu" not in machine.lower():
            raise RuntimeError(f"Studio is not on CPU ({machine}); refusing any machine switch or paid tier.")
        say(f"ACTIVE_MACHINE={machine}")
        remote_repo = f"runtime-{sha[:12]}"
        remote_token = ".cache/sham-pro-modelscope-token"
        remote_launcher = f".cache/run-sham-pro-{sha[:12]}.sh"
        existing_state = str(studio.run("""set -e
BASE="$HOME/sham-pro-lightning"
if [[ -s "$BASE/provision.exit" && "$(cat "$BASE/provision.exit")" == "0" && -s "$BASE/endpoint.url" && -s "$BASE/sham-pro.token" ]]; then echo READY
elif [[ -s "$BASE/provision.pid" ]] && kill -0 "$(cat "$BASE/provision.pid")" 2>/dev/null; then echo RUNNING
else echo NEED
fi""")).strip().splitlines()[-1]
        if existing_state == "READY":
            say("A completed Sham Pro deployment already exists; leaving its code, process and credentials untouched.")
            exit_code = 0
        else:
            exit_code = None
        if existing_state == "NEED":
            output = remote_setup(studio, remote_repo, sha)
            say(output[-2400:])
            studio.run("mkdir -p ~/.cache && chmod 700 ~/.cache")
            upload_secret(studio, ms_token, remote_token)
            write_launcher(studio, remote_launcher, sha)

        launch = f"""set -Eeuo pipefail
BASE="$HOME/sham-pro-lightning"
if [[ -s "$BASE/provision.exit" && "$(cat "$BASE/provision.exit")" == "0" && -s "$BASE/endpoint.url" && -s "$BASE/sham-pro.token" ]]; then
  echo "PROVISION_ALREADY_COMPLETE"
  exit 0
fi
if [[ -s "$BASE/provision.pid" ]]; then
  PID="$(cat "$BASE/provision.pid")"
  if [[ "$PID" =~ ^[0-9]+$ ]] && kill -0 "$PID" 2>/dev/null; then
    echo "PROVISION_ALREADY_RUNNING PID=$PID"
    exit 0
  fi
fi
rm -f "$BASE/provision.exit"
nohup bash "$HOME/{remote_launcher}" >"$BASE/launcher.log" 2>&1 </dev/null &
PID=$!
echo "$PID" >"$BASE/provision.pid"
chmod 600 "$BASE/provision.pid"
echo "PROVISION_LAUNCHED PID=$PID"
"""
        if existing_state == "NEED":
            launch_out = str(studio.run(launch)).strip()
            say(launch_out)
        elif existing_state == "RUNNING":
            say("The existing Sham Pro provisioning process is already running; no files or credentials were replaced.")
        deadline = time.time() + int(os.environ.get("SHAM_PRO_WAIT_SECONDS", "2400"))
        while exit_code is None and time.time() < deadline:
            state = str(studio.run("""set -e
BASE="$HOME/sham-pro-lightning"
if [[ -s "$BASE/provision.exit" ]]; then echo "EXIT=$(cat "$BASE/provision.exit")"; 
elif [[ -s "$BASE/provision.pid" ]] && kill -0 "$(cat "$BASE/provision.pid")" 2>/dev/null; then echo RUNNING
else echo UNKNOWN
fi""")).strip().splitlines()[-1]
            if state.startswith("EXIT="):
                try: exit_code = int(state.split("=",1)[1])
                except ValueError: exit_code = 99
                break
            if state == "UNKNOWN":
                detail = str(studio.run("""python3 - <<'PY'
import pathlib, re
for name in ("launcher.log", "provision.log"):
    p=pathlib.Path.home()/"sham-pro-lightning"/name
    if p.exists():
        s=p.read_text(errors="replace")[-3000:]
        s=re.sub(r"(?m)(/secret AI_SHAM_V2_LIGHTNING_TOKEN )\\S+", lambda m: m.group(1) + "[REDACTED]", s)
        print(name + ":")
        print(s)
PY"""))
                say("SHAM_PRO_LAUNCHER_STOPPED_WITHOUT_EXIT_STATUS")
                say(detail[-3500:])
                return 6
            time.sleep(30)

        if exit_code == 0:
            check = str(studio.run("""set -Eeuo pipefail
BASE="$HOME/sham-pro-lightning"
TOKEN="$(cat "$BASE/sham-pro.token")"
URL="$(cat "$BASE/endpoint.url")"
curl --silent --show-error --fail --max-time 12 -H "Authorization: Bearer $TOKEN" http://127.0.0.1:7861/gradio_api/info >/dev/null
printf 'LOCAL_AUTHENTICATED_HEALTH=passed\\nENDPOINT_STORED=%s\\n' "$URL"
""")).strip()
            ports = studio.add_ports(PORT)
            urls = []
            for item in ports or []:
                urls.extend(getattr(item, "urls", None) or [])
            if not urls:
                url = studio.get_port_url(PORT)
                if url: urls.append(url)
            if not urls:
                raise RuntimeError("Sham Pro passed local health, but Lightning returned no public URL for port 7861.")
            say(check)
            say("SHAM_PRO_READY_URL=" + str(urls[0]))
            say("SHAM_PRO_TOKEN_STORAGE=$HOME/sham-pro-lightning/sham-pro.token (not printed or uploaded to Actions)")
            return 0
        if exit_code is not None and exit_code != 0:
            safe_log = str(studio.run("""python3 - <<'PY'
import pathlib, re
p=pathlib.Path.home()/"sham-pro-lightning"/"provision.log"
if p.exists():
    s=p.read_text(errors="replace")[-5000:]
    s=re.sub(r"(?m)(/secret AI_SHAM_V2_LIGHTNING_TOKEN )\\S+", r"\\1[REDACTED]", s)
    print(s)
else:
    print("Provision log is not present.")
PY"""))
            say("SHAM_PRO_PIPELINE_FAILED exit=" + str(exit_code))
            say(safe_log[-5000:])
            return exit_code if exit_code > 0 else 1
        say("SHAM_PRO_PROVISIONING_CONTINUES_IN_STUDIO=true")
        say("The pipeline has been launched or is still running; its process and checkpoints remain on the dedicated Studio.")
        return 0
    except Exception as exc:
        from lightning_access import why
        say(f"SHAM_PRO_DEPLOY_FAILED={type(exc).__name__}: {why(exc)[:320]}")
        return 5

if __name__ == "__main__":
    raise SystemExit(main())
