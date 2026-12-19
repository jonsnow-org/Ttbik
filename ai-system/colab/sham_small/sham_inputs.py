"""
Sham — resume inputs without any manual "Add Input" setup on Kaggle.

Why (owner report, 2026-09-24): every track lost progress for the same
reason — the notebook's attached Input was missing, stale (Track A read
the old dataset while publishing to "-v2"), or gone after re-importing
the notebook from GitHub. Each track already publishes its own dataset
at the end of a run, so the fix is to make each run fetch that dataset
itself, via the Kaggle API, whenever it isn't attached:

    fetch_dataset("sham-cpu-track-checkpoint-v2")

  * attached under /kaggle/input  -> used as-is (no download);
  * otherwise                     -> latest version downloaded into
    FETCH_ROOT (outside /kaggle/working, so it never inflates the
    session's own Output);
  * doesn't exist yet (true first run) or no credentials -> None.

Everything that searched only /kaggle/input (tokenizer_select,
sham_data_sources.Ledger, data_acquisition.text_stream_position, the
notebooks' own resume cells) now searches input_roots(), i.e. both.

resume_text_lineage() picks the text checkpoint to continue from — the
highest step in the track's own dataset, else (one-time fork) the
highest step among the given fork datasets — always together with the
tokenizer saved in the SAME dataset, never an unrelated one found
elsewhere (a mismatched tokenizer silently corrupts every weight).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import zipfile
from pathlib import Path
from ms_hub import apply_ms_hub_endpoint, ms_hub_endpoint

KAGGLE_INPUT = Path("/kaggle/input")
FETCH_ROOT = Path(os.environ.get("SHAM_FETCH_ROOT") or "/tmp/sham_inputs")      # a ModelScope trainer Studio points this at its persistent disk (the root file system counts as memory there)

# Earlier names of the same datasets (renames), treated as the notebook's own lineage.
OLD_NAMES = {
    "sham-checkpoint": ("nova-small-checkpoint",),
    "sham-cpu-track-checkpoint-v2": ("sham-cpu-track-checkpoint",),
    "sham-research-track-checkpoint-v2": ("sham-research-track-checkpoint",),
}

_TEXT_CKPT = re.compile(r"^(?:step_(\d+)|final)\.pt$")


def input_roots() -> list[Path]:
    return [p for p in (KAGGLE_INPUT, FETCH_ROOT) if p.exists()]


def rglob_inputs(pattern: str) -> list[Path]:
    found: list[Path] = []
    for root in input_roots():
        found.extend(root.rglob(pattern))
    return found


def _attached_dir(name: str) -> Path | None:
    if not KAGGLE_INPUT.exists():
        return None
    # /kaggle/input/<name> (classic mount) or nested owner/type folders.
    for pattern in (name, f"*/{name}", f"*/*/{name}", f"*/*/*/{name}"):
        for p in KAGGLE_INPUT.glob(pattern):
            if p.is_dir():
                return p
    return None


def _ensure_credentials() -> str | None:
    if os.environ.get("KAGGLE_USERNAME") and (os.environ.get("KAGGLE_KEY") or os.environ.get("KAGGLE_API_TOKEN")):
        return os.environ["KAGGLE_USERNAME"]   # GitHub Actions: the repository's KAGGLE_API_TOKEN + the account name
    try:
        from kaggle_secrets import UserSecretsClient

        secrets = UserSecretsClient()
        os.environ["KAGGLE_USERNAME"] = secrets.get_secret("KAGGLE_USERNAME")
        os.environ["KAGGLE_KEY"] = secrets.get_secret("KAGGLE_KEY")
        return os.environ["KAGGLE_USERNAME"]
    except Exception as exc:
        # SHAM_SECRETS_FALLBACK (2026-10-15): API-pushed runs get HTTP 400 from Kaggle Secrets;
        # read the private sham-runtime-creds dataset's kaggle.json instead.
        import glob as _glob
        import json as _json
        for _p in sorted(_glob.glob("/kaggle/input/**/kaggle.json", recursive=True)):
            try:
                _d = _json.loads(Path(_p).read_text())
            except Exception:
                continue
            if _d.get("username") and _d.get("key"):
                os.environ["KAGGLE_USERNAME"] = _d["username"]
                os.environ["KAGGLE_KEY"] = _d["key"]
                if str(_d["key"]).startswith("KGAT_"):
                    os.environ["KAGGLE_API_TOKEN"] = _d["key"]
                print("  ✓ بيانات دخول Kaggle من مجموعة البيانات الخاصة sham-runtime-creds")
                return os.environ["KAGGLE_USERNAME"]
        print(f"  ⚠ لا توجد بيانات دخول Kaggle (KAGGLE_USERNAME/KAGGLE_KEY): {exc}")
        return None


def _unzip_nested(root: Path) -> None:
    # "-r zip" uploads subfolders (checkpoints/) as archives; a mounted Input
    # shows them extracted, a CLI download may not — make both look the same.
    for _ in range(3):
        archives = list(root.rglob("*.zip"))
        if not archives:
            return
        for z in archives:
            target = z.parent / z.stem
            try:
                with zipfile.ZipFile(z) as zf:
                    zf.extractall(target)
            except zipfile.BadZipFile:      # a download cut by SHAM_KAGGLE_TIMEOUT leaves a partial archive: drop it (the caller's fallback / next candidate takes over), never crash the trainer
                print(f"  ⚠ أرشيف ناقص أو تالف تُرك: {z.name}")
            z.unlink()


# Each stage's own checkpoint file. If the LATEST version of that dataset does not
# contain it, another notebook published over the dataset (a real incident: a
# separate crawl notebook versioned sham-multimodal-checkpoint with its own
# final.pt, dropping final_multimodal.pt and the ledgers) — fetch_dataset then
# walks back to the newest version that still has it, instead of silently
# restarting the stage from an earlier lineage.
REQUIRED_FILE = {
    "sham-multimodal-checkpoint": "final_multimodal.pt",
    "sham-chat-checkpoint": "final_chat.pt",
}
WALK_BACK_VERSIONS = 15
# Where a foreign publication found on top of one of our datasets is moved to
# when the dataset is repaired (see _repair). sham-crawl-legacy holds what the
# engineer's first crawl notebook published there — its own name, so the live
# trainer (sham-crawl-checkpoint) never overwrites it; the chat stage merges it
# through the repair stage and the guard like every sham-crawl-* dataset.
FOREIGN_HOME = {
    "sham-multimodal-checkpoint": "sham-crawl-legacy",
    "sham-chat-checkpoint": "sham-chat-checkpoint-incoming",
}


def _split_name(name: str) -> tuple[str, str | None]:
    """"dataset#file" -> ("dataset", "file"): fetch the newest version of
    `dataset` that contains `file` (used to read a foreign checkpoint that was
    published into one of our datasets). Plain names use REQUIRED_FILE."""
    if "#" in name:
        base, need = name.split("#", 1)
        return base, need
    return name, REQUIRED_FILE.get(name)


def _has(root: Path, pattern: str | None) -> bool:
    return pattern is None or any(root.rglob(pattern))


# What a CACHED copy of a checkpoint dataset must hold to be reused (only for the cache check: REQUIRED_FILE also drives the walk-back / repair of foreign
# publications, which these datasets must not get). Found 2026-11-18 on the ai Studio sham-trainer-tools: a copy left half-written on the Studio's persistent
# disk (a cycle killed mid-download, or a failed ModelScope pull) was returned as-is by every later cycle -- no final_*.pt in it, nothing re-downloaded -- so
# resolve_start found no start point at all and the trainer failed 8 cycles in a row ("لا توجد نقطة حفظ...").
CACHE_EXPECT = {
    "sham-merged-checkpoint": "final_merged.pt",
    "sham-grown-checkpoint": "final_grown.pt",
    "sham-chat-checkpoint": "final_chat.pt",
    "sham-multimodal-checkpoint": "final_multimodal.pt",
}


def _cache_ok(root: Path, need: str | None, base: str) -> bool:
    """A cached copy is reused only when it holds the file this dataset is fetched for, and that file is not empty (a truncated copy)."""
    want = need or CACHE_EXPECT.get(base)
    if want is None:
        return True
    return any(p.is_file() and p.stat().st_size > 0 for p in root.rglob(want))


def _rest_auth() -> dict:
    """requests kwargs authenticating to Kaggle's REST API: the classic username+key, or the new-style API token."""
    tok = os.environ.get("KAGGLE_API_TOKEN")
    if tok and not os.environ.get("KAGGLE_KEY"):
        return {"headers": {"Authorization": f"Bearer {tok}"}}
    return {"auth": (os.environ.get("KAGGLE_USERNAME"), os.environ.get("KAGGLE_KEY"))}


