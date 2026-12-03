#!/usr/bin/env python3
"""Start and verify Nova on the owner's existing free CPU Lightning Studio."""
from __future__ import annotations

import json
import os
import shlex
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ai-system" / "lightning"))

from lightning_access import patch_whoami, why  # noqa: E402

# Both model studios must be explicitly assigned after the owner creates the new workspaces.
# The previous Lightning spaces belong to retired training lines and are never deployment targets.
SHARED_MODE = os.environ.get("LIGHTNING_SHARED_STUDIO_MODE", "").strip() == "1"
SHARED_STUDIO_NAME = os.environ.get("LIGHTNING_SHARED_STUDIO_NAME", "").strip()
STUDIO_NAME = (os.environ.get("NOVA_LIGHTNING_STUDIO", "") or (SHARED_STUDIO_NAME if SHARED_MODE else "")).strip()
SHAM_PRO_STUDIO_NAME = (os.environ.get("SHAM_PRO_LIGHTNING_STUDIO", "") or (SHARED_STUDIO_NAME if SHARED_MODE else "")).strip()
TEAMSPACE_NAME = os.environ.get("NOVA_LIGHTNING_TEAMSPACE", "document-intelligence-upgrade-project").strip()
LEGACY_STUDIO_NAMES = frozenset({"fantastic-bronze-a104f", "nova-small-training"})


def validate_studio_isolation() -> None:
    if SHARED_MODE:
        if SHARED_STUDIO_NAME != "fantastic-bronze-a104f":
            raise RuntimeError("Shared mode is restricted to the owner-approved fantastic-bronze-a104f Studio.")
        if STUDIO_NAME != SHARED_STUDIO_NAME or SHAM_PRO_STUDIO_NAME != SHARED_STUDIO_NAME:
            raise RuntimeError("Both model identities must map to the exact approved shared Studio.")
        return
    if not STUDIO_NAME or not SHAM_PRO_STUDIO_NAME:
        raise RuntimeError("Dedicated Lightning Studio assignments are incomplete.")
    if STUDIO_NAME in LEGACY_STUDIO_NAMES or SHAM_PRO_STUDIO_NAME in LEGACY_STUDIO_NAMES:
        raise RuntimeError("A retired Lightning training Studio was selected outside owner-approved shared mode.")
    if STUDIO_NAME == SHAM_PRO_STUDIO_NAME:
        raise RuntimeError("Nova and Sham Pro must use distinct Studios outside shared mode.")
PORT = 7860
REMOTE_ROOT = "$HOME/nova-lightning/Ttbik"
BRANCH = "recovery/lightning-cpu-nova"


def say(message: str) -> None:
    print(message, flush=True)


def find_existing_studio(Studio):
    """Resolve the exact existing Studio; never create or substitute another resource."""
    current_space_id = (os.environ.get("LIGHTNING_CLOUD_SPACE_ID") or "").strip()
    current_project_id = (os.environ.get("LIGHTNING_CLOUD_PROJECT_ID") or "").strip()
    if current_space_id and current_project_id:
        # Inside a Lightning Studio, the SDK already has the account session and context.
        # Pass create_ok=False so a missing context can never create a new Studio.
        from lightning_sdk import Teamspace

        org = os.environ.get("LIGHTNING_ORG", "jonsnowx1r-lab-org").strip()
        teamspace = Teamspace(name=TEAMSPACE_NAME, org=org)
        studio = Studio(name=None, teamspace=teamspace, create_ok=False)
        if str(studio.id) != current_space_id:
            raise RuntimeError("The current Lightning context resolved to a different Studio ID; refusing deployment.")
        if studio.name != STUDIO_NAME:
            raise RuntimeError(f"Current Lightning Studio is '{studio.name}', not the required existing Studio '{STUDIO_NAME}'.")
        actual_teamspace = getattr(getattr(studio, "teamspace", None), "name", "")
        if actual_teamspace and actual_teamspace != TEAMSPACE_NAME:
            raise RuntimeError(f"Current Lightning Studio belongs to teamspace '{actual_teamspace}', not '{TEAMSPACE_NAME}'.")
        return studio

    # GitHub Actions / external machines must resolve the exact org-owned teamspace.
    from lightning_sdk import Teamspace
    from lightning_sdk.api.teamspace_api import TeamspaceApi

    client = TeamspaceApi()._client
    memberships = client.projects_service_list_memberships().memberships or []
    for membership in memberships:
        if membership.name != TEAMSPACE_NAME:
            continue
        spaces = client.cloud_space_service_list_cloud_spaces(project_id=membership.project_id).cloudspaces or []
        matches = [space for space in spaces if space.name == STUDIO_NAME]
        if len(matches) != 1:
            continue
        project = client.projects_service_get_project(membership.project_id)
        org_name = None
        for organization in (client.organizations_service_list_organizations().organizations or []):
            if getattr(organization, "id", None) == getattr(project, "owner_id", None):
                org_name = organization.name
                break
        teamspace = Teamspace(name=membership.name, org=org_name) if org_name else Teamspace(name=membership.name)
        return Studio(name=STUDIO_NAME, teamspace=teamspace, create_ok=False)
    raise RuntimeError(f"Existing Lightning Studio '{STUDIO_NAME}' was not found in teamspace '{TEAMSPACE_NAME}'. No Studio was created.")


