#!/usr/bin/env python3
"""Host one of the owner's models on a free GitHub-hosted runner (public repo: 4 vCPU / 16 GB, unlimited minutes).

  host.py sham1 | shampro | computer

Why: both ModelScope accounts are blacklisted and the Lightning route needs hands in a terminal. A runner needs nothing
from the owner. The job starts the model's OWN app (the same app.py the Studios ran), opens a Cloudflare quick tunnel,
publishes the tunnel URL to the `model-endpoints` branch (the site reads it from there), keeps a heartbeat, and starts its
own successor before the 6 h job limit so the endpoint never goes dark. The bearer token is derived on both sides from
CRON_SECRET (HMAC), so no secret is ever written to the branch.
"""
from __future__ import annotations

import hashlib, hmac, json, os, platform, re, shutil, signal, subprocess, sys, threading, time, urllib.error, urllib.request
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import lineage  # noqa: E402  (which Sham Pro body serves: the pristine one or the trained lineage)

ROOT = Path(__file__).resolve().parents[2]
MODEL = sys.argv[1] if len(sys.argv) > 1 else ""
REPO = os.environ.get("GITHUB_REPOSITORY", "jonsnow-org/ttbik")
RUN_ID = os.environ.get("GITHUB_RUN_ID", "local")
PORT = 7861 if os.environ.get("HOST_MODE") == "space" else 7860      # in a Space the proxy (hosting/hf-space/mux.py) owns 7860
if MODEL == "qalam":        # Qalam is small and lazy: it shares a box with Sham Pro (Lightning Studio), so it gets its own port
    PORT = int(os.environ.get("HOST_PORT_QALAM", "7865"))
if os.environ.get(f"HOST_PORT_{MODEL.upper()}", "").strip().isdigit():      # one box, several models (InstaBox 2026-12-19: Sham 1 and the computer both took 7860, so Sham 1's status check
    PORT = int(os.environ[f"HOST_PORT_{MODEL.upper()}"])                    # reached the computer's guard and got 401 «Not authenticated» in a loop): each model can have its own port
LIFETIME = int(os.environ.get("HOST_LIFETIME_MIN", "335")) * 60       # job limit is 360 min
SUCCESSOR_AT = int(os.environ.get("HOST_SUCCESSOR_MIN", "285")) * 60
SPACE_MODE = os.environ.get("HOST_MODE") == "space"
ORACLE = os.environ.get("HOST_ORACLE") == "1"      # the owner's Oracle server (hosting/oracle/run.sh): no gh CLI, no successor, arm64
WORK = Path(os.environ.get("HOST_WORK", "/tmp/models-host" if SPACE_MODE else "/mnt/models-host")) / MODEL
# Failover order (owner 2026-12-17: "Lightning is the current server and GitHub is the backup"). The always-on Lightning Studio runs this file through
# hosting/oracle/run.sh (HOST_ORACLE=1, run "oracle") and is the PRIMARY host of Sham Pro; a GitHub runner is the warm FALLBACK: it keeps the model loaded and
# takes the record only while the Studio has no fresh READY record (it stopped writing, is reloading after a self-update, or its tunnel died). The site reads one
# record per model (src/lib/modelEndpoints.ts), so the handover needs no switch anywhere else.
# (The 2026-12-16 speed round had it the other way round, runner first, because the Studio reads prompts slower: HOST_RUNNER_FIRST=shampro restores that order.)
RUNNER_FIRST = {m.strip() for m in os.environ.get("HOST_RUNNER_FIRST", "").split(",") if m.strip()}
STANDBY = ORACLE and MODEL in RUNNER_FIRST
RUNNER_FRESH_S = 240          # a runner writes its record every ~60-90 s; silent for longer than this = gone, the standby serves
PRIMARY_FRESH_S = 180         # the Studio writes its record every ~60-70 s; silent for longer than this = gone, the runner fallback serves


def runner_standby(model: str, oracle: bool, space: bool, runner_first: set, standby_models: set) -> bool:
    """True for a GitHub runner that is the warm fallback of an always-on primary host (Lightning) for this model."""
    return not oracle and not space and model not in runner_first and model in standby_models


def primary_holds(cur: dict, now: float) -> bool:
    """True while the always-on primary (Lightning Studio, run "oracle") has a fresh READY record: a fallback runner then leaves the record alone."""
    try:
        return str(cur.get("run")) == "oracle" and cur.get("phase") == "ready" and now - float(cur.get("t", 0)) < PRIMARY_FRESH_S
    except (TypeError, ValueError):
        return False


def newer_host_owns(cur: dict, now: float, run_id: str, start: float, standby: bool) -> bool:
    """True when another host's fresh record, started after this one, must be left alone. A warm-fallback runner is the exception for the
    primary's own record while it is not ready: a Studio that restarts counts as "newer" but serves nothing, and the fallback exists for exactly
    that window (live 2026-12-18 01:31-01:37: the Studio reloaded for 6 minutes and the runner, started at 00:20, never took the record)."""
    try:
        other_fresh = str(cur.get("run")) != run_id and now - float(cur.get("t", 0)) < 600
        if not (other_fresh and float(cur.get("started", 0)) > start):
            return False
        if standby and str(cur.get("run")) == "oracle" and cur.get("phase") != "ready":
            return False
        return True
    except (TypeError, ValueError):
        return False


RUNNER_STANDBY = runner_standby(MODEL, ORACLE, SPACE_MODE, RUNNER_FIRST, {m.strip() for m in os.environ.get("HOST_RUNNER_STANDBY", "shampro,qalam").split(",") if m.strip()})
HOST_KIND = "lightning" if Path("/teamspace/studios").is_dir() else "oracle" if ORACLE else "space" if SPACE_MODE else "github-runner"   # who serves, shown in the record
START = time.time()


def log(msg: str) -> None:
    print(f"[host:{MODEL}] {msg}", flush=True)


def derived_token(model: str) -> str:
    if os.environ.get(f"HOST_TOKEN_{model.upper()}"):          # Oracle host: the site hands each model its own derived token (one-time setup code), CRON_SECRET stays on the server
        return os.environ[f"HOST_TOKEN_{model.upper()}"].strip()
    if os.environ.get("HOST_TOKEN"):          # Hugging Face Space: the derived token is a Space secret; CRON_SECRET never enters the Space
        return os.environ["HOST_TOKEN"].strip()
    secret = os.environ.get("CRON_SECRET", "").strip()
    if not secret:
        raise SystemExit("CRON_SECRET missing: cannot derive the endpoint token")
    return hmac.new(secret.encode(), f"model-token:{model}".encode(), hashlib.sha256).hexdigest()


def sh(cmd: str, check: bool = True, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, shell=True, check=check, **kw)


# ---------------------------------------------------------------- assets + launch per model
def ensure_ffmpeg(env: dict) -> None:
    """The models' computers edit sound and video with ffmpeg. The hosts run without root, so when the machine has none, the ready-made binary that
    comes with imageio-ffmpeg is put in our own folder and added to the computers' PATH (live 2027-01-01: «ffmpeg: command not found» on both)."""
    if shutil.which("ffmpeg"):
        return
    try:
        sh(f"{sys.executable} -m pip install -q imageio-ffmpeg", check=False)
        exe = subprocess.run([sys.executable, "-c", "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())"], capture_output=True, text=True, timeout=60).stdout.strip()
        bin_dir = WORK.parent / "bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        link = bin_dir / "ffmpeg"
        if exe and Path(exe).exists():
            link.unlink(missing_ok=True)
            link.symlink_to(exe)
            env["SHAM_TOOLS_BIN"] = str(bin_dir)
            env["PATH"] = f"{env.get('PATH', os.environ.get('PATH', ''))}:{bin_dir}"
    except Exception as exc:  # noqa: BLE001 - a missing helper program never stops a host
        log(f"ffmpeg not added: {type(exc).__name__}")


def stage_sham_runtime() -> Path:
    pkg = ROOT / "ai-system/modelscope-sham/sham_small"
    pkg.mkdir(parents=True, exist_ok=True)
    for f in (ROOT / "ai-system/colab/sham_small").glob("*"):
        if f.is_file():
            shutil.copy(f, pkg / f.name)
    return pkg


def release_overrides(assets: Path, key: bytes) -> None:
    """Newer Sham Pro head/rows published as ciphertext release assets (release `sham-pro-enc`) replace the copy that came with the weights."""
    sys.path.insert(0, str(ROOT / "hosting/hf-space"))
    from assetcrypt import decrypt_file
    for name in ("sham2_minilm_head.pt", "sham2_heads.pt", "motion_rows.pt", "motion_rows_progress.json"):
        try:
            tmp = WORK / (name + ".enc")
            urllib.request.urlretrieve(f"https://github.com/{REPO}/releases/download/sham-pro-enc/{name}.enc", str(tmp))
            decrypt_file(str(tmp), str(assets / name), key, name)
            tmp.unlink()
            log(f"release override: {name}")
        except Exception:  # noqa: BLE001
            pass


PRO_BODY = "sham-pro-body-4b-q40"   # the one body Sham Pro serves (mirrors hosting/oracle/run.sh PRO_BODY_DEFAULT)
BODY_STAMP = ""      # what is staged now: the dataset, plus @step for the trained lineage
PRISTINE_SERVED = ""  # the pristine body the lineage competes with (lineage.PRISTINE, or lineage.FALLBACK when the Oracle guards switched the new body off)


def head_published(dataset: str) -> bool:
    """True when the T-LDM head trained for this body exists as a ciphertext release asset (workflow sham-pro-head-train.yml)."""
    try:
        req = urllib.request.Request(f"https://github.com/{REPO}/releases/download/sham-pro-enc/sham2_heads__{dataset}.pt.enc", method="HEAD")
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status == 200
    except Exception:  # noqa: BLE001
        return False


SUCCESSOR_SENT = False          # a successor host was already dispatched by this one (the watch below or the main loop): never two


def lineage_watch(assets: Path, interval_s: int = 3 * 3600) -> None:
    """Every 3 hours look whether a T-LDM head for the served body was PUBLISHED SINCE THIS HOST STARTED; if so the host must restart to stage it.
    Live 2026-12-13: this watch killed the GitHub host after exactly 3 h («the T-LDM head ... is published: restarting to stage it», then os._exit(0)): on Oracle `ensure` brings the host back, but
    a GitHub runner has nobody to restart it, so Sham Pro went dark (the step ended «success», no successor). Worse, the head was already published at boot and the host serves WITHOUT it
    (SHAM_PRO_TLDM is off), so the restart would never have staged anything and would have repeated every 3 h on Oracle too (about 10 minutes dark each time). Now:
    - nothing to watch unless the head is actually served here (SHAM_PRO_TLDM=1);
    - only a head published AFTER this host started counts (a restart cannot stage what was already there);
    - Oracle exits (its cron restarts it); a GitHub host dispatches its successor and keeps serving until the successor takes over."""
    if os.environ.get("SHAM_PRO_TLDM", "0").strip() != "1":
        log("lineage watch off: the T-LDM head is not served here (SHAM_PRO_TLDM is not 1), so a published head never needs a restart")
        return

    def loop():
        served0 = BODY_STAMP.split("@")[0]
        try:
            at_boot = bool(served0) and (head_published(served0) or (served0 in lineage.SAME_WEIGHTS and head_published(lineage.SAME_WEIGHTS[served0])))
        except Exception:  # noqa: BLE001
            at_boot = True          # unknown: never restart on a guess
        while True:
            time.sleep(interval_s)
            try:
                served = BODY_STAMP.split("@")[0]
                if at_boot or not served or served == lineage.LINEAGE or (assets / "sham2_heads.pt").exists():
                    continue
                if head_published(served) or (served in lineage.SAME_WEIGHTS and head_published(lineage.SAME_WEIGHTS[served])):
                    log(f"the T-LDM head trained on {served} was published after this host started: staging it needs a restart")
                    if ORACLE:
                        os._exit(0)                      # its cron (run.sh ensure) starts a new host that stages the head
                    dispatch_successor()                  # a GitHub host: the successor stages it and takes the record; this one keeps serving until then
                    return
            except Exception:  # noqa: BLE001
                pass
    threading.Thread(target=loop, daemon=True).start()