def _download_version(ref: str, version: int, dest: Path) -> bool:
    """One specific dataset version through Kaggle's public REST API."""
    import requests

    url = f"https://www.kaggle.com/api/v1/datasets/download/{ref}?datasetVersionNumber={version}"
    try:
        with requests.get(url, stream=True, timeout=600, **_rest_auth()) as r:
            if r.status_code != 200:
                return False
            dest.mkdir(parents=True, exist_ok=True)
            archive = dest / "_v.zip"
            with open(archive, "wb") as fh:
                for chunk in r.iter_content(1 << 20):
                    fh.write(chunk)
        with zipfile.ZipFile(archive) as zf:
            zf.extractall(dest)
        archive.unlink()
        _unzip_nested(dest)
        return True
    except Exception as exc:
        print(f"  ⚠ تعذّر تنزيل النسخة {version} من {ref}: {exc}")
        return False


def _current_version(ref: str) -> int | None:
    import requests

    try:
        r = requests.get(f"https://www.kaggle.com/api/v1/datasets/view/{ref}", timeout=60, **_rest_auth())
        data = r.json() if r.status_code == 200 else {}
        v = data.get("currentVersionNumber") or max((x.get("versionNumber", 0) for x in data.get("versions") or []), default=0)
        return int(v) or None
    except Exception:
        return None


def _walk_back(ref: str, need: str, dest_root: Path) -> Path | None:
    latest = _current_version(ref)
    if not latest:
        print(f"  ⚠ تعذّر معرفة رقم آخر نسخة من {ref} — لا يمكن البحث في النسخ السابقة.")
        return None
    for v in range(latest - 1, max(latest - 1 - WALK_BACK_VERSIONS, 0), -1):
        d = dest_root.with_name(f"{dest_root.name}__v{v}")
        if not (d.exists() and _has(d, need)):
            shutil.rmtree(d, ignore_errors=True)
            if not _download_version(ref, v, d):
                continue
        if _has(d, need):
            print(f"  ↩ {ref}: آخر نسخة فيها {need} هي النسخة {v} (من {latest}) — استُخدمت هي.")
            return d
    print(f"  ⚠ {ref}: لا توجد نسخة فيها {need} ضمن آخر {WALK_BACK_VERSIONS} نسخة.")
    return None


def _repair(base: str, foreign: Path, good: Path) -> bool:
    """The damaged latest version is repaired, not skipped: its files (a
    complete, self-consistent set from another notebook) are published to
    their own dataset FOREIGN_HOME[base], and only once that succeeded a new
    version of `base` is published that restores this stage's files from
    `good`. Both results stay on Kaggle, each in its own place; if either
    publish fails nothing is changed and the next run tries again."""
    home = FOREIGN_HOME.get(base, f"{base}-incoming")
    stage = FETCH_ROOT / f"_repair_{base}"
    shutil.rmtree(stage, ignore_errors=True)
    shutil.copytree(foreign, stage / "foreign")
    shutil.copytree(good, stage / "restored")
    print(f"  🔧 إصلاح {base}: نقل ما نشره الدفتر الآخر إلى {home}، ثم إعادة ملفات هذه المرحلة كآخر نسخة.")
    ok = bool(publish_dataset(stage / "foreign", home, f"moved here from {base} (published there by another notebook)"))
    if ok:
        ok = bool(publish_dataset(stage / "restored", base, f"repair: restored this stage's files; the other notebook's files moved to {home}"))
    print(f"  {'✅ تم الإصلاح' if ok else '⚠ لم يكتمل الإصلاح — لم يتغير شيء، ويُعاد المحاولة في التشغيل القادم'}: {base}")
    shutil.rmtree(stage, ignore_errors=True)
    return ok


def _kaggle(cmd: list, tries: int = 6):
    """subprocess.run for a kaggle command that waits and retries while Kaggle answers 429 / 5xx: a throttled answer used to be read as «this
    dataset does not exist» (2026-10-13: a trainer started from a 9.4-loss checkpoint, the merged head and the grown line looked missing)."""
    import time as _time
    r = None
    for attempt in range(tries):
        try:
            # a download that never ends froze a cn trainer for 35 minutes without a line (2026-11-13): give each Kaggle command a limit (SHAM_KAGGLE_TIMEOUT, 1800 s)
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=float(os.environ.get("SHAM_KAGGLE_TIMEOUT") or 1800))
        except subprocess.TimeoutExpired:
            print(f"  ⏱ Kaggle لم يُنهِ الأمر في المهلة: {' '.join(str(c) for c in cmd[:5])}")
            return subprocess.CompletedProcess(cmd, 124, "", "timed out (SHAM_KAGGLE_TIMEOUT)")
        out = (r.stderr or "") + (r.stdout or "")
        if r.returncode == 0 or not any(t in out for t in ("429", "Too Many Requests", "502", "503", "504", "timed out", "Connection")):
            return r
        wait = 15 * (attempt + 1)
        print(f"  ⏳ Kaggle يتمهّل ({out.strip().splitlines()[-1][:80] if out.strip() else '?'}) — انتظار {wait} ث ثم إعادة {attempt + 2}/{tries}")
        _time.sleep(wait)
    return r


