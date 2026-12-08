"""Keeps the Hugging Face Space hosts alive and publishes their heartbeat to the model-endpoints branch (the site reads it).
Run every ~15 min by .github/workflows/space-keeper.yml. Needs HF_TOKEN, CRON_SECRET, GITHUB_TOKEN. Never prints a secret."""
import hashlib, hmac, json, os, shutil, subprocess, sys, time, urllib.request
from huggingface_hub import HfApi

SPACES = {"shampro": ("Novasy/nova-video-space", "")}          # model -> (Space, path prefix). Nova, media and the computer hub left their Space on 2026-12-06: Hugging Face paused it ("Flagged as abusive"); they run on GitHub runners now          # model -> (Space, path prefix)
REPO = os.environ.get("GITHUB_REPOSITORY", "jonsnow-org/Ttbik")
api = HfApi(token=os.environ["HF_TOKEN"])


def token(model: str) -> str:
    return hmac.new(os.environ["CRON_SECRET"].strip().encode(), f"model-token:{model}".encode(), hashlib.sha256).hexdigest()


def status(url: str, tok: str) -> dict:
    try:
        h = {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}
        ev = json.loads(urllib.request.urlopen(urllib.request.Request(url + "/gradio_api/call/status", data=b'{"data": []}', headers=h, method="POST"), timeout=60).read())["event_id"]
        out = urllib.request.urlopen(urllib.request.Request(url + "/gradio_api/call/status/" + ev, headers={"Authorization": f"Bearer {tok}"}), timeout=90).read().decode("utf-8", "replace")
        last = {}
        for line in out.splitlines():
            if line.startswith("data:"):
                v = json.loads(line[5:].strip())
                if isinstance(v, list) and v:
                    last = json.loads(v[0]) if isinstance(v[0], str) else v[0]
        return last if isinstance(last, dict) else {}
    except Exception as e:  # noqa: BLE001
        return {"phase": f"unreachable:{type(e).__name__}:{getattr(e, 'code', '')}"}


def publish(model: str, url: str, phase: str, tail: str) -> None:
    gt = os.environ["GITHUB_TOKEN"]
    d = "/tmp/endpoints"
    for attempt in range(6):
        shutil.rmtree(d, ignore_errors=True)
        subprocess.run(f"git clone -q --depth 1 --branch model-endpoints https://x-access-token:{gt}@github.com/{REPO}.git {d} 2>/dev/null || "
                       f"(git init -q {d} && git -C {d} checkout -q -b model-endpoints && git -C {d} remote add origin https://x-access-token:{gt}@github.com/{REPO}.git)", shell=True)
        now = int(time.time())
        open(f"{d}/{model}.json", "w").write(json.dumps({"model": model, "url": url, "t": now, "started": now, "run": "space-keeper", "phase": phase, "tail": tail}))
        g = "-c user.name=model-host -c user.email=host@users.noreply.github.com"
        r = subprocess.run(f"git -C {d} {g} add -A && git -C {d} {g} commit -q -m 'endpoint {model} {phase}' && git -C {d} push -q origin model-endpoints", shell=True)
        if r.returncode == 0:
            return
        time.sleep(3 + attempt * 2)


for model, (rid, prefix) in SPACES.items():
    rt = api.get_space_runtime(rid)
    stage = str(rt.stage)
    url = "https://" + rid.lower().replace("/", "-").replace("_", "-") + ".hf.space" + prefix
    print("KEEPER", model, "stage", stage)
    if stage in ("PAUSED", "SLEEPING", "RUNTIME_ERROR", "NO_APP_FILE", "CONFIG_ERROR", "STOPPED"):
        try:
            api.restart_space(rid)
            print("KEEPER", model, "restart requested")
        except Exception as e:  # noqa: BLE001
            print("KEEPER", model, "restart failed", type(e).__name__, str(e)[:150])
        publish(model, url, f"space-{stage.lower()}", "restarting")
        continue
    st = status(url, token(model))
    phase = str(st.get("phase", "?"))
    print("KEEPER", model, "phase", phase)
    ready = phase == "ready" or (model == "computer" and bool(st) and not phase.startswith("unreachable"))   # the hub reports its own status shape, no phase field
    publish(model, url, "ready" if ready else f"space-{phase}"[:40], json.dumps({"status": {k: st.get(k) for k in ("model", "identity_lora", "tldm", "motion_rows")}}, ensure_ascii=False))