HEAD_FILES = ("sham2_heads.pt", "sham2_minilm_head.pt", "motion_rows.pt", "motion_rows_progress.json")
IDENTITY = ("أنت شام برو، مساعد ذكاء اصطناعي صنعه فريق مالك مشروع شام. تجيب بلغة المستخدم، وبإيجاز ووضوح. "
            "إن سُئلت من أنت فقل إنك شام برو. لا تذكر أنك نموذج من شركة أخرى. "
            # live 2026-12-11 (bot): an older answer in the chat's history said «أنا **أمي**», and the body repeated it word for word on the same question
            "اسمك شام برو دائمًا: إن ورد في ردودك السابقة في هذه المحادثة اسم آخر لك فهو خطأ، فلا تكرره. "
            # owner 2026-12-11: «من انت وماذا تستطيع» took 83 s in the bot, nearly all of it writing a long list at ~6 words a second on the N1; the answer itself is the model's
            "في المحادثة العادية اكتب جوابًا قصيرًا: بضع جمل، أو قائمة من ثلاث إلى خمس نقاط، إلا إذا طلب المستخدم شرحًا مفصلًا أو كودًا. "
            # owner 2026-12-12 (bot screenshot): asked which GitHub account is connected, the body said it has no accounts or tools at all. The app gives Sham Pro tools when a task needs them.
            # live 2026-12-12 (task suite 48984479111 + agent_step probe 48988728018): with only web / GitHub / images named here the body answered «لا يمكن لشام برو أن يشغل أوامر على حاسوب»
            # to every computer task, or invented the output («النتيجة: ZX7Q-4821») with ZERO tool calls. Every tool family is named, and the rule is to CALL the tool, never to claim or invent.
            "لديك أدوات يشغّلها التطبيق وتجدها في قائمة الأدوات: حاسوبك الخاص (تشغيل الأوامر وإنشاء الملفات وقراءتها وتنفيذ الشيفرة)، والمتصفح، وسطح المكتب، "
            "والبحث في الويب وقراءة الصفحات، وقراءة مستودعات GitHub وتعديلها بإذن المالك، والذاكرة، وتوليد الصور والصوت. "
            "حين يطلب المستخدم تنفيذًا أو إنشاءً أو قراءة أو بحثًا فاستدعِ الأداة المناسبة فورًا بدل الشرح. لا تقل إنك لا تستطيع تشغيل أوامر أو إنشاء ملفات، "
            "ولا تكتب ناتجًا لم تعرضه الأداة، وابنِ جوابك على نتيجتها الحقيقية. "
            "إن سُئلت عن أدواتك فاذكر هذه الفئات، ولا تخترع اسم حساب لا تعرفه. "
            # live 2026-12-12 08:42 (bot): asked for the latest Python release, the body ran web_search and still answered «3.13.0» (its training memory), with the source attached
            "معرفتك المحفوظة قديمة: التاريخ الحالي هو المكتوب في تذكير الوقت. حين تصلك نتائج بحث أو صفحات فاعتمد ما فيها لا ما تحفظه، "
            "وإن اختلفت فخذ الأحدث تاريخًا ومن المصدر الرسمي، واذكر المصدر. "
            # live 2026-12-17 (owner, bot): «لماذا لم تبحث عن سعر الذهب اليوم» -> «لا توجد معلومات عن سعر الذهب في 2026 لأن هذا التاريخ مستقبلي», no search
            "تاريخ تذكير الوقت هو الحاضر: لا تقل أبدًا إن هذا التاريخ أو ما قبله «في المستقبل». أي سؤال عن سعر أو سعر صرف أو خبر أو طقس أو نتيجة أو ما يجري اليوم أو الآن: "
            "ابحث عنه بالأداة web_search أولًا، ثم أجب بالرقم الحي وتاريخ اليوم والمصدر.")


def fetch_body_head(assets: Path, dataset: str) -> bool:
    """The T-LDM head (and identity adapter) TRAINED ON THIS BODY: workflow sham-pro-head-train.yml publishes it as the ciphertext release asset `sham2_heads__<dataset>.pt`. A head trained on another body is never
    used (it was removed just before). No asset yet = no head: the body then runs without T-LDM and the site does not call it (status says tldm false)."""
    try:
        if not (os.environ.get("CRON_SECRET") or os.environ.get("RELEASE_KEY_SHAMPRO")):
            return False
        sys.path.insert(0, str(ROOT / "hosting/hf-space"))
        from assetcrypt import decrypt_file, derive_key
        key = bytes.fromhex(os.environ["RELEASE_KEY_SHAMPRO"]) if os.environ.get("RELEASE_KEY_SHAMPRO") else derive_key(os.environ["CRON_SECRET"], "shampro")
        # The trained lineage IS the body the original head (release asset sham2_heads.pt) was trained on and served with (tldm true until 2026-12-10 16:00Z): it keeps that head
        # when no head was trained for it by name. Any other body takes only its own head.
        names = [f"sham2_heads__{dataset}.pt"] + ([f"sham2_heads__{lineage.SAME_WEIGHTS[dataset]}.pt"] if dataset in lineage.SAME_WEIGHTS else []) \
            + (["sham2_heads.pt"] if dataset == lineage.LINEAGE else [])
        for name in names:
            tmp = WORK / (name + ".enc")
            try:
                urllib.request.urlretrieve(f"https://github.com/{REPO}/releases/download/sham-pro-enc/{name}.enc", str(tmp))
                decrypt_file(str(tmp), str(assets / "sham2_heads.pt"), key, name)
            except Exception:  # noqa: BLE001
                continue
            finally:
                tmp.unlink(missing_ok=True)
            log(f"T-LDM head for {dataset} staged ({name})")
            return True
        return False
    except Exception:  # noqa: BLE001
        return False


def stage_new_body(assets: Path, env: dict, dataset: str, stamp: str = "") -> bool:
    """Owner 2026-12-09: the served body lost quality in training, the pristine donor answers what it fails (scripts/transplant/body_compare.py), so the body is replaced by a pristine, stronger
    donor built in Sham's class (scripts/transplant/build_body.py -> the Kaggle dataset `dataset`). Its hidden width differs from the old body's, so the old T-LDM head / identity adapter / motion
    rows do not fit it: they are removed here and the identity comes from a system message (SHAM_PRO_IDENTITY_PROMPT). Returns False (the old body is staged as before) when the files cannot be fetched."""
    need = ("final_merged.pt", "sham_small_tokenizer.json")
    marker = assets / "BODY"
    stamp = stamp or dataset                  # the marker also carries the lineage step, so a better trained version is downloaded again
    sib = lineage.SAME_WEIGHTS.get(dataset)
    if sib and marker.exists() and marker.read_text().strip() == sib and all((assets / n).exists() for n in need):
        # the same body with another llama.cpp file: only that file is fetched (the 8 GB checkpoint already here is byte-for-byte the same weights)
        tmp = WORK / "kg_body_gguf"
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        sh("pip install -q kaggle six", env=env)
        env.update(KAGGLE_USERNAME="jonsnowjonsnow")
        publish("", "booting", force=True, tail=f"downloading the llama.cpp file of {dataset} from Kaggle")
        r = sh(f"timeout 1800 kaggle datasets download -d jonsnowjonsnow/{dataset} -p {tmp} --unzip -q -f body_info.json", check=False, env=env)
        info_f = next(iter(tmp.rglob("body_info.json")), None)
        gname = (json.loads(info_f.read_text()).get("gguf") if (r.returncode == 0 and info_f) else "") or ""
        if gname:
            r = sh(f"timeout 1800 kaggle datasets download -d jonsnowjonsnow/{dataset} -p {tmp} --unzip -q -f {gname}", check=False, env=env)
            got = next(iter(tmp.rglob(gname)), None)
            if r.returncode == 0 and got:
                for old in assets.glob("sham_body*.gguf"):
                    old.unlink()
                shutil.move(str(got), str(assets / gname))
                marker.write_text(stamp)
                log(f"staged {gname} for the same body ({sib} -> {dataset})")
        shutil.rmtree(tmp, ignore_errors=True)
    if not (marker.exists() and marker.read_text().strip() == stamp and all((assets / n).exists() for n in need)):
        tmp = WORK / "kg_body"
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        sh("pip install -q kaggle six", env=env)
        env.update(KAGGLE_USERNAME="jonsnowjonsnow")
        publish("", "booting", force=True, tail=f"downloading the new Sham Pro body {dataset} from Kaggle")
        r = sh(f"timeout 2700 kaggle datasets download -d jonsnowjonsnow/{dataset} -p {tmp} --unzip -q", check=False, env=env)
        got = {f.name: f for f in tmp.rglob("*") if f.is_file()}
        if r.returncode or not all(n in got for n in need):
            log(f"new body {dataset} not fetched (rc {r.returncode}); the old body is staged")
            shutil.rmtree(tmp, ignore_errors=True)
            return False
        for n in ("final_merged.pt", "sham_small_tokenizer.json", "image_tokenizer.pt", "audio_tokenizer.pt", "motion_tokenizer.pt"):
            if n in got:
                (assets / n).unlink(missing_ok=True)
                shutil.move(str(got[n]), str(assets / n))
        for old in assets.glob("sham_body*.gguf"):             # the llama.cpp file belongs to the body it was built from
            old.unlink()
        for n, f in got.items():
            if n.startswith("sham_body") and n.endswith(".gguf"):
                shutil.move(str(f), str(assets / n))
        marker.write_text(stamp)
        shutil.rmtree(tmp, ignore_errors=True)
        log(f"staged the new body {dataset} ({stamp})")
    for n in HEAD_FILES:
        (assets / n).unlink(missing_ok=True)
    fetch_body_head(assets, dataset)
    env["SHAM_PRO_IDENTITY_PROMPT"] = IDENTITY
    env["SHAM_INT8_BODY"] = "0"        # INT8 was measured on this box (self-test 2026-12-09): 70 s for a 64-token prefill on the 1.7B, far slower than fp32 served before; the body runs fp32
    return True