def _head_from_modelscope(dest: Path) -> bool:
    """The published head also lives in a ModelScope model repo (sham-modelscope.yml copies it there). The cn trainer Studio reaches ModelScope at home speed while Kaggle
    downloads of its 850 MB took more than 30 minutes (2026-11-13: the trainer never started). Returns True when dest now holds final_merged.pt + its tokenizers."""
    repo = os.environ.get("SHAM_MS_HEAD_REPO") or "novaai2026/sham-merged"
    try:
        from modelscope import snapshot_download
        tok = os.environ.get("MODELSCOPE_TOKEN") or os.environ.get("MODELSCOPE_API_TOKEN") or ""
        if tok:
            try:
                _ms_api()
            except Exception:       # the cached login / public access may still work
                pass
        cache = dest.parent / "ms_cache"
        src = Path(snapshot_download(repo, cache_dir=str(cache)))
        got = 0
        dest.mkdir(parents=True, exist_ok=True)
        # the weights go in LAST and through a temporary name: a copy cut half-way (a killed cycle) never leaves a final_merged.pt that looks complete
        for f in sorted(src.iterdir(), key=lambda f: f.name == "final_merged.pt"):
            if f.is_file() and (f.name in ("final_merged.pt", "sham_small_tokenizer.json") or f.name.endswith("_tokenizer.pt")):
                part = dest / (f.name + ".part")
                shutil.copy2(f, part)
                os.replace(part, dest / f.name)
                got += 1
        shutil.rmtree(cache, ignore_errors=True)
        ok = (dest / "final_merged.pt").exists() and (dest / "sham_small_tokenizer.json").exists()
        print(f"  • sham-merged-checkpoint: من ModelScope ({repo}) — {got} ملفات" if ok else f"  ⚠ مستودع ModelScope {repo} ينقصه الرأس")
        return ok
    except Exception as exc:
        print(f"  ⚠ تعذّر جلب الرأس من ModelScope ({type(exc).__name__}: {str(exc)[:100]}) — يُجرَّب Kaggle")
        return False



def _on_modelscope() -> bool:
    if os.environ.get("SHAM_LIGHTNING_LOCAL_ONLY", "").strip() == "1":
        return False
    return (os.environ.get("SHAM_HEAD_SOURCE") or ("modelscope" if Path("/home/studio").exists() else "kaggle")).lower() == "modelscope"


def _ms_owner() -> str:
    return os.environ.get("SHAM_MS_OWNER") or os.environ.get("MS_OWNER") or "novaai2026"


def _ms_token() -> str:
    return os.environ.get("MODELSCOPE_TOKEN") or os.environ.get("MODELSCOPE_API_TOKEN") or ""


def _ms_hub_endpoint() -> str | None:
    """Back-compat wrapper: the implementation lives in ms_hub.py (shared with the Studio trainer / sham2_donor)."""
    return ms_hub_endpoint()


def _apply_ms_hub_endpoint() -> str | None:
    return apply_ms_hub_endpoint()


def _ms_api():
    from modelscope.hub.api import HubApi
    apply_ms_hub_endpoint()
    api = HubApi()
    tok = _ms_token()
    if tok:
        api.login(tok)
    return api


def ms_model_repos(prefix: str = "sham-crawl-") -> list[str]:
    """Names (without the owner) of the account's ModelScope MODEL repos that start with `prefix`. The cn trainer Studios publish here because Kaggle uploads from
    cn fail: the owner's inventory of 2026-11-14 found NO dataset `sham-crawl-ms1` although that trainer had finished a cycle 11% better than its start point.
    [] when there is no token or the hub does not answer."""
    if not _ms_token():
        return []
    try:
        api = _ms_api()
        names: list[str] = []
        page = 1
        while page <= 6:
            res = api.list_models(_ms_owner(), page_number=page, page_size=50, token=_ms_token())
            rows = (res.get("Models") if isinstance(res, dict) else None) or []
            if not rows:
                break
            for row in rows:
                n = str(row.get("Name") or row.get("name") or "")
                if n.startswith(prefix):
                    names.append(n)
            if len(rows) < 50:
                break
            page += 1
        return sorted(set(names))
    except Exception as exc:                                      # noqa: BLE001
        print(f"  ⚠ تعذّر سرد مستودعات ModelScope ({type(exc).__name__}: {str(exc)[:100]})")
        return []


def _ms_pull(repo: str, dest: Path) -> bool:
    """Copies every file of the ModelScope model repo `repo` (name without owner) into dest, in the layout the Kaggle dataset has (files at the root)."""
    try:
        from modelscope import snapshot_download
        _ms_api()
        cache = dest.parent / "ms_cache_src"
        src = Path(snapshot_download(f"{_ms_owner()}/{repo}", cache_dir=str(cache)))
        dest.mkdir(parents=True, exist_ok=True)
        got = 0
        for f in src.rglob("*"):
            if f.is_file() and f.name != "configuration.json" and ".git" not in f.parts:
                target = dest / f.relative_to(src)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, target)
                got += 1
        shutil.rmtree(cache, ignore_errors=True)
        print(f"  • {repo}: من ModelScope ({_ms_owner()}/{repo}) — {got} ملفات")
        return got > 0
    except Exception as exc:                                      # noqa: BLE001
        print(f"  ⚠ تعذّر جلب {repo} من ModelScope ({type(exc).__name__}: {str(exc)[:100]})")
        return False


# The hub's own numeric visibility (1 private, 5 public). MEASURED 2026-11-14: on the cn trainer Studio the SDK's `Visibility.PRIVATE` went into the create request as the
# STRING "private" (request body in the 400 message: "Visibility": "private") and every create was refused with 400; the project's older scripts pass the integer.
MS_PRIVATE = 1


def publish_modelscope(upload_dir: str | Path, name: str, message: str) -> str | None:
    """Create-or-update the PRIVATE ModelScope model repo `<owner>/<name>` from upload_dir (the same files publish_dataset sends to Kaggle). Returns
    "modelscope:<owner>/<name>" on success, None on failure (the files stay on the Studio's disk either way)."""
    if not _ms_token():
        return None
    try:
        import json
        import tempfile

        api = _ms_api()
        stage = Path(tempfile.mkdtemp(prefix="ms_push_"))
        try:
            for f in Path(upload_dir).iterdir():
                if f.is_file() and f.name != "dataset-metadata.json":
                    try:
                        os.link(f, stage / f.name)                    # no second copy of an 850 MB checkpoint
                    except OSError:
                        shutil.copy2(f, stage / f.name)
            (stage / "configuration.json").write_text(json.dumps({"framework": "pytorch", "task": "text-generation"}), encoding="utf-8")
            model_id = f"{_ms_owner()}/{name}"
            print(f"ModelScope publish host: {os.environ.get('MODELSCOPE_DOMAIN') or 'sdk-default (cn)'} -> {model_id}", flush=True)
            # 2026-11-14: from the cn trainer Studio the create call answered "400 Bad Request" (body cut off by the log). The variants below differ in what the hub validates when the repo
            # is CREATED (license spelling, display name): the scripts that create repos elsewhere in this project use "Apache License 2.0" + a short display name.
            errors: list[str] = []
            done = False
            for variant, (license_name, display) in enumerate((("apache-2.0", name), ("Apache License 2.0", "Sham"))):
                try:
                    if variant:
                        try:
                            api.create_model(model_id, visibility=MS_PRIVATE, license=license_name, chinese_name=display)
                        except Exception as exc2:                         # noqa: BLE001 - it may exist already; the push below decides
                            errors.append(f"create_model: {type(exc2).__name__}: {str(exc2)[:260]}")
                    api.push_model(model_id=model_id, model_dir=str(stage), visibility=MS_PRIVATE, license=license_name,
                                   chinese_name=display, commit_message=str(message)[:200])
                    done = True
                    break
                except Exception as exc:                                  # noqa: BLE001
                    errors.append(f"push_model[{license_name}]: {type(exc).__name__}: {str(exc)[:360]}")
            if not done:
                raise RuntimeError(" || ".join(errors))
        finally:
            shutil.rmtree(stage, ignore_errors=True)
        print(f"نُشرت نسخة إلى ModelScope: {model_id} — الدمج يلتقطها تلقائياً.")
        return f"modelscope:{model_id}"
    except Exception as exc:                                      # noqa: BLE001
        print(f"تنبيه: فشل النشر إلى ModelScope ({type(exc).__name__}: {str(exc)[:900]}) — الملفات آمنة على قرص الاستوديو.")
        return None