def upload_transient_token(studio, token: str, remote_token: str) -> None:
    """Transfer the existing app bearer key through the SDK; remove the local tempfile immediately."""
    fd, path = tempfile.mkstemp(prefix="nova-lightning-token-")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(token)
        studio.upload_file(path, remote_path=remote_token, progress_bar=False)
        studio.run(f"chmod 600 {shlex.quote(remote_token)}")
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def remote_with_token(studio, token: str, remote_token: str, command: str) -> str:
    upload_transient_token(studio, token, remote_token)
    quoted = shlex.quote(remote_token)
    wrapper = (
        "set -e; "
        f"test -s {quoted}; "
        f"export CODER_API_TOKEN=\"$(cat {quoted})\"; "
        f"rm -f {quoted}; "
        + command
    )
    return str(studio.run(wrapper))


def prepare_repo(studio) -> None:
    cmd = f"""set -e
BASE="$HOME/nova-lightning"
REPO="$BASE/Ttbik"
mkdir -p "$BASE"
if [ -e "$REPO" ] && [ ! -d "$REPO/.git" ]; then
  echo "Refusing to reuse $REPO: it exists but is not a Git checkout"
  exit 31
fi
if [ -d "$REPO/.git" ]; then
  ORIGIN="$(git -C "$REPO" remote get-url origin)"
  case "$ORIGIN" in
    https://github.com/jonsnow-org/Ttbik.git|https://github.com/jonsnow-org/Ttbik) ;;
    *) echo "Refusing unexpected repository origin"; exit 32 ;;
  esac
  git -C "$REPO" fetch --quiet --depth 1 origin {BRANCH}
  git -C "$REPO" checkout --quiet -B {BRANCH} FETCH_HEAD
  git -C "$REPO" reset --quiet --hard FETCH_HEAD
else
  git clone --quiet --depth 1 --branch {BRANCH} https://github.com/jonsnow-org/Ttbik.git "$REPO"
fi
echo "repo_ready"
"""
    say("تحضير نسخة الكود على القرص الدائم…")
    say(str(studio.run(cmd)).strip())


def check_other_processes(studio) -> None:
    """Never share the CPU Studio while a protected Sham training/media job is active."""
    command = r'''python3 - <<'PY'
import glob, os
blocked = ("media_factory.py", "tokenizer_job.py", "sham_live.py", "sham_live.run",
           "sham_v2_train.py", "train_sham_gpu.sh", "modelscope-sham", "sham-trainer")
found = []
own_pid = os.getpid()
for entry in glob.glob("/proc/[0-9]*/cmdline"):
    try:
        pid = int(entry.split("/")[2])
        if pid == own_pid:
            continue
        raw = open(entry, "rb").read().replace(b"\\0", b" ").decode("utf-8", "ignore").lower()
        marker = next((item for item in blocked if item in raw), None)
        if marker:
            found.append((pid, marker))
    except (OSError, ValueError, IndexError):
        continue
if found:
    for pid, marker in found:
        print(f"protected active process: pid={pid} kind={marker}", flush=True)
    raise SystemExit(42)
print("no protected Sham training/media process is active", flush=True)
PY'''
    result = str(studio.run(command)).strip()
    say(result)
    if "protected active process" in result:
        raise RuntimeError("A previous Sham training/media process is active in this Studio. It was left untouched; Nova was not started here.")


def status(studio, token: str, remote_token: str) -> dict:
    result = remote_with_token(
        studio,
        token,
        remote_token,
        f"cd {REMOTE_ROOT} && python3 hosting/lightning-nova/status_probe.py || true",
    )
    try:
        return json.loads(result.strip().splitlines()[-1])
    except Exception:
        return {"reachable": False, "error": (result or "empty status response")[-240:]}