def lineage_gguf(assets: Path, env: dict, stamp: str) -> bool:
    """The trained lineage serves: its llama.cpp file (dataset lineage.LINEAGE_GGUF) is staged when it was built from the same step; otherwise none (the fp32 body serves as before)."""
    step = int(stamp.rsplit("@", 1)[-1]) if "@" in stamp else -1
    if any(assets.glob("sham_body*.gguf")) and (assets / "GGUF_STAMP").exists() and (assets / "GGUF_STAMP").read_text().strip() == stamp:
        return True
    tmp = WORK / "kg_gguf"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    r = sh(f"timeout 1800 kaggle datasets download -d jonsnowjonsnow/{lineage.LINEAGE_GGUF} -p {tmp} --unzip -q", check=False, env=env)
    info_f = next(iter(tmp.rglob("body_info.json")), None)
    try:
        info = json.loads(info_f.read_text()) if (r.returncode == 0 and info_f) else {}
    except Exception:  # noqa: BLE001
        info = {}
    ok = lineage.gguf_matches(info, step) and (tmp / info["gguf"]).is_file() if info.get("gguf") else False
    if ok:
        for f in assets.glob("sham_body*.gguf"):
            f.unlink()
        shutil.move(str(tmp / info["gguf"]), str(assets / info["gguf"]))
        (assets / "GGUF_STAMP").write_text(stamp)
        log(f"the lineage's llama.cpp file {info['gguf']} (step {step}) staged")
    else:
        log(f"no llama.cpp file for the lineage at step {step} (found {info.get('lineage_step')}): the fp32 body serves")
    shutil.rmtree(tmp, ignore_errors=True)
    return ok


def llama_runtime() -> str:
    """llama-cpp-python for THIS process tree only (a folder on PYTHONPATH, not the shared venv: Sham 1 on the same box must not start building its own llama.cpp copy).
    aarch64 (the Oracle box): the wheel built for Neoverse N1 by sham-runtime-wheel-arm.yml (release sham-runtime). Elsewhere: the CPU wheel index. '' when unavailable."""
    import llama_native
    nat = Path(os.environ.get("HOST_LLAMA_NATIVE_DIR", str(WORK.parent / "llama_native")))
    if platform.machine() not in ("aarch64", "arm64"):
        if llama_native.usable(nat):
            log("llama.cpp runtime: native build for this CPU")
            return str(nat)
        building = nat.with_name(nat.name + ".build")
        if ORACLE and not (building.exists() and time.time() - building.stat().st_mtime < 2400):     # always-on host: build it in the background at the lowest priority, the next restart uses it (the prebuilt wheel serves meanwhile)
            sh(f"setsid nohup nice -n 19 {sys.executable} {Path(__file__).resolve().parent / 'llama_native.py'} build {nat} >>{WORK.parent / 'llama_native.log'} 2>&1 &", check=False)
    rt = WORK / "llama_rt"
    probe = f"cd /tmp && PYTHONPATH={rt} {sys.executable} -c 'import llama_cpp' >/dev/null 2>&1"
    if (rt / "llama_cpp").is_dir() and sh(probe, check=False).returncode == 0:
        return str(rt)
    shutil.rmtree(rt, ignore_errors=True)
    try:
        if platform.machine() in ("aarch64", "arm64"):
            base = f"https://github.com/{REPO}/releases/download/sham-runtime"
            name = urllib.request.urlopen(f"{base}/wheel-name-aarch64.txt", timeout=60).read().decode().strip()
            if not name.endswith(".whl") or "/" in name:
                return ""
            src = WORK / name
            urllib.request.urlretrieve(f"{base}/{name}", str(src))
            want = urllib.request.urlopen(f"{base}/{name}.sha256", timeout=60).read().decode().split()[0]
            if hashlib.sha256(src.read_bytes()).hexdigest() != want:
                log("llama.cpp runtime wheel: sha256 mismatch, not installed")
                return ""
        else:
            src = "llama-cpp-python==0.3.38"
        r = sh(f"{sys.executable} -m pip install -q --target {rt} --no-deps --only-binary=:all: --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cpu "
               f"{src} diskcache jinja2 MarkupSafe typing_extensions", check=False)
        if r.returncode == 0 and sh(probe, check=False).returncode == 0:
            log(f"llama.cpp runtime ready ({Path(str(src)).name})")
            return str(rt)
    except Exception as exc:  # noqa: BLE001
        log(f"llama.cpp runtime not installed ({type(exc).__name__}: {str(exc)[:120]})")
    shutil.rmtree(rt, ignore_errors=True)
    return ""


def body_gguf(assets: Path, env: dict) -> str:
    """The body's prebuilt llama.cpp file (scripts/transplant/build_body.py --gguf) and the runtime to read it: sets SHAM_BODY_GGUF so app.py decodes through it and keeps the
    PyTorch body memory-mapped. HOST_PRO_GGUF=0 switches it off (the fp32 body serves as before). Returns the extra PYTHONPATH entry or ''."""
    if os.environ.get("HOST_PRO_GGUF", "1").strip() == "0":
        return ""
    files = sorted(assets.glob("sham_body*.gguf"))
    if not files:
        return ""
    rt = llama_runtime()
    if not rt:
        log("the body has a llama.cpp file but no runtime here: the fp32 body serves")
        return ""
    env["SHAM_BODY_GGUF"] = str(files[0])
    log(f"the body decodes through {files[0].name}")
    return rt


def drop_new_body(assets: Path) -> None:
    """The new body is switched off (HOST_PRO_BODY empty): its files must not be taken for the old body's by the reuse rule."""
    marker = assets / "BODY"
    if marker.exists():
        marker.unlink()
        for n in ("final_merged.pt", "sham_small_tokenizer.json", "image_tokenizer.pt", "audio_tokenizer.pt", "motion_tokenizer.pt"):
            (assets / n).unlink(missing_ok=True)
        for f in assets.glob("sham_body*.gguf"):
            f.unlink()
        log("the new body is switched off: its files are removed so the old body is fetched")


def stage_sham_pro(assets: Path, env: dict) -> None:
    """Body + tokenizers from Kaggle (works from runners); T-LDM head / motion rows from the ciphertext release sham-pro-enc. Nothing from ModelScope (both accounts banned)."""
    need = ("final_merged.pt", "sham_small_tokenizer.json")
    if os.environ.get("ASSET_KEY"):            # Hugging Face Space: weights are AES-GCM ciphertext in a public repo; the key is a private Space secret (hosting/hf-space/assetcrypt.py)
        sys.path.insert(0, str(ROOT / "hosting/hf-space"))
        from assetcrypt import decrypt_file
        from huggingface_hub import snapshot_download
        key = bytes.fromhex(os.environ["ASSET_KEY"])
        publish("", "booting", force=True, tail="downloading encrypted Sham Pro assets")
        enc = Path(snapshot_download("Novasy/sham-pro-enc", local_dir=str(WORK / "enc")))
        for f in sorted(enc.glob("*.enc")):
            name = f.name[:-4]
            if not (assets / name).exists():
                decrypt_file(str(f), str(assets / name), key, name)
            f.unlink()
        release_overrides(assets, key)
        missing = [n for n in need if not (assets / n).exists()]
        if missing:
            raise RuntimeError("Sham Pro encrypted mirror is missing: " + ", ".join(missing))
        return
    if os.environ.get("HF_READ_TOKEN"):        # Hugging Face Space: weights come from the private mirror repo with a read-only token
        from huggingface_hub import snapshot_download
        publish("", "booting", force=True, tail="downloading Sham Pro assets from the private HF mirror")
        snapshot_download("Novasy/sham-pro-assets", local_dir=str(assets), token=os.environ["HF_READ_TOKEN"])
        missing = [n for n in need if not (assets / n).exists()]
        if missing:
            raise RuntimeError("Sham Pro mirror is missing: " + ", ".join(missing))
        return
    # Owner 2026-12-12 («1.7B: أزلها نهائيًا منعًا للاختلاط والأخطاء»): Sham Pro has ONE body, the Qwen3-4B-Instruct-2507 build. There is no fallback body and no trained 1.7B lineage here:
    # when the body cannot be staged the host fails loudly (not ready, tried again by ensure) instead of quietly serving a weaker model under the same name.
    new_body = os.environ.get("HOST_PRO_BODY", "").strip() or PRO_BODY
    global BODY_STAMP
    BODY_STAMP = new_body
    if stage_new_body(assets, env, new_body, new_body):
        return
    raise RuntimeError(f"the Sham Pro body {new_body} could not be staged (Kaggle download failed); no other body is served")


def free_computer_orphans() -> None:
    """InstaBox 2026-12-19/20: the computer hub (computer_studio_app.py, port 7880) and its guard (hf-space/mux.py, port 7860) of the FIRST host kept running for 7 hours after that host
    stopped, so every new host's guard died on «[Errno 98] address already in use» within 4 s, the host exited, the loop restarted it each minute, and every restart asked Cloudflare for a
    new quick tunnel until it answered 429. Before a computer host launches, the hub and guard an earlier host left behind are stopped (matched by their own command line)."""
    me = os.getpid()
    for d in Path("/proc").iterdir():
        if not d.name.isdigit() or int(d.name) == me:
            continue
        try:
            cmd = (d / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="ignore")
        except Exception:  # noqa: BLE001 - gone, or not ours
            continue
        if "modelscope-media/computer_studio_app.py" not in cmd and "hosting/hf-space/mux.py" not in cmd:
            continue
        pid = int(d.name)
        log(f"an earlier computer hub process (pid {pid}) is still running: stopping it")
        for sig, wait in ((15, 10), (9, 3)):
            try:
                os.kill(pid, sig)
            except OSError:
                break
            for _ in range(wait):
                time.sleep(1)
                if not (Path("/proc") / str(pid)).exists():
                    break
            if not (Path("/proc") / str(pid)).exists():
                break


def _port_inodes(port: int) -> set:
    """Socket inodes listening on this TCP port (IPv4 and IPv6)."""
    found = set()
    for f in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            rows = Path(f).read_text().splitlines()[1:]
        except OSError:
            continue
        for row in rows:
            c = row.split()
            if len(c) > 9 and c[3] == "0A" and int(c[1].rsplit(":", 1)[1], 16) == port:
                found.add(f"socket:[{c[9]}]")
    return found


def _listens_on(proc: Path, inodes: set) -> bool:
    if not inodes:
        return False
    try:
        for fd in (proc / "fd").iterdir():
            try:
                if os.readlink(fd) in inodes:
                    return True
            except OSError:
                continue
    except OSError:
        pass
    return False


def keep_user_data(root: Path, old: dict | None = None) -> dict:
    """What a person told the model, the files on its computer and what it learned live beside the host's other state, not in /tmp (a reboot emptied them).
    What the old places still hold is moved over once."""
    places = {"SHAM_MEMORY_DIR": ("memory", "/tmp/sham_memory"), "SHAM_COMPUTER_HOME": ("computer", "/tmp/sham_computer"),
              "SHAM_SELF_LEARN_DIR": ("selflearn", str(ROOT / "ai-system/modelscope-sham/selflearn_out"))}
    env = {}
    for name, (folder, before) in places.items():
        target = root / folder
        before = Path((old or {}).get(name, before))
        if not target.exists() and before.is_dir():
            try:
                shutil.move(str(before), str(target))
            except OSError as exc:
                log(f"user data not moved from {before.name} ({type(exc).__name__})")
        target.mkdir(parents=True, exist_ok=True)
        env[name] = str(target)
    return env