def fetch_dataset(name: str, owner: str | None = None, fresh: bool = False) -> Path | None:
    """Folder holding the latest version of the account's dataset `name`,
    or None when it doesn't exist yet / can't be reached.

    fresh=True ignores an attached Input and any earlier download and pulls
    the version that is latest RIGHT NOW -- used just before publishing, so
    a notebook merges what another notebook published meanwhile instead of
    overwriting it.

    If the stage's own checkpoint file (REQUIRED_FILE, or "dataset#file") is
    missing from the latest version, the newest version that has it is used."""
    base, need = _split_name(name)
    if not fresh:
        attached = _attached_dir(base)
        if attached and _has(attached, need):
            print(f"  • {base}: مرفقة كمُدخل ({attached})")
            return attached
    safe = name.replace("#", "__").replace("/", "_")
    dest = FETCH_ROOT / (f"{safe}__fresh" if fresh else safe)
    if fresh:
        shutil.rmtree(dest, ignore_errors=True)
    elif dest.exists() and any(dest.iterdir()):
        if _cache_ok(dest, need, base):
            return dest
        older = sorted((d for d in dest.parent.glob(f"{dest.name}__v*") if _cache_ok(d, need, base)),
                       key=lambda d: int(d.name.rsplit("__v", 1)[1]))
        if older:
            return older[-1]
        if need is not None or base in CACHE_EXPECT:
            # a stale / half-written copy: never hand it back again (it would fail every cycle); drop it and download afresh below
            print(f"  ⚠ {base}: النسخة المخزّنة ناقصة (لا {need or CACHE_EXPECT[base]}) — تُحذف ويُعاد التنزيل")
            shutil.rmtree(dest, ignore_errors=True)
        else:
            return None if name != base else dest
    if base == "sham-merged-checkpoint" and not fresh and _on_modelscope():
        if _head_from_modelscope(dest):
            return dest
        shutil.rmtree(dest, ignore_errors=True)
    user = _ensure_credentials()
    if not user:
        return None
    if not shutil.which("kaggle"):
        subprocess.run(["pip", "install", "-q", "-U", "kaggle"], check=False)
    dest.mkdir(parents=True, exist_ok=True)
    ref = f"{owner or user}/{base}"
    r = _kaggle(["kaggle", "datasets", "download", "-d", ref, "-p", str(dest), "--unzip"])
    _unzip_nested(dest)
    if r.returncode != 0 or not any(dest.iterdir()):
        # the whole-dataset archive can answer a bare 404 while every file of the dataset downloads fine one by one (found 2026-10-11 for
        # sham-merged-checkpoint: the lineage silently restarted on each run because this fetch returned None): fall back to file by file
        listing = _kaggle(["kaggle", "datasets", "files", ref, "--csv"])
        names = [l.split(",", 1)[0] for l in (listing.stdout or "").splitlines()[1:] if l.strip() and "," in l]
        got = 0
        for fname in names:
            one = _kaggle(["kaggle", "datasets", "download", "-d", ref, "-f", fname, "-p", str(dest), "--unzip"])
            got += int(one.returncode == 0)
        if got:
            print(f"  • {base}: التنزيل الكامل فشل فنُزّلت الملفات واحداً واحداً ({got}/{len(names)})")
            _unzip_nested(dest)
            r = subprocess.CompletedProcess(r.args, 0, r.stdout, "")
    if (r.returncode != 0 or not any(dest.iterdir())) and base.startswith(CRAWL_PREFIX) and not base.endswith("corpus"):
        shutil.rmtree(dest, ignore_errors=True)
        if _on_modelscope() and base in ms_model_repos(base) and _ms_pull(base, dest) and _has(dest, need):      # disabled for Lightning local-only
            return dest
        shutil.rmtree(dest, ignore_errors=True)
        dest.mkdir(parents=True, exist_ok=True)
    if r.returncode != 0 or not any(dest.iterdir()):
        shutil.rmtree(dest, ignore_errors=True)
        msg = ((r.stderr or "") + (r.stdout or "")).strip().splitlines()
        print(f"  • {base}: غير متاحة ({msg[-1][:160] if msg else 'لا شيء'}) — طبيعي في أول تشغيل لهذا المسار")
        return None
    size_mb = sum(f.stat().st_size for f in dest.rglob("*") if f.is_file()) / 1e6
    print(f"  • {base}: نُزّلت آخر نسخة تلقائياً ({size_mb:,.0f} MB) إلى {dest}")
    if not _has(dest, need):
        print(f"  ⚠ آخر نسخة من {base} لا تحتوي {need} — نشر فوقها دفتر آخر. البحث في النسخ السابقة…")
        older = _walk_back(ref, need, dest)
        if older is not None:
            _repair(base, dest, older)
            return older
        return None if name != base else dest
    return dest


def _checkpoint_step(path: Path) -> tuple[int, bool]:
    """(step, has_optimizer_state) — read without materializing the weights."""
    import torch

    payload = torch.load(path, map_location="cpu", weights_only=False, mmap=True)
    return int(payload.get("step") or 0), "optimizer_state_dict" in payload


def text_checkpoints(root: Path | None) -> list[tuple[int, bool, Path]]:
    if not root:
        return []
    out = []
    for p in root.rglob("*.pt"):
        if not _TEXT_CKPT.match(p.name):
            continue
        try:
            step, has_opt = _checkpoint_step(p)
        except Exception as exc:
            print(f"  ✖ {p}: تعذّرت قراءته ({exc.__class__.__name__})")
            continue
        out.append((step, has_opt, p))
    return sorted(out, key=lambda t: (t[0], t[1]))


def _tokenizer_in(root: Path, pattern: str) -> Path | None:
    found = sorted(root.rglob(pattern))
    return found[0] if found else None


def _dataset_dirs() -> list[Path]:
    """Every top-level attached/downloaded dataset folder under /kaggle/input
    and /tmp/sham_inputs, WHATEVER it happens to be named on Kaggle. Mirrors
    exactly what every Sham notebook did before automatic fetching existed
    (a plain Path("/kaggle/input").rglob("step_*.pt")) -- a manually-attached
    Input is found and used regardless of its title, not only when its name
    happens to match a known slug like "sham-checkpoint"."""
    # Depth 1 only: every real Kaggle dataset mounts as exactly /kaggle/input/<dataset>
    # (and fetch_dataset() downloads to exactly FETCH_ROOT/<name>) -- one level deeper would
    # start picking up a dataset's OWN internal subfolders (e.g. its checkpoints/ folder) as
    # if they were separate datasets.
    return [p for root in input_roots() for p in root.glob("*") if p.is_dir()]