def start_bootstrap(studio, token: str, remote_token: str) -> None:
    cmd = f"""set -e
BASE="$HOME/nova-lightning"
REPO="$BASE/Ttbik"
mkdir -p "$BASE"
export NOVA_LIGHTNING_REQUIRE_AUTH=1
export CODER_THREADS=4
export CODER_CTX=32768
nohup bash "$REPO/hosting/lightning-nova/start_nova.sh" >"$BASE/bootstrap.log" 2>&1 </dev/null &
echo "Nova bootstrap started (pid $!)"
"""
    remote_with_token(studio, token, remote_token, cmd)


def show_bootstrap_tail(studio) -> None:
    try:
        out = studio.run('tail -n 16 "$HOME/nova-lightning/bootstrap.log" 2>/dev/null | cut -c1-260; echo "--- server ---"; tail -n 10 "$HOME/nova-lightning/server.log" 2>/dev/null | cut -c1-260')
        if out:
            say(str(out).strip()[-3500:])
    except Exception:
        pass


def inventory_studios_readonly() -> None:
    """List candidate names only; never start, create, stop, upload or modify a Studio."""
    from lightning_sdk.api.teamspace_api import TeamspaceApi
    client = TeamspaceApi()._client
    memberships = client.projects_service_list_memberships().memberships or []
    found = 0
    for membership in memberships:
        if getattr(membership, "name", "") != TEAMSPACE_NAME:
            continue
        project_id = getattr(membership, "project_id", None)
        if not project_id:
            continue
        spaces = client.cloud_space_service_list_cloud_spaces(project_id=project_id).cloudspaces or []
        for space in spaces:
            name = str(getattr(space, "name", "") or "")
            if not name or name in LEGACY_STUDIO_NAMES:
                continue
            status = str(getattr(space, "status", "unknown") or "unknown")
            machine = str(getattr(space, "machine", "unknown") or "unknown")
            say(f"EXISTING_STUDIO name={name} status={status} machine={machine}")
            found += 1
    say(f"LIGHTNING_READONLY_INVENTORY_COMPLETE candidate_count={found}")