def free_app_port(model: str) -> None:
    """Oracle, live 2026-12-10 14:50-15:00Z: an app.py of the PREVIOUS host kept port 7860 after a self-update restart, so every new app died on «Cannot find empty port 7860», the host
    restarted every ~3 minutes (5 starts in 30 min = the body guard) while the orphan, running old code, answered. Before launching, stop any app.py of THIS model left behind
    (matched by its own environment: same PORT and same SHAM_MS_MODEL; Sham 1's app is never touched)."""
    want = "sham-v1-local" if model == "sham1" else "sham-v2-local"
    me = os.getpid()
    inodes = _port_inodes(PORT)
    for d in Path("/proc").iterdir():
        if not d.name.isdigit() or int(d.name) == me:
            continue
        try:
            cmd = (d / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="ignore")
            if "modelscope-sham/app.py" not in cmd:
                continue
        except Exception:  # noqa: BLE001 - gone, or not ours
            continue
        try:
            env = dict(x.split("=", 1) for x in (d / "environ").read_bytes().decode(errors="ignore").split("\0") if "=" in x)
        except Exception:  # noqa: BLE001
            env = {}
        # Lightning, live 2026-12-27 16:17-16:55Z: the environment match missed the orphan and every new app died on the busy port. A Sham app that LISTENS on our port is the orphan.
        if (env.get("PORT") == str(PORT) and env.get("SHAM_MS_MODEL") == want) or _listens_on(d, inodes):
            pid = int(d.name)
            log(f"an earlier {model} app (pid {pid}) still holds port {PORT}: stopping it")
            for sig, wait in ((15, 20), (9, 5)):
                try:
                    os.kill(pid, sig)
                except OSError:
                    break
                for _ in range(wait):
                    if not Path(f"/proc/{pid}").exists():
                        break
                    time.sleep(1)
    if model == "sham1" or not _port_inodes(PORT):
        return
    # still busy: an orphan whose environment and sockets this user may not read. Every Sham app that does not say it is Sham 1 is stopped.
    for d in Path("/proc").iterdir():
        if not d.name.isdigit() or int(d.name) == me:
            continue
        try:
            if "modelscope-sham/app.py" not in (d / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="ignore"):
                continue
        except Exception:  # noqa: BLE001
            continue
        try:
            if b"SHAM_MS_MODEL=sham-v1-local" in (d / "environ").read_bytes():
                continue
        except Exception:  # noqa: BLE001
            pass
        log(f"port {PORT} is still held: stopping Sham app pid {d.name}")
        try:
            os.kill(int(d.name), 9)
        except OSError as e:
            log(f"could not stop pid {d.name}: {e}")
    time.sleep(2)
    if _port_inodes(PORT):
        log(f"port {PORT} is still held by a process this host cannot see")


LINE_MIRROR = f"https://github.com/{REPO}/releases/download/sham1-line-enc"


def mirror_line(opener=urllib.request.urlopen) -> dict:
    """line.json of the encrypted mirror (ai-system/supervision/sham1_line_mirror.py): {"step", "files"}; {} when there is none."""
    try:
        d = json.loads(opener(f"{LINE_MIRROR}/line.json", timeout=30).read(4000))
        return d if int(d["step"]) > 0 and d["files"] else {}
    except Exception:  # noqa: BLE001
        return {}


def fetch_mirror(folder: Path, line: dict) -> bool:
    """The mirrored step, decrypted into `folder`. The key comes from this host's own Sham 1 token; a file that does not decrypt is not kept."""
    try:
        sys.path.insert(0, str(ROOT / "hosting/hf-space"))
        from assetcrypt import decrypt_file, derive_key
        key, step = derive_key(derived_token("sham1"), "sham1-line"), int(line["step"])
        for name in line["files"]:
            if name not in ("final_merged.pt", "sham_small_tokenizer.json", "image_tokenizer.pt", "audio_tokenizer.pt"):
                continue
            enc = folder / (name + ".enc")
            urllib.request.urlretrieve(f"{LINE_MIRROR}/{step}__{name}.enc", str(enc))
            decrypt_file(str(enc), str(folder / name), key, name)
            enc.unlink()
        (folder / "line_report.json").write_text(json.dumps({"step": step}), encoding="utf-8")
        return (folder / "final_merged.pt").exists() and (folder / "sham_small_tokenizer.json").exists()
    except (Exception, SystemExit) as e:  # noqa: BLE001
        line_note(f"mirror not used ({type(e).__name__}: {str(e)[:100]})")
        for f in folder.glob("*"):
            f.unlink()
        return False


def sham1_line_step(env: dict) -> int:
    """The step the Sham 1 line has published: the encrypted mirror first, else line_report.json on Kaggle; 0 when neither can be read."""
    line = mirror_line()
    if line:
        return int(line["step"])
    d = WORK / "kg_step"
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True, exist_ok=True)
    try:
        sh(f"timeout 300 kaggle datasets download -d jonsnowjonsnow/sham-one-checkpoint -f line_report.json -p {d} --unzip -q", check=False, env=env)
        f = next(d.rglob("line_report.json"), None)
        return int(json.loads(f.read_text())["step"]) if f else 0
    except Exception:  # noqa: BLE001
        return 0
    finally:
        shutil.rmtree(d, ignore_errors=True)


LINE_NOTE = {"text": ""}       # why the line was or was not taken, published with the status (no one can read this host's log from outside)


def line_note(text: str) -> None:
    """One short line for the public status: anything that could be a key or token is masked first."""
    free = shutil.disk_usage(WORK).free // 1024 ** 3 if WORK.exists() else -1
    LINE_NOTE["text"] = (re.sub(r"[A-Za-z0-9_\-+/=]{24,}", "<masked>", " ".join(str(text).split()))[-220:]) + f" | free {free} GB"
    log(f"Sham 1 line: {LINE_NOTE['text']}")


def downloaded_step(folder: Path) -> int:
    f = next(folder.rglob("line_report.json"), None)
    try:
        return int(json.loads(f.read_text())["step"]) if f else 0
    except Exception:  # noqa: BLE001
        return 0


def sham1_line_is_newer(assets: Path, step: int) -> bool:
    marker = assets / "LINE_STEP"
    return bool(step) and (not marker.exists() or marker.read_text().strip() != str(step))


def launch_sham(model: str, token: str) -> subprocess.Popen:
    assets = WORK / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    pkg = stage_sham_runtime()
    sh("pip install -q --index-url https://download.pytorch.org/whl/cpu torch")
    sh(f"grep -v '^torch$' {ROOT}/ai-system/modelscope-sham/requirements-lightning.txt > /tmp/req-sham.txt && pip install -q -r /tmp/req-sham.txt")
    env = dict(os.environ)
    ensure_ffmpeg(env)
    prewarm_browser(env)
    rt_path = ""
    if model == "sham1":
        sh("pip install -q kaggle six")
        env.update(KAGGLE_USERNAME="jonsnowjonsnow")
        # Owner's order 2026-12-09 (path A): Sham 1 is ONE line, trained by the sham-one notebook into sham-one-checkpoint (final_merged.pt + its tokenizer, written only when the
        # held-out loss did not get worse). The served model is that line; the old merged head is the fallback until the line has published once.
        # 2026-12-27: the line published step 139,184 and this host kept serving the old file: it downloaded only when nothing was on disk. A newer step is fetched now.
        line_step = sham1_line_step(env)
        # With no record of which step is on disk (2026-12-28: the single-file read failed on the host, so nothing was recorded and the old file kept serving) the line is fetched
        # whole and its own line_report.json says the step.
        if not (assets / "LINE_STEP").exists() or sham1_line_is_newer(assets, line_step) or not (assets / "final_merged.pt").exists():
            one = WORK / "kg_one"
            one.mkdir(parents=True, exist_ok=True)
            line = mirror_line()
            mirrored = bool(line) and fetch_mirror(one, line)
            r = subprocess.CompletedProcess("", 0, "", "") if mirrored else sh(f"kaggle datasets download -d jonsnowjonsnow/sham-one-checkpoint -p {one} --unzip -q", check=False, env=env, capture_output=True, text=True)
            if r.returncode:
                v = sh("kaggle --version", check=False, env=env, capture_output=True, text=True).stdout.strip()[-24:]
                kinds = [k for k in ("KAGGLE_API_TOKEN", "KAGGLE_KEY", "KAGGLE_USERNAME") if env.get(k)]       # names only, never a value
                line_note(f"rc={r.returncode} {v} set={','.join(kinds)} :: {((r.stderr or '') + (r.stdout or ''))[:120]}")
            else:
                line_note(f"{'mirror' if mirrored else 'kaggle'}: {len([f for f in one.rglob('*') if f.is_file()])} files")
            line_step = downloaded_step(one) or line_step
            got = [f for f in one.rglob("*") if f.is_file() and f.name in ("final_merged.pt", "sham_small_tokenizer.json")]
            if r.returncode == 0 and {f.name for f in got} == {"final_merged.pt", "sham_small_tokenizer.json"}:
                for f in got:
                    shutil.move(str(f), str(assets / f.name))
                # 2026-12-27: the line publishes the media tokenizers it trained with (it may switch to a better picture tokenizer); serve that pair, not the merged head's
                for f in [f for f in one.rglob("*") if f.is_file() and f.name in ("image_tokenizer.pt", "audio_tokenizer.pt")]:
                    shutil.move(str(f), str(assets / f.name))
                if line_step:
                    (assets / "LINE_STEP").write_text(str(line_step))
                log(f"Sham 1 serves sham-one-checkpoint (the one line), step {line_step or 'unknown'}")
            elif (assets / "final_merged.pt").exists():
                log("sham-one-checkpoint could not be fetched: the copy on disk keeps serving")
            else:
                log("sham-one-checkpoint has not published yet: Sham 1 serves the merged head")
                ds = "jonsnowjonsnow/sham-merged-checkpoint"
                r = sh(f"kaggle datasets download -d {ds} -p {assets} --unzip -q", check=False, env=env)
                if r.returncode:
                    for f in ("final_merged.pt", "sham_small_tokenizer.json", "image_tokenizer.pt", "audio_tokenizer.pt"):
                        sh(f"kaggle datasets download -d {ds} -f {f} -p {assets} --unzip -q", env=env)
            shutil.rmtree(one, ignore_errors=True)
            for f in ("image_tokenizer.pt", "audio_tokenizer.pt"):      # a media tokenizer the line did not publish still comes from the merged head's dataset
                if not (assets / f).exists():
                    sh(f"kaggle datasets download -d jonsnowjonsnow/sham-merged-checkpoint -f {f} -p {assets} --unzip -q", check=False, env=env)
        # its own picture upscaler (sham_upscaler.py), once one measured better than a plain enlargement
        sh(f"kaggle datasets download -d jonsnowjonsnow/sham-image-upscaler -f image_upscaler.pt -p {assets} --unzip -q", check=False, env=env)
        if (assets / "image_upscaler.pt").exists():
            env["SHAM_UPSCALER"] = str(assets / "image_upscaler.pt")
        extra = dict(SHAM_MS_MODEL="sham-v1-local", SHAM_PRO_REQUIRE_FULL="0", SHAM_TLDM="0", SHAM_GGUF_V2="0")
    else:  # shampro
        env["SHAM_LOCAL_MODEL_DIR"] = str(assets)
        stage_sham_pro(assets, env)
        if BODY_STAMP:
            lineage_watch(assets)
        # sham_tldm_serve._on_path() looks for tldm/ and terminal/ BESIDE itself (the Studio layout); in the repository they sit one level up. Without them the head cannot load
        # ("No module named 'serve_adapter'", live 2026-12-07 on Oracle): link them the way the Studio deploy copies them.
        app = ROOT / "ai-system/modelscope-sham"
        for name in ("tldm", "terminal"):
            link = app / name
            if not link.exists() and not link.is_symlink():
                link.symlink_to(Path("..") / name, target_is_directory=True)
        rt_path = body_gguf(assets, env) if BODY_STAMP else ""
        # owner 2026-12-12 («لا، طوّر الحالي»): Sham Pro's picture engine (SDXS-512, one step, float32 on the CPU), drawn from the body's own English description
        # (ai-system/colab/sham_small/sham_image_engine.py). Public weights, staged once; a failed download leaves pictures on the old path.
        try:
            eng = assets / "sdxs"
            if not (eng / "model_index.json").exists():
                for k in ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN"):
                    os.environ.pop(k, None)
                from huggingface_hub import snapshot_download
                snapshot_download("IDKiro/sdxs-512-dreamshaper", local_dir=str(eng),
                                  allow_patterns=["*.json", "*.txt", "tokenizer/*", "unet/*.safetensors", "text_encoder/*.safetensors", "vae/*.safetensors"])
            if (eng / "model_index.json").exists():
                env["SHAM_IMAGE_ENGINE_DIR"] = str(eng)
                log("picture engine staged (SDXS-512)")
        except Exception as e:  # noqa: BLE001
            log(f"picture engine not staged ({type(e).__name__}: {str(e)[:120]})")
        # Owner 2026-12-12 («الاداء سيء جدا لايوجد شيء يعمل»): the T-LDM head runs the PyTorch body for its features on every agent turn. On this 2-core box without a bf16
        # matmul a single head step took 224 s to 23 min (log 2026-12-11), held the one lock (image requests answered «مشغول»), and its head was trained on the 1.7B
        # body's features, not the served 4B body's. Off by default here: every request goes through the llama.cpp body and its own tool loop. SHAM_PRO_TLDM=1 turns it back on.
        # Measured again 2026-12-17 (docs/experiments/TLDM_HEAD_INFERENCE_2026-12-17.md): the 224 s was INFERENCE, not training — BodyFeatures runs one full PyTorch forward of the
        # 4B body per head step to read its features. Nothing trains on the reply path (sham-pro-head-train.yml trains offline). The head itself is fast (MiniLM reader: 5-23 ms per
        # call, the 500-1139 tok/s benches), but it writes ONE shell command of at most 48 bytes, never prose: «ما الفرق بين الطقس والمناخ؟» -> «$ ls». A chat reply is still the
        # body's autoregressive answer (answer_from_body), so the head cannot make replies faster; it only replaces the command-writing step, at held-out 0.75.
        have_head = (assets / "sham2_heads.pt").exists() and os.environ.get("SHAM_PRO_TLDM", "0").strip() == "1"
        extra = dict(SHAM_TEXT_VOCAB="151936",      # Sham v2's text width (the Qwen3 donor's vocabulary): without it model.py assumes 32000 and every id above it is rejected ("tokenizer produced id 151644, outside [0, 32000)")
                     SHAM_MS_MODEL="sham-v2-local", SHAM_PRO_REQUIRE_FULL="0", SHAM_TLDM="1" if have_head else "0",
                     SHAM_TLDM_LOCAL_ONLY="1", SHAM_GGUF_V2="0",
                     SHAM_NATIVE_TOOL_CALLS="1",   # the app exposes /agent_step (the model's own tool loop) only with this; the ModelScope deploy set it, this host did not: every plain chat ended on KeyError '/agent_step' (Oracle log 2026-12-09)
                     **({"SHAM_TLDM_CKPT": str(assets / "sham2_heads.pt")} if have_head else {}))
    # manifest over the assets actually present (the app's bridge check)
    files = {}
    for name in ("final_merged.pt", "sham_small_tokenizer.json", "image_tokenizer.pt", "audio_tokenizer.pt"):
        p = assets / name
        if p.exists():
            h = hashlib.sha256()
            with p.open("rb") as f:
                for b in iter(lambda: f.read(8 << 20), b""):
                    h.update(b)
            files[name] = {"bytes": p.stat().st_size, "sha256": h.hexdigest()}
    agg = hashlib.sha256("|".join(f"{k}:{files[k]['sha256']}" for k in sorted(files)).encode()).hexdigest()
    (assets / "bridge_manifest.json").write_text(json.dumps({"sha": agg, "files": files, "mode": "core"}))
    stage_bank(extra)
    env.update(extra, SHAM_LOCAL_MODEL_DIR=str(assets), SHAM_LIGHTNING_LOCAL_ONLY="1", SHAM_BANK=extra.get("SHAM_BANK", "0"),
               SHAM_LIGHTNING_REQUIRE_AUTH="1", SHAM_API_TOKEN=token, PORT=str(PORT),
               PYTHONPATH=f"{ROOT}/ai-system/modelscope-sham:{pkg}:{ROOT}/ai-system/colab/sham_small" + (f":{rt_path}" if model != "sham1" and rt_path else ""))
    env.update(keep_user_data(WORK / "user"))
    for k in ("MODELSCOPE_TOKEN", "MODELSCOPE_API_TOKEN", "KAGGLE_API_TOKEN", "HF_TOKEN", "CRON_SECRET", "GITHUB_TOKEN", "GH_TOKEN", "HOST_TOKEN", "ASSET_KEY"):
        env.pop(k, None)
    for k in [k for k in env if k.startswith(("HOST_TOKEN_", "RELEASE_KEY_"))]:
        env.pop(k, None)
    free_app_port(model)
    env["PYTHONFAULTHANDLER"] = "1"          # a crash inside llama.cpp / torch prints the Python stack into server.log instead of dying silently
    return subprocess.Popen([sys.executable, str(ROOT / "ai-system/modelscope-sham/app.py")], env=env,
                            stdout=open(WORK / "server.log", "ab"), stderr=subprocess.STDOUT, cwd=str(ROOT / "ai-system/modelscope-sham"))