def resume_text_lineage(own: str, forks: list[str] | tuple[str, ...] = (),
                        tokenizer_pattern: str = "*tokenizer*.json",
                        min_vocab: int = 0) -> dict | None:
    """{"checkpoint", "step", "has_optimizer", "tokenizer", "dataset", "forked"} or None.

    Two-stage search:
      1) ANY dataset already attached (Add Input) or already auto-downloaded
         this run, whatever it's named -- the same "just find it" behavior
         every Sham notebook always had. Highest step wins.
      2) Only if nothing at all is attached: auto-download `own` via the
         Kaggle API, then each of `forks` in order, and use the first that
         has both a real checkpoint AND its own tokenizer."""
    from text_tokenizer import ShamTextTokenizer

    def pair_in(root: Path | None, label: str) -> dict | None:
        if root is None:
            return None
        ckpts = text_checkpoints(root)
        if not ckpts:
            return None
        tok = _tokenizer_in(root, tokenizer_pattern)
        if tok is None:
            print(f"  ✖ {label}: فيها نقطة حفظ بلا أداة تقسيم النص الخاصة بها — تُتجاهل")
            return None
        vocab = ShamTextTokenizer.load(tok).vocab_size
        if vocab < min_vocab:
            print(f"  ✖ {label}: أداة تقسيم النص فيها صغيرة (vocab={vocab:,} < {min_vocab:,}) — لا يُستأنف منها")
            return None
        step, has_opt, path = ckpts[-1]
        return {"checkpoint": path, "step": step, "has_optimizer": has_opt, "tokenizer": tok, "dataset": label}

    print(f"البحث عن نقطة الاستئناف ({own}):")
    attached = [x for x in (pair_in(d, d.name) for d in _dataset_dirs()) if x]
    # A notebook continues its OWN lineage (its dataset, or that dataset's old name)
    # whenever that is attached. Another lineage's checkpoint is only a starting
    # point when there is nothing of its own -- otherwise e.g. Track A would jump
    # to the GPU track's checkpoint as soon as that one has more steps, dropping
    # Track A's own training (bug found 2026-09-27).
    own_names = [own, *OLD_NAMES.get(own, ())]
    mine = [x for x in attached if x["dataset"] in own_names]
    if not mine:
        # Own lineage not attached: download it (latest version) before considering
        # anything else, so a notebook never forks again once it has its own dataset.
        # A download that fails for a moment (Kaggle answers 429 when many notebooks call at once) is tried again before anything else is
        # considered: a single line (SINGLE_LINES) that "found nothing" forked from another lineage and trained it for a whole session (2026-12-19).
        for attempt in range(4 if own in SINGLE_LINES else 1):
            for name in own_names:
                x = pair_in(fetch_dataset(name, fresh=attempt > 0), name)
                if x:
                    mine = [x]
                    break
            if mine:
                break
            if own in SINGLE_LINES:
                import time as _t
                print(f"  ⚠ {own}: لم تُنزَّل بعد (محاولة {attempt + 1}) — إعادة بعد قليل")
                _t.sleep(60 * (attempt + 1))
        if not mine and own in SINGLE_LINES:
            # This line exists and is the only one this notebook may train: never fork, never start from zero. Stop the session instead; the
            # restarter runs it again later, when Kaggle answers.
            raise RuntimeError(f"{own}: the line could not be downloaded; refusing to train another lineage in its place")
    if mine:
        picked = max(mine, key=lambda x: x["step"])
        picked["forked"] = False
    else:
        # First run ever: start from the most-trained other lineage (attached, else the forks).
        others = [x for x in attached if x["dataset"] not in own_names]
        if not others:
            others = [x for x in (pair_in(fetch_dataset(f), f) for f in forks) if x]
        picked = max(others, key=lambda x: x["step"]) if others else None
        if picked:
            picked["forked"] = True
    if picked:
        how = "تفرّع لمرة واحدة من" if picked["forked"] else "استئناف من"
        print(f"✅ {how} {picked['dataset']}: {picked['checkpoint'].name} (الخطوة {picked['step']:,}) "
              f"+ {picked['tokenizer'].name}")
    else:
        print("لا توجد نقطة حفظ سابقة — يبدأ من الصفر (متوقَّع فقط في أول تشغيل حقيقي).")
    return adopt_published_head(picked, pair_in)


HEAD_DATASET = "sham-merged-checkpoint"
# Lines that, once they exist, continue ONLY themselves (owner 2026-12-09, Sham 1 path A: «starts once from the published head, afterwards continues
# only itself»). Live 2026-12-19: a sham-one session moved to another copy at step 105,606 while its own line stood at 106,163, trained 400 steps the
# line had already passed, and its result could not be carried (built on another line). Such a line never adopts the head and never forks.
SINGLE_LINES = {"sham-one-checkpoint"}


def adopt_published_head(picked: dict | None, pair_in=None) -> dict | None:
    """2026-10-13: every notebook continued only its OWN old lineage (Track A at step 43,587 on Arabic Wikipedia alone, Track B, …), while the model the Studio
    serves is the published head (sham-merged-checkpoint). Lineages that diverge for weeks cannot be merged back (the gate refuses them), so two months of
    training never reached the model. Now, when the head MEASURES at least as good as the notebook's own lineage on general text (the merge gate's
    distribution), the notebook continues FROM THE HEAD; otherwise it keeps its own lineage exactly as before. Any failure leaves `picked` untouched."""
    if picked is None or picked.get("dataset") == HEAD_DATASET or os.environ.get("SHAM_NO_HEAD") == "1":
        return picked
    if picked.get("dataset") in SINGLE_LINES and not picked.get("forked"):
        return picked                     # a single line continues only itself once it exists
    try:
        root = fetch_dataset(HEAD_DATASET)
        files = sorted(root.rglob("final_merged.pt")) if root else []     # the head's file is not named step_N.pt / final.pt
        toks = sorted(root.rglob("sham_small_tokenizer.json")) if root else []
        if not files or not toks:
            return picked
        head = {"checkpoint": files[0], "step": _checkpoint_step(files[0])[0], "has_optimizer": False, "tokenizer": toks[0],
                "dataset": HEAD_DATASET}
        from sham_base_select import choose_base, make_probe
        best, scores = choose_base([("own", picked["checkpoint"], picked["tokenizer"]), ("head", head["checkpoint"], head["tokenizer"])],
                                   make_probe("cuda" if _cuda() else "cpu"), keep="own", hysteresis=1.0)
        if best == "head" and "head" in scores and "own" in scores:
            print(f"✅ النقطة المنشورة (رأس السلسلة) أفضل بالقياس من سلالة هذا الدفتر: يُكمل منها ({head['step']:,} خطوة)")
            head.update(has_optimizer=False, forked=True)
            return head
    except Exception as exc:
        print(f"⚠ تعذّر الاستئناف من الرأس المنشور ({type(exc).__name__}): تبقى سلالة الدفتر كما هي")
    return picked


def _cuda() -> bool:
    try:
        import torch
        return torch.cuda.is_available()
    except Exception:
        return False


CRAWL_PREFIX = "sham-crawl-"