def main() -> int:
    api_key = os.environ.get("LIGHTNING_API_KEY", "").strip()
    auth_token = os.environ.get("LIGHTNING_AUTH_TOKEN", "").strip()
    user_id = os.environ.get("LIGHTNING_USER_ID", "").strip()
    inside_studio = bool(
        (os.environ.get("LIGHTNING_CLOUD_SPACE_ID") or "").strip()
        and (os.environ.get("LIGHTNING_CLOUD_PROJECT_ID") or "").strip()
    )
    if not inside_studio and (not user_id or not (api_key or auth_token)):
        say("Lightning external CI credentials are incomplete: set LIGHTNING_USER_ID and either LIGHTNING_AUTH_TOKEN or LIGHTNING_API_KEY as private GitHub secrets.")
        return 2
    if not STUDIO_NAME or not SHAM_PRO_STUDIO_NAME:
        try:
            patch_whoami()
            inventory_studios_readonly()
        except Exception as exc:
            say(f"Lightning read-only inventory failed: {type(exc).__name__}: {why(exc)[:280]}")
            return 5
        say("BLOCKED: set NOVA_LIGHTNING_STUDIO and SHAM_PRO_LIGHTNING_STUDIO to two distinct new CPU Studio names.")
        return 3
    try:
        validate_studio_isolation()
    except RuntimeError as exc:
        say(f"Lightning Studio isolation gate: {exc}")
        return 2

    token = (os.environ.get("NOVA_LIGHTNING_API_TOKEN") or "").strip()
    if not token:
        say("NOVA_LIGHTNING_API_TOKEN is missing; ModelScope credentials are not accepted as Nova's application token.")
        return 2

    if inside_studio:
        # Lightning injects the authenticated SDK context inside the Studio.
        # Do not remove its session token or require external CI credentials.
        say("Lightning authentication mode: existing authenticated Studio session")
    else:
        # External CI requires the current Programmatic Login pair from Global Settings -> Keys.
        if not api_key or not user_id:
            say("Lightning external CI credentials are incomplete: set LIGHTNING_API_KEY and LIGHTNING_USER_ID from Global Settings → Keys.")
            return 2
        say("Lightning authentication mode: external Programmatic Login pair")

    try:
        from lightning_sdk import Machine, Studio
        patch_whoami()
        studio = find_existing_studio(Studio)
        current_status = str(getattr(studio, "status", "unknown"))
        say(f"Lightning Studio: {STUDIO_NAME} | status={current_status}")
        if "running" not in current_status.lower():
            if "start" in current_status.lower():
                say("The owner-started Studio is still starting; waiting without issuing a second start request.")
                deadline = time.time() + 240
                while time.time() < deadline:
                    current_status = str(getattr(studio, "status", "unknown"))
                    if "running" in current_status.lower():
                        break
                    time.sleep(10)
                if "running" not in current_status.lower():
                    raise RuntimeError("The owner-started Studio did not reach running state within four minutes.")
            else:
                say("Starting the exact existing Studio on the free CPU machine…")
                studio.start(Machine.CPU)
        machine = str(getattr(studio, "machine", "CPU"))
        say(f"Studio active machine: {machine}")
        if "cpu" not in machine.lower():
            raise RuntimeError(f"Studio is active on a non-CPU machine ({machine}); refusing to switch or incur GPU charges.")
        # Keep Lightning's default auto-sleep unchanged. Disabling it can move
        # a free CPU Studio onto a paid plan; do not alter billing/uptime settings.
        say("Lightning auto-sleep policy left unchanged to preserve the free CPU tier.")

        check_other_processes(studio)
        remote_home = str(studio.run('printf %s "$HOME"')).strip()
        if not remote_home.startswith("/"):
            raise RuntimeError("Lightning did not report an absolute home directory.")
        # Lightning SDK upload_file remote_path is relative to the Studio home.
        remote_token = ".cache/nova-lightning-api-token"
        studio.run("mkdir -p ~/.cache && chmod 700 ~/.cache")

        # If our server is already live, never replace code underneath its running process.
        repo_exists = str(studio.run(f'test -f {REMOTE_ROOT}/hosting/lightning-nova/status_probe.py && echo yes || echo no')).strip() == "yes"
        initial = status(studio, token, remote_token) if repo_exists else {"reachable": False}
        if initial.get("reachable") and initial.get("phase") == "error":
            raise RuntimeError("The existing Nova server reports an error; leaving its process and files untouched for diagnosis.")
        already_loading = bool(initial.get("reachable")) and initial.get("phase") not in ("ready", "error")
        if initial.get("reachable") and initial.get("phase") == "ready":
            if initial.get("model") != "Qwen3.5-9B-Q4_K_M.gguf" or not initial.get("vision"):
                raise RuntimeError("An unexpected Nova model/runtime is already on the port; leaving it untouched.")
            say("Nova is already READY; code and process left untouched.")
        elif already_loading:
            say("An existing Nova process is loading; not replacing its files or launching a duplicate.")
        else:
            prepare_repo(studio)
            check_other_processes(studio)
            say("Starting the pinned public Qwen3.5-9B body and vision adapter (CPU only)…")
            start_bootstrap(studio, token, remote_token)

        # Expose the authenticated Gradio endpoint. No port URL is added to Vercel until the model passes this live check.
        try:
            ports = studio.add_ports(PORT)
            url = ports[0].urls[0] if ports and getattr(ports[0], "urls", None) else studio.get_port_url(PORT)
        except Exception:
            url = studio.get_port_url(PORT)
        if not url:
            raise RuntimeError("Lightning did not return a public URL for port 7860.")
        say(f"Lightning API URL: {url}")

        if os.environ.get("NOVA_LIGHTNING_WAIT", "1").strip() == "0":
            say("Scheduled recovery check complete; any bootstrap continues in the Studio background.")
            say("NOVA_LIGHTNING_URL=" + str(url).rstrip("/"))
            return 0

        deadline = time.time() + int(os.environ.get("NOVA_LIGHTNING_STARTUP_TIMEOUT", "3300"))
        last_status = {}
        while time.time() < deadline:
            last_status = status(studio, token, remote_token)
            if last_status.get("reachable") and last_status.get("phase") == "ready":
                if last_status.get("model") != "Qwen3.5-9B-Q4_K_M.gguf":
                    raise RuntimeError(f"Unexpected model reported by Nova: {last_status.get('model')}")
                if not last_status.get("vision"):
                    raise RuntimeError("Nova chat is up but its vision mmproj did not load; refusing to mark the service ready.")
                say("NOVA READY: " + json.dumps({k: last_status.get(k) for k in ("phase", "model", "vision", "context", "threads", "cpu", "mem_available_gb")}, ensure_ascii=False))
                say("NOVA_LIGHTNING_URL=" + str(url).rstrip("/"))
                return 0
            if last_status.get("phase") == "error":
                show_bootstrap_tail(studio)
                raise RuntimeError("Nova startup failed: " + str(last_status.get("error") or last_status)[:300])
            say("Nova startup status: " + json.dumps(last_status, ensure_ascii=False)[:500])
            time.sleep(30)

        show_bootstrap_tail(studio)
        raise TimeoutError("Nova did not reach phase=ready within the startup window. The Studio and download process were left running for the next health check.")

    except Exception as exc:
        say(f"Lightning Nova deploy failed: {type(exc).__name__}: {why(exc) if 'why' in globals() else str(exc)[:260]}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