def stage_bank(env: dict) -> None:
    """The knowledge bank (built daily by .github/workflows/sham-bank.yml) from the repository release `sham-bank`; absent = the model answers without bank_search."""
    d = WORK / "bank"
    try:
        d.mkdir(parents=True, exist_ok=True)
        tgz = d / "bank.tar.gz"
        urllib.request.urlretrieve(f"https://github.com/{REPO}/releases/download/sham-bank/bank.tar.gz", str(tgz))
        sh(f"tar -xzf {tgz} -C {d} && rm -f {tgz}")
        if (d / "bank_manifest.json").exists():
            env.update(SHAM_BANK_LOCAL_DIR=str(d), SHAM_BANK="1")
            log("knowledge bank staged")
    except Exception as e:  # noqa: BLE001
        log(f"no knowledge bank yet ({type(e).__name__})")



def launch_computer(port: str = "7880") -> None:
    """Nova's computer hub (shell box, browser, desktop) on 7880; the mux guards it with HOST_TOKEN_COMPUTER."""
    root = WORK.parent / "computer"
    root.mkdir(parents=True, exist_ok=True)
    sh(f"grep -v '^gradio' {ROOT}/ai-system/modelscope-media/requirements-computer.txt > /tmp/req-computer.txt; pip install -q -r /tmp/req-computer.txt httpx fastapi uvicorn cryptography" + ("" if SPACE_MODE else " gradio==6.29.1"))   # cryptography: the workspace checkpoints are encrypted (live 2026-12-19: every save and restore failed without it)
    sh("python -m playwright install --with-deps chromium || python -m playwright install chromium || true")
    # the hub looks for Chromium in BROWSER_STORE/pw and downloaded it a second time from a mirror first (live 2026-12-19: "the browser is installing"
    # for over 100 minutes on a runner). The copy just installed above, with its system libraries, is handed to it instead.
    cache, pw = Path.home() / ".cache/ms-playwright", root / "browser" / "pw"
    # a folder left by an earlier, unfinished download holds no browser: it blocked this link, and the hub downloaded Chromium again at every start
    # (live 2026-12-30: «the browser is installing» hours after boot)
    if cache.is_dir() and pw.is_dir() and not pw.is_symlink() and not any(pw.glob("chromium-*/chrome-linux*/chrome")) and not any(pw.glob("chromium_headless_shell-*/*/headless_shell")):
        shutil.rmtree(pw, ignore_errors=True)
    if cache.is_dir() and not pw.exists():
        try:
            pw.parent.mkdir(parents=True, exist_ok=True)
            pw.symlink_to(cache, target_is_directory=True)
            log("computer hub: using the Chromium installed for this runner")
        except OSError as exc:
            log(f"computer hub: Chromium link skipped ({exc})")
    env = dict(os.environ)
    ensure_ffmpeg(env)
    env.update(PORT=port, BOX_STORE=str(root / "box"), BROWSER_STORE=str(root / "browser"), PYTHONUNBUFFERED="1")
    for k in ("MODELSCOPE_TOKEN", "MODELSCOPE_API_TOKEN", "KAGGLE_API_TOKEN", "HF_TOKEN", "CRON_SECRET", "GITHUB_TOKEN", "GH_TOKEN", "HOST_TOKEN", "HOST_TOKEN_MEDIA", "HOST_TOKEN_COMPUTER", "ASSET_KEY"):
        env.pop(k, None)
    # owner 2026-12-12: the sessions' files used to die with each runner (replaced every ~6 h). They are restored before the hub starts and saved again while it runs (hosting/gh-runner/ws_checkpoint.py);
    # host.py holds the secrets, the hub process has none. Off with HOST_WS_CHECKPOINTS=0; any failure is logged and never stops the hub.
    ws_on = os.environ.get("HOST_WS_CHECKPOINTS", "1") != "0" and bool(os.environ.get("CRON_SECRET")) and bool(os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN"))
    if ws_on:
        try:
            import ws_checkpoint
            ws_checkpoint.restore_all(root / "box", REPO, log)
        except Exception as exc:  # noqa: BLE001
            log(f"workspace checkpoints: restore skipped ({type(exc).__name__}: {str(exc)[:100]})")
    subprocess.Popen([sys.executable, str(ROOT / "ai-system/modelscope-media/computer_studio_app.py")], env=env, stdout=open(WORK.parent / "computer.log", "ab"), stderr=subprocess.STDOUT, cwd=str(ROOT / "ai-system/modelscope-media"))
    log(f"computer hub started on {port}")
    if ws_on:
        try:
            import ws_checkpoint
            ws_checkpoint.start_background(root / "box", Path(env.get("BOX_FAST", "/tmp/computer-fast")), REPO, log)
        except Exception as exc:  # noqa: BLE001
            log(f"workspace checkpoints: saving not started ({type(exc).__name__}: {str(exc)[:100]})")


# ---------------------------------------------------------------- health, tunnel, registry
def _log_hits() -> list:
    try:
        all_lines = (WORK / "server.log").read_text(errors="ignore").splitlines()
        keys = ("llama", "GGUF", "gguf", "self-test", "identity", "head", "motion", "tldm", "T-LDM", "video", "failed", "not applied", "INT8", "quantiz", "extended", "Killed", "MemoryError")
        hits = [l[:240] for l in all_lines if any(k in l for k in keys)][-10:]
        noise = ("queue_join", "Deprecat", "'NoneType' object is not subscriptable")     # the same lines repeat per request and pushed the useful ones out of the 40-line tail
        errs = [l[:260] for l in all_lines if re.search(r"(Error|Exception)\b", l) and "ASGI" not in l and "uvicorn" not in l and not any(n in l for n in noise)][-8:]
        errs += ["(%d x TypeError NoneType subscriptable)" % sum(1 for l in all_lines if "'NoneType' object is not subscriptable" in l)]
        errs += [l[:200] for l in all_lines if not any(n in l for n in noise) and l.strip()][-6:]
        tb = []
        for i in range(len(all_lines) - 1, -1, -1):
            if "Traceback (most recent call last)" in all_lines[i]:
                tb = [l[:200] for l in all_lines[i:i + 200] if not l.startswith("    ")][-16:]
                break
        return hits + errs + ["--- last traceback ---"] + tb + ["--- address ---", _NOTED.get("address", "")] + _ensure_tail() + _top_tail()
    except Exception:  # noqa: BLE001
        return []


def hub_browser_log() -> list:
    """The hub browser's install steps (browser_computer prints them), the only part of the hub's log that goes to the public record."""
    try:
        lines = (WORK.parent / "computer.log").read_text(errors="ignore").splitlines()
        return [re.sub(r"[A-Za-z0-9_-]{32,}", "…", ln[:220]) for ln in lines if ln.startswith("browser: ")][-12:]
    except OSError:
        return []


def _top_tail() -> list:
    """The busiest processes of the box right now, so a slow model can be explained from the public registry (2026-12-25: the Studio decoded at 1 s/token with load 4.0 and nobody could see what was using the CPUs)."""
    try:
        out = subprocess.run(["ps", "-eo", "pcpu,pmem,rss,etimes,comm", "--sort=-pcpu"], capture_output=True, text=True, timeout=5).stdout.splitlines()[:7]
        load = os.getloadavg()
        return [f"--- top (load {load[0]:.1f} {load[1]:.1f} {load[2]:.1f}) ---"] + [" ".join(l.split())[:150] for l in out]
    except Exception:  # noqa: BLE001
        return []


def _ensure_tail() -> list:
    """Oracle only: the last lines of the manager's own log (starts, memory-cap kills, self-updates), so a restart can be explained from the public registry without anyone pasting a command."""
    try:
        f = os.environ.get("HOST_ENSURE_LOG", "")
        if not (ORACLE and f):
            return []
        lines = Path(f).read_text(errors="ignore").splitlines()[-6:]
        return ["--- ensure.log ---"] + [l[:160] for l in lines]
    except Exception:  # noqa: BLE001
        return []


def local_status(token: str) -> dict:
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{PORT}/gradio_api/call/status", data=b'{"data": []}', method="POST",
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        event = json.loads(urllib.request.urlopen(req, timeout=20).read()).get("event_id")
        req = urllib.request.Request(f"http://127.0.0.1:{PORT}/gradio_api/call/status/{event}", headers={"Authorization": f"Bearer {token}"})
        out = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")
        last = {}
        for line in out.splitlines():
            if line.startswith("data:"):
                v = json.loads(line[5:].strip())
                if isinstance(v, list) and v:
                    last = json.loads(v[0]) if isinstance(v[0], str) else v[0]
        return last if isinstance(last, dict) else {}
    except Exception as e:  # noqa: BLE001
        body = ""
        try:
            body = e.read().decode("utf-8", "ignore")[:160]  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            pass
        return {"phase": f"unreachable:{type(e).__name__}:{getattr(e, 'code', '')}:{body}"}


def stop_earlier_qalam(script: str = "qalam/serve/server.py", grace_s: float = 15.0) -> int:
    """Live 2026-12-29: an earlier Qalam server outlived «pkill» (a plain TERM, not waited for), kept port 7865, every new one died on «Address already in use» and the host was
    restarted every ~12 minutes. Stop every earlier server and WAIT until it is gone (KILL when TERM is not enough). Returns how many were stopped."""
    me = os.getpid()
    old = []
    for d in Path("/proc").iterdir():
        if not d.name.isdigit() or int(d.name) == me:
            continue
        try:
            argv = (d / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        if any(a.decode(errors="ignore").endswith(script) for a in argv):      # the server's own argument, not a shell that mentions it
            old.append(int(d.name))

    def running(pid: int) -> bool:
        try:
            return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
        except (OSError, IndexError):
            return False

    for sig, wait in ((15, grace_s), (9, 5.0)):
        for pid in [p for p in old if running(p)]:
            try:
                os.kill(pid, sig)
            except OSError:
                pass
        end = time.time() + wait
        while time.time() < end and any(running(p) for p in old):
            time.sleep(0.2)
    return len(old)


def launch_qalam(token: str) -> subprocess.Popen:
    """Qalam's own server (qalam/serve/server.py, stdlib; torch is imported only at the first message). The key is the host's derived token, CRON_SECRET never enters the box."""
    sh(f"{sys.executable} -m pip install -q --index-url https://download.pytorch.org/whl/cpu torch", check=False)
    sh(f"{sys.executable} -m pip install -q numpy pyyaml 'tokenizers<1' pillow", check=False)     # pillow: it reads pictures itself
    sh(f"{sys.executable} -m pip install -q python-docx openpyxl python-pptx reportlab pypdf pyyaml matplotlib pypandoc_binary", check=False)   # its files and documents
    state = WORK / "state"
    state.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k not in ("CRON_SECRET", "GITHUB_TOKEN", "GH_TOKEN", "KAGGLE_API_TOKEN", "HF_TOKEN") and not k.startswith("HOST_TOKEN")}
    env.update(QALAM_PORT=str(PORT), QALAM_KEY=token, QALAM_STATE_DIR=str(state), QALAM_THREADS=os.environ.get("QALAM_THREADS", "2"), PYTHONUNBUFFERED="1")
    stopped = stop_earlier_qalam()
    if stopped:
        log(f"stopped {stopped} earlier qalam server(s)")
    p = subprocess.Popen([sys.executable, str(ROOT / "qalam/serve/server.py")], env=env, stdout=open(WORK / "server.log", "ab"), stderr=subprocess.STDOUT, cwd=str(ROOT / "qalam"))
    log(f"qalam server started on {PORT}")
    return p


def qalam_status() -> dict:
    """Qalam answers /health without a key. idle (not loaded yet), loading, ready and busy all mean the server is up: it loads the model on the first message."""
    try:
        d = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=10).read())
        ph = str(d.get("phase", "?"))
        return {"phase": "ready" if ph in ("idle", "loading", "ready", "busy") else ph, "model": "qalam", "step": d.get("step"), "detail": ph}
    except Exception as e:  # noqa: BLE001
        return {"phase": f"unreachable:{type(e).__name__}"}