def crawl_dataset_names(prefix: str = CRAWL_PREFIX) -> dict:
    """Automatic discovery of every collection notebook's output: the
    account's datasets whose name starts with `prefix`, split into models
    and text corpora ({"models": [...], "corpora": [...]}). A new collection
    notebook only has to publish under a name with this prefix — nothing
    else needs to know its name."""
    user = _ensure_credentials()
    found = {"models": [], "corpora": []}
    if not user:
        return found
    if not shutil.which("kaggle"):
        subprocess.run(["pip", "install", "-q", "-U", "kaggle"], check=False)
    names = []
    for page in range(1, 6):
        r = subprocess.run(["kaggle", "datasets", "list", "-m", "-s", prefix, "--csv", "-p", str(page)],
                           capture_output=True, text=True)
        rows = [l.split(",", 1)[0] for l in (r.stdout or "").splitlines()[1:] if "/" in l.split(",", 1)[0]]
        if not rows:
            break
        names += [ref.split("/", 1)[1] for ref in rows if ref.split("/", 1)[0] == user]
    for n in sorted(set(names)):
        if not n.startswith(prefix):
            continue
        (found["corpora"] if n.endswith("corpus") else found["models"]).append(n)
    for n in ms_model_repos(prefix):                                 # collection outputs published to ModelScope (cn trainers)
        if n not in found["models"] and not n.endswith("corpus"):
            found["models"].append(n)
    return found


def account_dataset_names() -> list[str]:
    """Every dataset of the account (names only), via the Kaggle API; [] if unreachable."""
    user = _ensure_credentials()
    if not user:
        return []
    if not shutil.which("kaggle"):
        subprocess.run(["pip", "install", "-q", "-U", "kaggle"], check=False)
    names: list[str] = []
    for page in range(1, 11):
        r = subprocess.run(["kaggle", "datasets", "list", "-m", "--csv", "-p", str(page)],
                           capture_output=True, text=True)
        rows = [l.split(",", 1)[0] for l in (r.stdout or "").splitlines()[1:] if "/" in l.split(",", 1)[0]]
        if not rows:
            break
        names += [ref.split("/", 1)[1] for ref in rows if ref.split("/", 1)[0] == user]
    return sorted(set(names))


_TOKENIZERS_FETCHED = {"done": False}


def tokenizer_dataset_names(names: list[str] | None = None) -> list[str]:
    """Every tokenizer output of the account: a dataset starting with "sham" whose name says tokenizer (the CPU tracks', the Lightning trainer's,
    the old combined ones). Which of them is used is decided by looking inside (tokenizer_select), never by the name."""
    names = account_dataset_names() if names is None else names
    return sorted(n for n in names if n.startswith("sham") and "tokenizer" in n)


def fetch_all_tokenizer_datasets(force: bool = False) -> list[str]:
    """Downloads every tokenizer dataset of the account once per process so the selector sees all of them (owner, 2026-10-12: each notebook must
    find the outputs that exist, not only the ones it was told about). Returns the names that arrived."""
    if _TOKENIZERS_FETCHED["done"] and not force:
        return []
    _TOKENIZERS_FETCHED["done"] = True
    got = []
    for n in tokenizer_dataset_names():
        try:
            if fetch_dataset(n):
                got.append(n)
        except Exception as exc:
            print(f"  ⚠ تعذّر جلب {n}: {exc.__class__.__name__}")
    if got:
        print(f"🧩 مُرمِّزات الحساب التي دخلت المفاضلة: {', '.join(got)}")
    return got


def model_dataset_candidates(names: list[str] | None = None) -> list[str]:
    """Account datasets that may hold a Sham model to merge: every dataset starting with "sham"
    (or the old "nova-small") that is not a tokenizer-only or text-corpus dataset — the name need
    not say "checkpoint". Whether one really holds a model is decided by looking inside it (the
    repair stage + the gate), so a wrong guess costs one log line, never a bad merge."""
    names = account_dataset_names() if names is None else names
    # 2026-10-17: the media factory's batches (sham-media-*), the keeper/orchestrator state, the creds, the token shards and the video data hold no model: they used to be
    # downloaded one by one (60+ datasets, GBs) every merge run only to answer "no checkpoint", and they crowded the real sources out of the per-run budget.
    skip = ("tokenizer", "corpus", "reports", "sham-media-", "keeper", "orchestrator", "runtime-creds", "text-shards", "video", "sham-merged")
    # 2026-10-26: the Sham v2 lineage (donor tokenizer, its own text vocabulary) is a DIFFERENT lineage: its checkpoints must never be offered to the old lineage's merge
    return [n for n in names if n.startswith(("sham", "nova-small")) and not n.startswith("sham-v2") and not any(x in n for x in skip)]


def repo_dataset_names() -> set[str]:
    """Dataset names the repository's notebooks/modules mention (what the project knowingly uses)."""
    import re
    root = Path(__file__).parent
    used: set[str] = set()
    for f in [*root.glob("*.py"), *(root / "kaggle_notebooks").glob("*.ipynb")]:
        try:
            used |= set(re.findall(r"\b(?:sham|nova)-[a-z0-9]+(?:-[a-z0-9]+)*\b", f.read_text(encoding="utf-8")))
        except Exception:
            pass
    return used


def dataset_inventory(names: list[str] | None = None) -> str:
    """Which of the account's datasets the project uses, and which nobody reads (lost/forgotten)."""
    names = account_dataset_names() if names is None else names
    if not names:
        return "📦 تعذّر قراءة قائمة مجموعات البيانات."
    used = repo_dataset_names()
    mine = [n for n in names if n.startswith(("sham", "nova"))]
    unused = [n for n in mine if n not in used and not n.startswith(CRAWL_PREFIX)]
    return (f"📦 مجموعات بيانات شام في حسابك: {len(mine)} | يقرؤها المشروع: {len(mine) - len(unused)}"
            + (f" | لا أحد يقرؤها: {', '.join(unused)}" if unused else ""))


def dataset_exists(slug: str, run=subprocess.run) -> bool:
    """Does the account already hold this dataset? `kaggle datasets list` returns ONE page (20 rows, hottest first), so an
    account with more datasets than that made an existing one look absent and every "create" then failed with "title already
    in use" — the checkpoint stayed in the session's Output and the next session resumed from an older point. Ask Kaggle for
    the dataset by name first, then read every page of the list."""
    try:
        r = run(["kaggle", "datasets", "status", slug], capture_output=True, text=True)
        out = ((r.stdout or "") + (r.stderr or "")).strip().lower()
        if r.returncode == 0 and out and not any(w in out for w in ("404", "not found", "does not exist", "error")):
            return True
    except Exception:
        pass
    for page in range(1, 11):
        try:
            listed = run(["kaggle", "datasets", "list", "-m", "--csv", "-p", str(page)], capture_output=True, text=True)
        except Exception:
            return False
        text = listed.stdout or ""
        if slug in text:
            return True
        if len(text.strip().splitlines()) < 2:
            break
    return False


def _run_limited(cmd: list, limit: float):
    """One attempt of a command with a wall-clock limit (exit code 124 when it does not finish): used for uploads, which must neither retry for hours nor hang."""
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=limit)
    except subprocess.TimeoutExpired:
        print(f"  ⏱ الرفع لم ينتهِ في {int(limit)} ث: {' '.join(str(c) for c in cmd[:4])}")
        return subprocess.CompletedProcess(cmd, 124, "", "timed out (SHAM_KAGGLE_PUBLISH_TIMEOUT)")