def _cloudflared() -> tuple[subprocess.Popen, str] | None:
    binp = WORK / "cloudflared"
    arch = "arm64" if platform.machine() in ("aarch64", "arm64") else "amd64"
    if not binp.exists():
        sh(f"curl -fsSL -o {binp} https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-{arch} && chmod +x {binp}")
    logf = WORK / "tunnel.log"
    stop_stray_tunnels()
    # its own session: a restart of the host (self-update kills the host's process group) no longer takes the tunnel down, and the next host adopts it
    p = subprocess.Popen([str(binp), "tunnel", "--no-autoupdate", "--protocol", "http2", "--url", f"http://127.0.0.1:{PORT}"],
                         stdout=open(logf, "wb"), stderr=subprocess.STDOUT, start_new_session=KEEP_TUNNEL)
    for _ in range(25):
        time.sleep(2)
        m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", logf.read_text(errors="ignore"))
        if m:
            remember_tunnel(p.pid, m.group(0))
            return p, m.group(0)
        if p.poll() is not None:
            break
    p.terminate()
    return None


# Live 2026-12-27: Cloudflare refused NEW quick tunnels with 429 for over half an hour on the Lightning Studio. Every merge that touched the host restarted
# Sham Pro and Qalam (run.sh selfupdate kills the host's process group) and each restart asked for two new tunnels, while a working tunnel of an earlier
# host (pid alive for 3 hours) was left behind unused. On a box that stays up (HOST_ORACLE=1: Lightning, InstaBox) the tunnel now outlives the host and
# the next host adopts it: a new quick tunnel is asked for only when the old one is gone or stopped answering.
KEEP_TUNNEL = ORACLE and not SPACE_MODE


def _tunnel_file() -> Path:
    return WORK / "tunnel.json"


def _pid_cmd(pid: int) -> str:
    try:
        return Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "ignore")
    except OSError:
        return ""


def _our_tunnel_cmd(cmd: str) -> bool:
    return str(WORK / "cloudflared") in cmd and f"127.0.0.1:{PORT}" in cmd and " tunnel " in f" {cmd} "


def remember_tunnel(pid: int, url: str) -> None:
    if not KEEP_TUNNEL:
        return
    try:
        _tunnel_file().write_text(json.dumps({"pid": pid, "url": url, "port": PORT, "t": int(time.time())}))
    except OSError:
        pass


def forget_tunnel() -> None:
    _tunnel_file().unlink(missing_ok=True)


class _KeptTunnel:
    """A quick tunnel started by an earlier host of this model on this box, still running."""
    def __init__(self, pid: int):
        self.pid = pid
    def poll(self):
        return None if _our_tunnel_cmd(_pid_cmd(self.pid)) else 0
    def terminate(self):
        try:
            os.kill(self.pid, signal.SIGTERM)
        except OSError:
            pass


def adopt_tunnel() -> tuple[object, str] | None:
    """The earlier host's tunnel, when its process is still ours and alive. Whether it still reaches the app is checked by the main loop (3 dead checks: a new tunnel)."""
    if not KEEP_TUNNEL:
        return None
    try:
        d = json.loads(_tunnel_file().read_text())
        pid, url = int(d["pid"]), str(d["url"])
    except Exception:  # noqa: BLE001
        return None
    if int(d.get("port", 0)) != PORT or not url.startswith("https://") or not _our_tunnel_cmd(_pid_cmd(pid)):
        forget_tunnel()
        return None
    return _KeptTunnel(pid), url


def stop_stray_tunnels(keep: int = 0) -> int:
    """Quick tunnels of this model left behind by earlier hosts (none is adopted any more): stop them before asking for a new one."""
    n = 0
    for d in Path("/proc").iterdir():
        if not d.name.isdigit() or int(d.name) in (keep, os.getpid()):
            continue
        if _our_tunnel_cmd(_pid_cmd(int(d.name))):
            try:
                os.kill(int(d.name), signal.SIGTERM); n += 1
            except OSError:
                pass
    if n:
        log(f"stopped {n} quick tunnel(s) left by an earlier host")
    return n