PUBLISH_LEDGER = Path("/kaggle/working/publish_failures.json")   # part of the kernel's Output: readable after the session with kernels_output
_LAST_FAILURE: dict = {}


class PublishError(RuntimeError):
    """A finished cycle that never reached its dataset (or ModelScope repo).

    2026-11-28: sham-chat-checkpoint/image-tokenizer froze on 2026-11-08 while their notebook kept running and
    publishing a warning to a log nobody reads during a session -- the upload returned None and the kernel ended
    COMPLETE, so the supervisor saw "20 days old" with no reason anywhere. A lost upload must now fail the step,
    record its cause in PUBLISH_LEDGER (the session Output) and print it, so the kernel is ERROR and the restarter
    and the status snapshot see it instead of silently losing a 5-hour cycle."""


def _publish_strict(strict: bool | None) -> bool:
    if strict is not None:
        return strict
    return os.environ.get("SHAM_PUBLISH_STRICT", "1") != "0"      # strict by default; SHAM_PUBLISH_STRICT=0 restores the old quiet return-None


def _record_publish_failure(name: str, reason: str, detail: str) -> None:
    import time

    global _LAST_FAILURE
    entry = {"at": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()), "dataset": str(name), "reason": reason,
             "detail": (detail or "")[-4000:], "kernel": os.environ.get("KAGGLE_KERNEL_RUN_TYPE", ""),
             "session": os.environ.get("KAGGLE_KERNEL_REF") or os.environ.get("KAGGLE_URL_BASE", "")}
    _LAST_FAILURE = entry
    try:
        ledger = json.loads(PUBLISH_LEDGER.read_text(encoding="utf-8")) if PUBLISH_LEDGER.exists() else []
        if not isinstance(ledger, list):
            ledger = []
        ledger.append(entry)
        PUBLISH_LEDGER.parent.mkdir(parents=True, exist_ok=True)
        PUBLISH_LEDGER.write_text(json.dumps(ledger[-50:], ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception as exc:                                  # the ledger is best-effort; the printed banner never is
        print(f"  ⚠ تعذّر كتابة {PUBLISH_LEDGER}: {type(exc).__name__}")
    print(f"\n❌ فشل نشر {name}: {reason}\n{(detail or '').strip()[-1500:]}\n(سُجّل في {PUBLISH_LEDGER})\n", flush=True)


def publish_dataset(upload_dir: str | Path, name: str, message: str, strict: bool | None = None) -> str | None:
    """Publish a track's output where the merge reads it. On a ModelScope Studio (cn trainers) the PRIVATE ModelScope model repo is tried FIRST (fast from there) and
    Kaggle second with a time limit: uploads to Kaggle from cn kept failing, so a finished 5-hour cycle never reached the merge (inventory 2026-11-14: no dataset
    sham-crawl-ms1). Returns the Kaggle slug, else "modelscope:<repo>". Text corpora (name ends with "corpus") go to Kaggle only.

    If neither door took the files it raises PublishError (strict, the default) instead of returning None: the caller's
    cycle did not reach the merge, and a COMPLETE session that lost its output is a lie. strict=False keeps the quiet
    None for bookkeeping publishes (the restarter's own state) that must not abort the job that produces them."""
    ms = None
    if _on_modelscope() and not str(name).endswith("corpus"):
        ms = publish_modelscope(upload_dir, name, message)
    slug = _publish_kaggle(upload_dir, name, message)
    if slug or ms:
        return slug or ms
    if _publish_strict(strict):
        reason = _LAST_FAILURE.get("reason") or "لم يقبل Kaggle ولا ModelScope الملفات"
        detail = _LAST_FAILURE.get("detail") or ""
        raise PublishError(f"نشر {name} فشل: {reason}\n{detail.strip()[-1500:]}\n(السجل: {PUBLISH_LEDGER})")
    return None


def _publish_kaggle(upload_dir: str | Path, name: str, message: str) -> str | None:
    """Create-or-version the account's dataset `name` from upload_dir
    (subfolders zipped, same "-r zip" rule as every track). Returns the
    slug on success, None on failure with the reason recorded by
    _record_publish_failure (the files stay in this session's Output)."""
    import json

    user = _ensure_credentials()
    if not user:
        _record_publish_failure(name, "لا بيانات دخول Kaggle في هذه الجلسة (KAGGLE_USERNAME/KAGGLE_KEY و kaggle.json من sham-runtime-creds)",
                                "دفاتر كاكل المرفوعة آلياً لا تحصل على أسرار كاكل (HTTP 400)، فتقرأ kaggle.json من مجموعة sham-runtime-creds.")
        return None
    if not shutil.which("kaggle"):
        subprocess.run(["pip", "install", "-q", "-U", "kaggle"], check=False)
    slug = f"{user}/{name}"
    upload_dir = Path(upload_dir)
    (upload_dir / "dataset-metadata.json").write_text(
        json.dumps({"title": name, "id": slug, "licenses": [{"name": "unknown"}]}))
    exists = dataset_exists(slug)
    version_cmd = ["kaggle", "datasets", "version", "-p", str(upload_dir), "-m", message, "-r", "zip"]
    create_cmd = ["kaggle", "datasets", "create", "-p", str(upload_dir), "-r", "zip"]
    limit = int(os.environ.get("SHAM_KAGGLE_PUBLISH_TIMEOUT") or 1500)           # an upload that stalls must not hold the cycle's end for hours
    r = _run_limited(version_cmd if exists else create_cmd, limit)
    out = (r.stdout or "") + (r.stderr or "")
    if not exists and "already in use" in out.lower():
        exists = True
        r = _run_limited(version_cmd, limit)
        out = (r.stdout or "") + (r.stderr or "")
    if r.returncode != 0 and ("429" in out or "too many" in out.lower() or r.returncode == 124):
        import time
        print(f"  ⏳ رفض كاكل الرفع مؤقتاً ({'مهلة' if r.returncode == 124 else '429'}) — محاولة ثانية بعد 45 ثانية")
        time.sleep(45)
        r = _run_limited(version_cmd if exists else create_cmd, limit)
        out = (r.stdout or "") + (r.stderr or "")
    if r.returncode == 0 and "error" not in out.lower():
        print(f"{'نُشرت نسخة جديدة إلى' if exists else 'أُنشئت'} {slug} — التشغيل القادم يلتقطها تلقائياً.")
        return slug
    _record_publish_failure(name, f"kaggle datasets {'version' if exists else 'create'} أعاد {r.returncode}",
                            f"{slug}\n$ {' '.join(str(c) for c in r.args)}\n{out}")
    return None


if __name__ == "__main__":
    import tempfile

    import glob

    import torch

    from checkpoint import save_checkpoint
    from model import ShamSmall, ShamSmallConfig
    from text_tokenizer import train_text_tokenizer

    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        KAGGLE_INPUT = td / "input"
        FETCH_ROOT = td / "fetched"
        os.environ.pop("KAGGLE_USERNAME", None)
        os.environ.pop("KAGGLE_KEY", None)

        cfg = ShamSmallConfig(vocab_size=42256, d_model=32, n_layers=1, n_heads=2, n_kv_heads=1, mlp_hidden=64, max_seq_len=16)
        seed = td / "seed.txt"
        seed.write_text("شام نموذج عربي يتعلم من النصوص الحقيقية. " * 50, encoding="utf-8")
        small_tok = train_text_tokenizer([str(seed)], vocab_size=300)
        # A real, much larger and more varied corpus (this repo's own text files) so this
        # tokenizer's ACHIEVED vocab is genuinely bigger than small_tok's, not just requested
        # bigger -- BPE only merges as far as the corpus's real diversity allows.
        repo_root = Path(__file__).resolve().parents[3]
        big_corpus = [p for p in glob.glob(str(repo_root / "**/*.md"), recursive=True) if Path(p).stat().st_size > 0][:60]
        big_tok = train_text_tokenizer(big_corpus, vocab_size=1200)
        assert big_tok.vocab_size > small_tok.vocab_size * 2, (small_tok.vocab_size, big_tok.vocab_size)

        def make(ds: str, steps: list[int], with_final: int | None = None, tok=small_tok, tok_name="t_tokenizer.json"):
            d = KAGGLE_INPUT / ds / "checkpoints"
            d.mkdir(parents=True)
            m = ShamSmall(cfg)
            opt = torch.optim.AdamW(m.parameters())
            for s in steps:
                save_checkpoint(d / f"step_{s}.pt", m, s, optimizer=opt)
            if with_final is not None:
                save_checkpoint(d / "final.pt", m, with_final)
            tok.save(KAGGLE_INPUT / ds / tok_name)

        # Nothing attached anywhere yet -> no credentials in this sandbox, so no lineage (never crashes).
        assert resume_text_lineage("own-v2", forks=["fork-src"]) is None

        # ANY attached dataset is found and used, WHATEVER it's named on Kaggle -- exactly what
        # every Sham notebook did before automatic fetching existed (owner report, 2026-09-24: a
        # notebook manually resumed for months from an Input the code never knew the name of).
        make("some-title-the-owner-picked", [900])
        got = resume_text_lineage("own-v2", forks=["fork-src"])
        assert got["dataset"] == "some-title-the-owner-picked" and got["step"] == 900 and got["forked"]

        # Among several attached, the highest step wins regardless of which one matches own/forks.
        make("fork-src", [300], with_final=350)
        got = resume_text_lineage("own-v2", forks=["fork-src"])
        assert got["dataset"] == "some-title-the-owner-picked" and got["step"] == 900, got
        assert got["tokenizer"].parent.name == "some-title-the-owner-picked"  # paired from the SAME directory

        # own dataset attached -> it wins EVEN WITH FEWER STEPS than another attached lineage
        make("own-v2", [120])
        got = resume_text_lineage("own-v2", forks=["fork-src"])
        assert not got["forked"] and got["dataset"] == "own-v2" and got["step"] == 120, got
        # an old name of the own dataset counts as own
        OLD_NAMES["own-v2"] = ("own-old",)
        make("own-old", [500])
        got = resume_text_lineage("own-v2", forks=["fork-src"])
        assert not got["forked"] and got["dataset"] == "own-old" and got["step"] == 500, got

        # tokenizer too small in every attached dataset -> all rejected, even the highest step; a
        # lower-step dataset whose tokenizer actually meets min_vocab is picked instead.
        make("full-vocab-but-behind", [50], tok=big_tok)
        threshold = (small_tok.vocab_size + big_tok.vocab_size) // 2
        got = resume_text_lineage("own-v2", forks=["fork-src"], min_vocab=threshold)
        assert got is not None and got["dataset"] == "full-vocab-but-behind" and got["step"] == 50, got
        # nested zip extraction (CLI download shape)
        z = FETCH_ROOT / "zipped"
        (z / "src").mkdir(parents=True)
        (z / "src" / "a.txt").write_text("x")
        shutil.make_archive(str(z / "checkpoints"), "zip", z / "src")
        shutil.rmtree(z / "src")
        _unzip_nested(z)
        assert (z / "checkpoints" / "a.txt").exists() and not list(z.rglob("*.zip"))
        assert fetch_dataset("missing-without-credentials") is None
        assert {p.name for p in rglob_inputs("*.txt")} == {"a.txt"}
    print("sham_inputs self-test: OK")


# Every training notebook imports this module before it trains: install the
# per-session learning-rate schedule fix here so resumed runs stop training at
# a tenth of their intended rate (see sham_schedule.py) — no notebook cell
# changes, so no re-import needed.
try:
    import sham_schedule as _sham_schedule
    _sham_schedule.install()
except Exception as _exc:  # never block a run over this
    print(f"sham_schedule not installed: {_exc}")

# Same mechanism for the image/audio tokenizers: codebook revival instead of
# the vanilla VQ training that collapsed to ~10 of 8,192 codes (sham_vq.py).
try:
    import sham_vq as _sham_vq
    _sham_vq.install()
except Exception as _exc:
    print(f"sham_vq not installed: {_exc}")

# And the contrastive text<->media link loss inside train.train (sham_link_contrast.py):
# stage 2 and the chat stage pull each caption toward its own image/sound.
try:
    import sham_link_contrast as _sham_link_contrast
    _sham_link_contrast.install()
except Exception as _exc:
    print(f"sham_link_contrast not installed: {_exc}")

# The session-level pieces every plain-text training notebook gets without a cell change:
# the held-out yardstick that tells learning from memorising (sham_train_eval.py).
try:
    import sham_train_eval as _sham_train_eval
    _sham_train_eval.install()
except Exception as _exc:
    print(f"sham_train_eval not installed: {_exc}")

# Sham is a general model: its text is spelled with the general tokenizer (many languages, code, math)
# and older checkpoints are moved to it on load — no cell change (sham_general_text.py).
try:
    import sham_general_text as _sham_general_text
    _sham_general_text.install()
except Exception as _exc:
    print(f"sham_general_text not installed: {_exc}")

# Mixed precision on GPU sessions (sham_amp.py): fp16 + loss scaling on a T4, CPU untouched.
try:
    import sham_amp as _sham_amp
    _sham_amp.install()
except Exception as _exc:
    print(f"sham_amp not installed: {_exc}")

# Cell fixes reach already-imported notebooks without re-importing them (sham_cell_sync.py).
try:
    import sham_cell_sync as _sham_cell_sync
    _sham_cell_sync.install()
except Exception as _exc:
    print(f"sham_cell_sync not installed: {_exc}")

# SHAM_HUB_COMPAT (2026-10-16): مجموعات بسكربت تحميل قديم (مثل Bactrian-X) تُقرأ
# من نسخة parquet بدل أن ترجع 0 صفوف. إضافي فقط؛ لا يؤثر على أي مصدر آخر.
try:
    from sham_hub_compat import install as _sham_hub_compat_install
    _sham_hub_compat_install()
except Exception:
    pass


# When this session ends (even on failure), ask the restarter to run instead of waiting for GitHub's lagging cron (sham_trigger_restarter.py, 2026-10-16).
try:
    import sham_trigger_restarter as _sham_trigger_restarter
    _sham_trigger_restarter.install()
except Exception as _exc:
    print(f"sham_trigger_restarter not installed: {_exc}")