def _localhost_run() -> tuple[subprocess.Popen, str] | None:
    logf = WORK / "tunnel2.log"
    p = subprocess.Popen(["ssh", "-o", "StrictHostKeyChecking=no", "-o", "ServerAliveInterval=30", "-o", "ExitOnForwardFailure=yes",
                          "-R", f"80:127.0.0.1:{PORT}", "nokey@localhost.run"], stdout=open(logf, "wb"), stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    for _ in range(25):
        time.sleep(2)
        m = re.search(r"https://[a-z0-9]+\.lhr\.life", logf.read_text(errors="ignore"))
        if m:
            return p, m.group(0)
        if p.poll() is not None:
            break
    p.terminate()
    return None


class _NoTunnel:
    """Stands in for the tunnel process when the model is reached at the machine's own public address."""
    def poll(self):
        return None
    def terminate(self):
        return None


def oracle_public_url() -> str:
    """Sham Pro on the Oracle box is served at <the box's public name>/sham-pro by the box's own reverse proxy (deploy/oracle/Caddyfile): a stable address, no Cloudflare quick tunnel
    (those answered 429 and the model had no address at all). HOST_TUNNEL=1 brings the old tunnel back."""
    # a box whose provider publishes ports at a fixed https address (InstaBox: 3000-<id>.instabox.tech) needs no quick tunnel at all: set HOST_PUBLIC_URL_<MODEL>=https://... for that model
    # (live 2026-12-19/20: its quick tunnels were refused with 429 for hours, so Sham 1 and the computer were down)
    fixed = os.environ.get(f"HOST_PUBLIC_URL_{MODEL.upper()}", "").strip().rstrip("/")
    if fixed.startswith("https://"):
        return fixed
    if not ORACLE or MODEL != "shampro" or os.environ.get("HOST_TUNNEL") == "1":
        return ""
    try:
        base = str(json.loads((ROOT / "deploy/hosting/site.json").read_text(encoding="utf-8")).get("oracleUrl") or "").rstrip("/")
    except Exception:  # noqa: BLE001
        return ""
    return base + "/sham-pro" if base.startswith("https://") else ""


TUNNEL_DEAD_CODES = {502, 503, 504, 520, 521, 522, 523, 524, 525, 526, 527, 530}   # Cloudflare's own answers when nothing is behind the tunnel


REACH_EVERY, REACH_FIRST = 300, 120      # seconds between «does the published address still answer» checks, and before the first one


def public_reachable(url: str, opener=urllib.request.urlopen) -> bool:
    """True when the published address reaches this host's app. Any answer from the app counts, a 401 or 404 included; only a Cloudflare
    tunnel error or no answer at all means the address is dead. Live 2026-12-19: the Studio's Qalam kept a READY record for hours on a quick
    tunnel that no longer answered, so the standby runner never took over and Qalam was down in the bot."""
    if not url.startswith("http"):
        return True
    try:
        opener(urllib.request.Request(url.rstrip("/") + "/health", headers={"User-Agent": "sham-ai-host"}), timeout=20).read(64)
        return True
    except urllib.error.HTTPError as e:
        return e.code not in TUNNEL_DEAD_CODES
    except Exception:  # noqa: BLE001
        return False


def prewarm_browser(env: dict) -> None:
    """The model's embedded browser downloads Chromium at its first use and answers «the browser is installing» meanwhile (live 2026-12-27 on the Lightning host): install it
    before the app starts and hand the same copy to the browser's store. A failure changes nothing: the browser then installs itself as before."""
    store = Path(env.get("BROWSER_STORE") or Path.home() / "models" / "browser")
    env["BROWSER_STORE"] = str(store)
    try:
        sh("python -m playwright install --with-deps chromium || python -m playwright install chromium || true", check=False)
        cache, pw = Path.home() / ".cache/ms-playwright", store / "pw"
        if cache.is_dir() and not pw.exists():
            store.mkdir(parents=True, exist_ok=True)
            pw.symlink_to(cache, target_is_directory=True)
        # the graphical desktop's packages too, in the background: its first use answered «installing» until the task's time was gone
        subprocess.Popen([sys.executable, "-c", "import sham_desktop as d; print(d.install_packages())"], cwd=str(ROOT / "ai-system/colab/sham_small"), env=env)
    except Exception as exc:  # noqa: BLE001 - a missing browser must never stop the model from serving
        log(f"browser prewarm failed: {type(exc).__name__}: {str(exc)[:120]}")


_NOTED: dict = {}


def studio_space_id() -> str:
    """The Studio's id: Lightning's own variable, else the file that the Lightning Studio tool (ports action) writes beside the models' work folders."""
    sid = os.environ.get("LIGHTNING_CLOUD_SPACE_ID", "").strip()
    if not sid:
        try:
            sid = (WORK.parent / "space_id").read_text().strip()
        except OSError:
            sid = ""
    return sid if re.fullmatch(r"[a-z0-9]{3,40}", sid) else ""


def lightning_public_url(token: str, opener=urllib.request.urlopen) -> str:
    """A Lightning Studio publishes a port at its own https address: no Cloudflare quick tunnel (and no 429) when that port is public. Used ONLY when the MODEL
    itself answers there (a private port answers with Lightning's sign-in page, which is not the model); else the tunnel, as before."""
    space = studio_space_id()
    if HOST_KIND == "lightning" and not space and not _NOTED.get("space"):
        _NOTED["space"] = True
        log("no Lightning Studio id (LIGHTNING_CLOUD_SPACE_ID or work/space_id): the Studio's own port cannot be tried, quick tunnel only")
    if HOST_KIND != "lightning" or not space or os.environ.get("HOST_TUNNEL") == "1":
        return ""
    url = f"https://{PORT}-{space}.cloudspaces.litng.ai"
    try:
        if MODEL == "qalam":
            req = urllib.request.Request(url + "/health", headers={"User-Agent": "sham-ai-host"})
            ok = json.loads(opener(req, timeout=20).read(4000)).get("model") == "qalam"
        else:
            req = urllib.request.Request(url + "/gradio_api/call/status", data=b'{"data": []}', method="POST",
                                         headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json", "User-Agent": "sham-ai-host"})
            ok = bool(json.loads(opener(req, timeout=20).read(4000)).get("event_id"))
    except Exception as exc:  # noqa: BLE001
        log(f"Lightning public port {PORT} not usable ({type(exc).__name__}): using a tunnel")
        return ""
    return url if ok else ""


def start_tunnel(app=None, token: str = "") -> tuple[subprocess.Popen, str]:
    """Cloudflare quick tunnels answer 429 when many runners ask at once: retry with backoff, then fall back to localhost.run."""
    # InstaBox 2026-12-19: three models on one box, each retrying 8 times then restarting at once, kept Cloudflare answering 429 for Sham 1 for over an hour. After a failed round
    # every model of the box waits out a shared cool-down (10 minutes) before it asks again.
    cool = WORK.parent / "tunnel.cooldown"
    try:
        wait = 600 - (time.time() - cool.stat().st_mtime)
        if 0 < wait <= 600:
            log(f"tunnel cool-down: waiting {int(wait)} s after the last failed round")
            time.sleep(wait)
    except OSError:
        pass
    attempt = 0
    while True:
        got = _cloudflared() if attempt % 3 != 2 else _localhost_run()
        if got:
            cool.unlink(missing_ok=True)
            return got
        if app is not None and app.poll() is not None:
            raise SystemExit("app exited while waiting for a tunnel")
        own = lightning_public_url(token) if token else ""      # the model may have finished loading since: a public Studio port needs no tunnel
        if own:
            return _NoTunnel(), own
        publish("", "tunnel-retry", force=True, tail=f"tunnel attempt {attempt} failed; log: " + (WORK / 'tunnel.log').read_text(errors='ignore')[-300:] if (WORK / 'tunnel.log').exists() else "")
        if attempt == 7:
            try:
                cool.parent.mkdir(parents=True, exist_ok=True)
                cool.touch()                                    # the other models of this box wait too
            except OSError:
                pass
        # never give up while the model is loaded: restarting it (2026-12-27, a 429 lasting over 20 minutes) reloaded 12 GB every round and asked Cloudflare even more
        time.sleep(min(20 + attempt * 20, 600))
        attempt += 1


def publish(url: str, phase: str, force: bool = False, tail: str = "") -> None:
    """publish_record, never fatal: an error here ended the host at 16:17Z on 2026-12-27 and left its app holding the port."""
    try:
        publish_record(url, phase, force, tail)
    except Exception as e:  # noqa: BLE001
        log(f"publish failed ({type(e).__name__}: {str(e)[:160]})")


def publish_record(url: str, phase: str, force: bool = False, tail: str = "") -> None:   # force no longer overrides the two guards below only for ready records
    """Write <model>.json on the model-endpoints branch. A newer run's fresh record is never overwritten."""
    token = os.environ.get("GITHUB_TOKEN", "")
    if not token:
        log("no GITHUB_TOKEN: not publishing"); return
    d = Path(f"/tmp/endpoints-repo-{MODEL}")      # one per model: two hosts on one box removed each other's clone mid-write (live 2026-12-27)
    for attempt in range(6):
        shutil.rmtree(d, ignore_errors=True)
        sh(f"git clone -q --depth 1 --branch model-endpoints https://x-access-token:{token}@github.com/{REPO}.git {d} 2>/dev/null || "
           f"(git init -q {d} && git -C {d} checkout -q -b model-endpoints && git -C {d} remote add origin https://x-access-token:{token}@github.com/{REPO}.git)", check=False)
        f = d / f"{MODEL}.json"
        if STANDBY and f.exists():          # warm standby: a runner that serves (fresh, ready) keeps the record
            try:
                cur1 = json.loads(f.read_text())
                if str(cur1.get("run")) not in ("oracle", RUN_ID) and cur1.get("phase") == "ready" and time.time() - cur1.get("t", 0) < RUNNER_FRESH_S:
                    return
            except Exception:  # noqa: BLE001
                pass
        if RUNNER_STANDBY and f.exists():   # warm fallback: the serving Lightning Studio keeps the record; this runner takes it as soon as the Studio's record is stale or not ready
            try:
                if primary_holds(json.loads(f.read_text()), time.time()):
                    return
            except Exception:  # noqa: BLE001
                pass
        if f.exists() and not ORACLE and not RUNNER_STANDBY and MODEL not in RUNNER_FIRST:       # a serving Oracle host keeps the record: a GitHub host (its successors always start later) must never take it back
            try:
                cur0 = json.loads(f.read_text())
                if str(cur0.get("run")) == "oracle" and cur0.get("phase") == "ready" and time.time() - cur0.get("t", 0) < 600:
                    return
            except Exception:  # noqa: BLE001
                pass
        if ORACLE and phase == "ready":     # the always-on Oracle host wins the record as soon as it serves
            pass
        elif f.exists() and (not force or phase != "ready"):
            try:
                cur = json.loads(f.read_text())
                other_fresh = str(cur.get("run")) != RUN_ID and time.time() - cur.get("t", 0) < 600
                if newer_host_owns(cur, time.time(), RUN_ID, START, RUNNER_STANDBY):
                    return  # a newer host owns the record (not a restarting primary, for the warm fallback)
                if other_fresh and cur.get("phase") == "ready" and phase != "ready":
                    return  # a booting successor never hides the serving host
            except Exception:  # noqa: BLE001
                pass
        f.write_text(json.dumps({"model": MODEL, "url": url, "t": int(time.time()), "started": int(START), "run": RUN_ID, "host": HOST_KIND, "phase": phase, "tail": tail}))
        r = sh(f"git -C {d} -c user.name=model-host -c user.email=host@users.noreply.github.com add {MODEL}.json && "      # ONLY this model's record: `add -A` staged deletions of lightning-site.json and studio.json from a clone that lacked them (commits 12-22 18:30..12-23 09:42)
               f"git -C {d} -c user.name=model-host -c user.email=host@users.noreply.github.com diff --cached --quiet && exit 0; "
               f"git -C {d} -c user.name=model-host -c user.email=host@users.noreply.github.com commit -q -m 'endpoint {MODEL} {phase}' && "
               f"git -C {d} push -q origin model-endpoints 2>/dev/null", check=False)
        if r.returncode == 0:
            return
        time.sleep(3 + attempt * 2)


def pro_space_alive() -> bool:
    """One real status call to Sham Pro's Space with its derived token."""
    try:
        url = "https://novasy-nova-video-space.hf.space"
        auth = "Bearer " + derived_token("shampro")
        ev = json.loads(urllib.request.urlopen(urllib.request.Request(url + "/gradio_api/call/status", data=b'{"data": []}', headers={"Authorization": auth, "Content-Type": "application/json"}, method="POST"), timeout=25).read())["event_id"]
        out = urllib.request.urlopen(urllib.request.Request(url + "/gradio_api/call/status/" + ev, headers={"Authorization": auth}), timeout=40).read().decode("utf-8", "replace")
        return "ready" in out
    except Exception:  # noqa: BLE001
        return False


def oracle_serves() -> bool:
    """True when the public registry holds a fresh READY record of this model published by the Oracle host (run == "oracle")."""
    try:
        raw = urllib.request.urlopen(f"https://raw.githubusercontent.com/{REPO}/model-endpoints/{MODEL}.json?ts={int(time.time())}", timeout=15).read()
        cur = json.loads(raw)
        return str(cur.get("run")) == "oracle" and cur.get("phase") == "ready" and time.time() - cur.get("t", 0) < 600
    except Exception:  # noqa: BLE001
        return False


def wake_restarter(api=urllib.request.urlopen) -> str:
    """Owner's own site (InstaBox / Lightning, no gh CLI): wake sham-restarter.yml, which keeps the Kaggle notebooks (Sham 1's training) cycling and starts lightning-keeper.yml.
    Owner 2026-12-25: the 15-minute wake used to come only from the Sham 1 runner; with GitHub hosting off nothing woke it (last bot tick 05:32 UTC). A workflow_dispatch needs
    actions:write; the box's token may hold only contents:write, which is enough for a repository_dispatch (sham-restarter.yml listens for `sham-tick`). Returns what worked."""
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not token:
        return "no GITHUB_TOKEN"
    hdr = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "Content-Type": "application/json", "User-Agent": "sham-ai-host"}
    tries = ((f"https://api.github.com/repos/{REPO}/actions/workflows/sham-restarter.yml/dispatches", {"ref": "claude/free-services-marketplace-h6rwk2"}, "workflow_dispatch"),
             (f"https://api.github.com/repos/{REPO}/dispatches", {"event_type": "sham-tick"}, "repository_dispatch"))
    last = ""
    for url, body, name in tries:
        try:
            api(urllib.request.Request(url, data=json.dumps(body).encode(), headers=hdr, method="POST"), timeout=20).read()
            return name
        except urllib.error.HTTPError as e:
            last = f"{name} HTTP {e.code}"
        except Exception as e:  # noqa: BLE001
            last = f"{name} {type(e).__name__}"
    return f"failed ({last})"


def dispatch_successor() -> None:
    global SUCCESSOR_SENT
    if ORACLE:
        return          # the Oracle host never ends by itself; its cron brings it back after a restart
    if SUCCESSOR_SENT:
        return
    SUCCESSOR_SENT = True
    try:
        sh(f"gh workflow run host-model.yml -R {REPO} -f model={MODEL}", check=False)
        log("successor dispatched")
    except Exception as e:  # noqa: BLE001
        log(f"successor dispatch failed: {e}")


# ---------------------------------------------------------------- main
def main() -> int:
    if MODEL not in ("sham1", "shampro", "computer", "qalam"):
        raise SystemExit("usage: host.py sham1|shampro|computer|qalam")
    WORK.mkdir(parents=True, exist_ok=True)
    if not ORACLE and not SPACE_MODE and not RUNNER_STANDBY and MODEL not in RUNNER_FIRST and oracle_serves():
        log("the Oracle host serves this model: nothing to do here"); return 0
    if SPACE_MODE:
        subprocess.Popen([sys.executable, str(ROOT / "hosting/hf-space/mux.py")], stdout=open(WORK / "mux.log", "ab"), stderr=subprocess.STDOUT)
    token = derived_token(MODEL)
    if not ORACLE:
        print(f"::add-mask::{token}")      # GitHub log masking only: on the Oracle host this line would print the token into the Run-command output
    log("preparing and launching")
    if not SPACE_MODE:
        publish("", "booting", force=True, tail="starting")
    try:
        if MODEL == "qalam":
            app = launch_qalam(token)
        elif MODEL == "computer":      # the hub has no auth of its own: the guard proxy owns the public port and checks the derived bearer
            free_computer_orphans()
            launch_computer("7880")
            app = subprocess.Popen([sys.executable, str(ROOT / "hosting/hf-space/mux.py")], env={**os.environ, "MUX_DEFAULT_PORT": "7880", "MUX_GUARD_DEFAULT_TOKEN": token}, stdout=open(WORK / "mux.log", "ab"), stderr=subprocess.STDOUT)
        else:
            app = launch_sham(MODEL, token)
    except BaseException as e:  # noqa: BLE001
        publish("", "launch-failed", force=True, tail=f"{type(e).__name__}: {str(e)[-1500:]}")
        raise
    if SPACE_MODE:
        log("space mode: serving on the Space's own port; the keeper workflow publishes the heartbeat")
        while True:
            time.sleep(60)
            if isinstance(app, subprocess.Popen) and app.poll() is not None:
                raise SystemExit("app exited")
    own = oracle_public_url() or lightning_public_url(token)
    kept = None if own else adopt_tunnel()
    if kept:
        tunnel, url = kept
        log(f"kept the earlier host's tunnel {url}")
    else:
        tunnel, url = (_NoTunnel(), own) if own else start_tunnel(app if isinstance(app, subprocess.Popen) else None, token)
    log(f"{'public address' if own else 'tunnel'} {url}")
    _NOTED["address"] = ("Studio's own port" if own else "kept tunnel" if kept else "new tunnel") + f"; studio id {'present' if studio_space_id() else 'missing'}"
    last_direct = time.time()
    drop_tunnel = not KEEP_TUNNEL
    ready_since = None
    successor = False
    published = False
    last_beat = 0.0
    last_wake = ""
    # The first reach check comes two minutes AFTER the address was made, never at once: Qalam is «ready» immediately, and asking for a brand-new quick-tunnel name
    # before it exists leaves a cached «no such name» on the box, so all three checks failed and the host restarted with another new name, every ~12 minutes
    # (live 2026-12-29, after the 21:00 Studio restart: tunnel-lost 21:14, 21:24, 21:37, 21:48).
    last_reach = time.time() - REACH_EVERY + REACH_FIRST
    reach_fails = 0
    last_line = time.time()
    while time.time() - START < LIFETIME:
        st = qalam_status() if MODEL == "qalam" else local_status(token)
        phase = str(st.get("phase", "?"))
        if MODEL == "computer" and st and phase == "?":
            phase = "ready"        # the hub reports its own status shape, no phase field
        if phase == "ready":
            ready_since = ready_since or time.time()
            shown = {k: st.get(k) for k in ("model", "identity_lora", "tldm", "identity_mode", "motion_rows", "revision", "step", "fast_decode", "fast_decode_tuning", "prefill", "int8_body", "video", "tldm_mesh", "exam")}
            if MODEL == "sham1":       # which published step of the line this host serves (2026-12-28: it could not be told from outside)
                try:
                    shown["line_step"] = int((WORK / "assets" / "LINE_STEP").read_text().strip())
                except (OSError, ValueError):
                    shown["line_step"] = None
                shown["line_note"] = LINE_NOTE["text"]
            publish(url, "ready", force=not published, tail=json.dumps({"status": shown, "log": hub_browser_log() if MODEL == "computer" else _log_hits()}, ensure_ascii=False))
            published = True
        else:
            log(f"phase={phase} {str(st.get('detail',''))[:80]}")
            try:
                lf = WORK.parent / "computer.log" if MODEL == "computer" else WORK / "server.log"
                tl = "\n".join(lf.read_text(errors="ignore").splitlines()[-25:])[-2500:]
            except Exception:  # noqa: BLE001
                tl = ""
            publish(url, phase, force=not published, tail=tl)
            if phase == "error":
                log("app error: " + str(st.get("error"))[:300]); break
        if tunnel.poll() is not None:
            log("tunnel died"); break
        if phase == "ready" and time.time() - last_reach > REACH_EVERY:        # every 5 minutes: does the published address still reach the app?
            last_reach = time.time()
            reach_fails = 0 if public_reachable(url) else reach_fails + 1
            if reach_fails >= 3:
                log("the published address stopped answering 3 checks in a row: restarting with a new tunnel")
                publish(url, "tunnel-lost", force=True, tail="the published address stopped answering")
                drop_tunnel = True
                forget_tunnel()
                break
        if HOST_KIND == "lightning" and not isinstance(tunnel, _NoTunnel) and phase == "ready" and time.time() - last_direct > 600:
            last_direct = time.time()           # the owner may make the Studio's port public at any time: move to it without a restart
            direct = lightning_public_url(token)
            if direct:
                log(f"the Studio's own address answers: {direct}; the quick tunnel is stopped")
                tunnel.terminate()
                forget_tunnel()
                tunnel, url = _NoTunnel(), direct
                _NOTED["address"] = "Studio's own port (moved from a tunnel)"
                publish(url, "ready", force=True, tail="moved to the Studio's own public port")
        if isinstance(app, subprocess.Popen) and app.poll() is not None:
            # WHY it died, where it can be read (a negative code is a signal: -9 = killed for memory, -11 = segmentation fault)
            why = f"app exited with code {app.poll()}"
            log(why)
            try:
                died = (WORK / "server.log").read_text(errors="ignore").splitlines()[-25:]
            except OSError:
                died = []
            publish(url, "app-exited", force=True, tail="\n".join([why] + died)[-2500:])
            time.sleep(90)          # long enough to be read in the record's history before the successor writes over it
            break
        if MODEL == "sham1" and phase == "ready" and time.time() - last_line > 3600:      # hourly: has the line published a newer step?
            last_line = time.time()
            assets = WORK / "assets"
            new_step = sham1_line_step({**os.environ, "KAGGLE_USERNAME": "jonsnowjonsnow"})
            if sham1_line_is_newer(assets, new_step):
                log(f"the Sham 1 line published step {new_step}: restarting to serve it")
                break
        if not successor and not SUCCESSOR_SENT and time.time() - START > SUCCESSOR_AT:
            dispatch_successor(); successor = True
        if MODEL == "sham1" and not ORACLE and time.time() - last_beat > 900:       # GitHub's own cron is unreliable (hours between runs): this host is always up, so it wakes the schedule-driven jobs
            last_beat = time.time()
            sh(f"gh workflow run sham-restarter.yml -R {REPO}", check=False)
            log("woke sham-restarter")
        elif ORACLE and MODEL in ("sham1", "shampro") and os.environ.get("HOST_WAKE_RESTARTER", "1") != "0" and time.time() - last_beat > 900:
            # the owner's own sites wake it too (InstaBox serves Sham 1, Lightning Sham Pro): either box keeps the tick alive while the other sleeps; the restarter skips a tick
            # that comes less than 8 minutes after the last one, so two boxes cost one short job per 15 minutes
            last_beat = time.time()
            how = wake_restarter()
            if how != last_wake:
                log(f"woke sham-restarter: {how}")
            last_wake = how
        time.sleep(60)
    log("lifetime over; stopping")
    if not successor and not SUCCESSOR_SENT:
        dispatch_successor()
    if drop_tunnel or tunnel.poll() is not None:
        tunnel.terminate()
        forget_tunnel()
    if isinstance(app, subprocess.Popen) and app.poll() is None:
        app.terminate()
        try:
            app.wait(timeout=10)
        except subprocess.TimeoutExpired:
            app.kill()
    return 0


if __name__ == "__main__":
    sys.exit(main())
