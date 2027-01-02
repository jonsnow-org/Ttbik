"""
Keeps the owner's long-running Kaggle notebooks in a continuous cycle (owner, 2026-10-13: "instead of working a few hours a day and stopping until tomorrow").

A notebook cannot restart itself after it ends (its session dies with it), so this watcher runs OUTSIDE Kaggle, on a free GitHub schedule, every 15 minutes:

  which notebooks: the PRIMARY notebook of each track named in the repository variable SHAM_RESTART_TRACKS (e.g. cpu_training_track,research_track,chat_stage,
  image_tokenizer,live_trainer), found on the owner's Kaggle account by the same content markers sham_registry already uses (no names needed from her);
  and/or explicit `owner/slug`s in the secret SHAM_RESTART_KERNELS. Without the file ai-system/supervision/RESTARTER_LIVE containing 1 (or SHAM_RESTART_LIVE=1) it only reports what it WOULD do (dry run).
  for each of them:
    running or queued                       -> nothing
    stopped for the first time it is seen   -> the grace period starts (GRACE_MINUTES; default 0 = pushed at once)
    stopped for longer than the grace       -> push a new version (kaggle_auto_resume.resume_kernel, GPU when the owner chose it and the quota
                                               allows, else CPU), at most MAX_PER_DAY times a day
    two quick failures in a row after a push-> STOP restarting this notebook and say so (circuit breaker): a push can detach a notebook's Secrets
                                               (a documented Kaggle limit, 2026-09-20), after which every run would die in its first cell

Public Actions logs show «دفتر 1»، «دفتر 2» only: never a real name. The state (times, counters, GPU-fallback memory; keys are hashes) lives in the owner's private
dataset sham-keeper-state. Offline self-test (no credentials): python sham_restarter.py
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from pathlib import Path

GRACE_MINUTES = int(os.environ.get("SHAM_RESTART_GRACE_MINUTES", "0"))  # 0: push on first sighting (GitHub cron runs only every 3-5h)
MAX_PER_DAY = 8
QUICK_FAIL_MINUTES = 90
BREAKER_AT = 2
STATE_DATASET = "sham-keeper-state"
STATE_FILE = "restarter_state.json"
RUNNING = {"RUNNING", "QUEUED"}
SNAPSHOT_LINES = int(os.environ.get("SHAM_SNAPSHOT_LINES", "60"))


def _http_why(exc: Exception) -> str:
    """The status and the response body of a refused Kaggle push (2026-12-11: sham-v2-tools-train logged only "failed: HTTPError", so the reason -- quota, slug, size -- was invisible)."""
    resp = getattr(exc, "response", None)
    body = ""
    if resp is not None:
        try:
            body = f"HTTP {resp.status_code}: {resp.text[:300]}"
        except Exception:  # noqa: BLE001
            body = ""
    return (body or str(exc))[:400]


def _key(slug: str) -> str:
    return hashlib.sha1(slug.encode()).hexdigest()[:10]

FIX_EPOCH = "2027-01-02-qalam-media"    # the Qalam GPU session no longer dies before its first step on a media path without training rows (tpu_train.check_ids)


class HashedState(dict):
    """kaggle_auto_resume keeps its GPU-fallback memory under the real slug: keep the stored keys hashed instead."""

    def setdefault(self, slug, default=None):
        return super().setdefault(_key(slug), default)


def decide(status: str, entry: dict, now: float, grace_s: float = GRACE_MINUTES * 60) -> str:
    """'skip' | 'wait' | 'push' | 'blocked' — pure logic, tested below. Mutates `entry` (the notebook's own record)."""
    day = time.strftime("%Y-%m-%d", time.gmtime(now))
    if entry.get("day") != day:
        entry["day"], entry["pushes_today"] = day, 0
    last_push = entry.get("last_push")
    if status in RUNNING:
        entry["idle_since"] = None
        if last_push and now - last_push > QUICK_FAIL_MINUTES * 60:
            entry["quick_fails"] = 0            # it stayed alive long enough: the last push did not break it
        return "skip"
    quick = bool(last_push) and now - last_push < QUICK_FAIL_MINUTES * 60 + 30 * 60 and status == "ERROR" and not entry.get("counted_fail")
    if quick:
        entry["quick_fails"] = int(entry.get("quick_fails", 0)) + 1
        entry["counted_fail"] = True
    if int(entry.get("quick_fails", 0)) >= BREAKER_AT:
        entry["blocked"] = True
    if entry.get("blocked"):
        return "blocked"
    if not entry.get("idle_since"):
        entry["idle_since"] = now
        if grace_s > 0:
            return "wait"
    if now - entry["idle_since"] < grace_s:
        return "wait"
    if int(entry.get("pushes_today", 0)) >= MAX_PER_DAY:
        return "wait"
    return "push"


MAX_RUNNING = int(os.environ.get("SHAM_MAX_RUNNING", "5"))      # 2026-10-26 (owner): Kaggle allows 5 notebooks running at once; a 6th push would fail


def run(slugs: list[str], api, state: dict, resume, now: float | None = None, log=print, grace_s: float | None = None,
        max_running: int | None = None, first: set | None = None, outside_running: int = 0, create=None, creatable: set | None = None, snapshot=None) -> list[str]:
    """`first`: slugs that get the free slots first (the important notebooks); `max_running`: never push a notebook while that many of the watched ones are already running.
    `snapshot(slug)`: text of the end of the finished session's log; printed just before the new version replaces it (a pushed version overwrites the previous session's log for good, which left
    the reason a session did not publish unreadable: sham-one 2026-12-10, 11 h session, no new checkpoint)."""
    now = now or time.time()
    cap = MAX_RUNNING if max_running is None else max_running
    order = sorted(range(len(slugs)), key=lambda i: (0 if slugs[i] in (first or ()) else 1, i))
    slugs = [slugs[i] for i in order]
    notes = []
    accel = HashedState(state.setdefault("accelerator", {}))
    state["accelerator"] = accel
    nbs = state.setdefault("notebooks", {})
    statuses: dict[str, str] = {}
    for slug in slugs:
        try:
            st = api.kernels_status(slug).status
            statuses[slug] = getattr(st, "name", str(st)).split(".")[-1].upper()
        except Exception as exc:
            statuses[slug] = ""
            if create is not None and slug in (creatable or ()):
                statuses[slug] = "MISSING"          # a notebook of ours that is not on the account yet (sham-one before its first push): it is created, not skipped
                log(f"دفتر {slug} غير موجود على الحساب بعد ({type(exc).__name__}) — يُنشأ أول مرة")
            else:
                log(f"تعذّرت قراءة حالة دفتر ({type(exc).__name__}) — لا إجراء")
    running = sum(1 for k, v in statuses.items() if v in RUNNING and not is_tpu(k)) + outside_running   # notebooks of the same account that this watcher does not push (Nova 1) take slots too
    # 2026-12-31: Kaggle counts its session limits per accelerator ("Maximum batch CPU session count of 5"), so the TPU notebook neither takes nor waits for one of the five CPU/GPU slots
    # (qalam-tpu waited 15 h behind the five Sham sessions with the 20 TPU hours unused). It has its own limit of TPU_MAX_RUNNING.
    tpu_running = sum(1 for k, v in statuses.items() if v in RUNNING and is_tpu(k))

    def full(slug: str) -> bool:
        return tpu_running >= TPU_MAX_RUNNING if is_tpu(slug) else running >= cap

    def took(slug: str) -> None:
        nonlocal running, tpu_running
        if is_tpu(slug):
            tpu_running += 1
        else:
            running += 1
    for i, slug in enumerate(slugs, 1):
        label = f"دفتر {i} [{slug} — https://www.kaggle.com/code/{slug}]"  # owner 2026-11-23: real names and links in the log
        entry = nbs.setdefault(_key(slug), {})
        status = statuses[slug]
        if not status:
            continue
        if status == "MISSING":
            recent = now - float(entry.get("last_push") or 0) < 6 * 3600            # never twice within 6 h (an unreadable status must not start a duplicate run)
            if recent:
                line = f"{label}: لم يُقرأ حاله وقد دُفع قبل أقل من 6 ساعات — لا إجراء"
            elif full(slug):
                line = f"{label}: ينتظر مكانًا ليُنشأ ({running} دفاتر تعمل الآن، الحد {cap} في كاكل)"
            else:
                try:
                    result = create(slug)
                except Exception as exc:
                    result = f"failed: {type(exc).__name__}: {str(exc)[:120]}"
                if str(result).startswith("pushed"):
                    took(slug)
                    entry.update(last_push=now, idle_since=None, counted_fail=False, pushes_today=int(entry.get("pushes_today", 0)) + 1)
                line = f"{label}: أُنشئ أول مرة — {result}"
            log(line)
            notes.append(line)
            continue
        queued_too_long = False
        if status != "QUEUED":
            entry.pop("queued_since", None)
            entry.pop("queued_kept", None)
        if status == "QUEUED" and wants_gpu(slug, accel):
            gpu_entry = dict.setdefault(accel, _key(slug), {})      # the keys are already hashed: HashedState.setdefault would hash them again
            # 2026-12-12 (live): the tick at 22:05Z saw sham-one QUEUED with NO last_push in the saved state (an empty state file), so the rule never fired. The first tick that sees it queued
            # starts the clock (queued_since); the earliest known time (our last push, or that first sight) is what the limit counts from.
            entry.setdefault("queued_since", now)
            known = [t for t in (float(entry.get("last_push") or 0), float(entry.get("queued_since") or 0)) if t]
            last_push = min(known) if known else 0
            if last_push and now - last_push > QUEUED_GPU_MAX_MIN * 60 and not gpu_entry.get("gpu_fallback_since") and not entry.get("queued_kept"):
                gpu_entry["gpu_fallback_since"] = now            # resume() then pushes the CPU version
                queued_too_long = True
                running -= 1                                      # the queued session is replaced, it does not take a second slot
                log(f"{label}: QUEUED منذ أكثر من {QUEUED_GPU_MAX_MIN} دقيقة بعد طلب GPU — يُدفع على المعالج بدل الانتظار")
        action = "push" if queued_too_long else decide(status, entry, now, GRACE_MINUTES * 60 if grace_s is None else grace_s)
        backoff_until = float(state.get("kaggle_429_until") or 0)
        if action == "push" and now < backoff_until:
            line = f"{label}: {status} — ينتظر: رفض كاكل الطلبات (429) فلا دفع حتى {time.strftime('%H:%M', time.gmtime(backoff_until))}Z"
            log(line)
            notes.append(line)
            continue
        if action == "push" and full(slug):
            line = f"{label}: {status} — ينتظر: {running} دفاتر تعمل الآن (الحد {cap} في كاكل)"
            log(line)
            notes.append(line)
            continue
        if action == "push":
            if snapshot is not None:
                try:
                    tail = snapshot(slug)
                except Exception as exc:                       # reading the old log must never stop the restart
                    tail = f"(log not read: {type(exc).__name__})"
                if tail:
                    log(f"{label}: نهاية سجل الجلسة المنتهية ({status}):\n{tail}")
            try:
                result = resume(slug, accel)
            except Exception as exc:
                result = f"failed: {type(exc).__name__}: {_http_why(exc)}"
            if queued_too_long and not str(result).startswith("pushed"):
                # 2026-12-26 (live): Kaggle keeps a QUEUED session (the push answers still_running), so no CPU version replaced it, yet the GPU-fallback mark stayed: Sham 1's NEXT
                # push would then go to the CPU for GPU_RETRY_HOURS and the 4B tools stage was held, both for a fallback that never happened. The mark is taken back and this queued
                # session is kept (one try per queued session: queued_kept, cleared when the status changes).
                dict.setdefault(accel, _key(slug), {}).pop("gpu_fallback_since", None)
                entry["queued_kept"] = now
                running += 1
                log(f"{label}: لم يقبل كاكل نسخة بديلة لجلسة في الطابور ({result}) — تبقى جلسة GPU المنتظرة، ولم يُسجَّل تحويل إلى المعالج")
            if result == "pushed" or str(result).startswith("pushed"):   # a dry run records nothing
                took(slug)
                entry.update(last_push=now, idle_since=None, counted_fail=False, pushes_today=int(entry.get("pushes_today", 0)) + 1)
            line = f"{label}: كان {status} — " + ("كانت ستُدفع نسخة جديدة (وضع تجريبي)" if result == "dry-run" else f"دُفعت نسخة جديدة ({result})")
        elif action == "blocked":
            line = f"{label}: ⚠ توقّف المراقب عن دفعه (فشل مرتين بسرعة بعد الدفع — افتحي الدفتر وتأكدي أن الأسرار والمسرّع كما كانا)"
        elif action == "wait":
            line = f"{label}: {status} — مهلة قبل إعادة التشغيل"
        else:
            line = f"{label}: {status} — يعمل، لا إجراء"
        log(line)
        notes.append(line)
        if action == "push":
            res_str = str(result)
            if "429" in res_str or "RESOURCE_EXHAUSTED" in res_str:
                # 2026-12-11: a restart every ~7 minutes kept Kaggle's limit exhausted for 10+ hours. Wait 30 min after the first refusal, doubling up to 4 h, and forget it after a success.
                strikes = int(state.get("kaggle_429_strikes") or 0) + 1
                state["kaggle_429_strikes"] = strikes
                state["kaggle_429_until"] = now + min(30 * 60 * 2 ** (strikes - 1), 4 * 3600)
                break
            if res_str.startswith("pushed"):
                state.pop("kaggle_429_strikes", None)
                state.pop("kaggle_429_until", None)
            time.sleep(3)
    return notes


def resolve_tracks(api, tracks: list[str], workdir: Path, log=print) -> dict[str, str]:
    """{track: real ref} of each track's primary notebook, found by sham_registry's content markers. Prints aliases only."""
    import sham_registry as reg
    rl = reg.RateLimitedApi(api, min_interval=4.0, retries=8)
    kernels, _ds = reg.discover(rl, workdir, with_logs=False)
    reg.assign_roles(kernels)
    out = {}
    for t in tracks:
        mine = [k for k in kernels if k.track == t]
        prim = [k for k in mine if k.role == "primary"]
        if not prim:
            log(f"{t}: لا دفتر أساسي على الحساب ({len(mine)} دفتر بهذا المسار) — يُتخطى")
            continue
        k = prim[0]
        out[t] = k.ref
        log(f"{t}: دفتر أساسي واحد من {len(mine)} (آخر تشغيل {(k.last_run or '')[:10]}، {'GPU' if k.gpu else 'CPU'}، الحالة {k.status})")
    return out


# Additive (owner approved 2026-10-16): notebooks watched by explicit name, with their source folder in this repo.
EXTRA_KERNELS = {
    # Owner's order 2026-12-09 (path A): Sham 1 trains in ONE line: this notebook, one checkpoint dataset (sham-one-checkpoint) that is also what the served Sham 1 loads.
    "jonsnowjonsnow/sham-one": Path(__file__).resolve().parent.parent / "colab" / "sham_small" / "kaggle_notebooks" / "sham_one",
    # 2026-12-29 (owner: train the fast writer in parallel): Sham 1's answer writer, free CPU only, its own dataset; it serves nothing.
    "jonsnowjonsnow/sham-answer-writer": Path(__file__).resolve().parent.parent / "colab" / "sham_small" / "kaggle_notebooks" / "sham_answer_writer",
    # (2026-11-23, owner: Kaggle is only for the original Sham; Sham Pro and Nova train on the Chinese ModelScope) the Sham v2 base notebook is no longer watched or pushed.
    # 2026-11-29 (owner: "the monitor cycles the notebooks, add them"): Sham Pro's focused stages join the cycle (CPU only, resume from their own lineage dataset).
    "jonsnowjonsnow/sham-v2-tools-train": Path(__file__).resolve().parent.parent / "colab" / "sham_small" / "kaggle_notebooks" / "sham_v2_tools",
    "jonsnowjonsnow/sham-v2-media-train": Path(__file__).resolve().parent.parent / "colab" / "sham_small" / "kaggle_notebooks" / "sham_v2_media",
    # 2026-12-11: Sham Pro's tools stage on the SERVED donor (Qwen3-4B-Instruct-2507, low-rank adapters, bfloat16), its own lineage dataset sham-pro-4b-tools-checkpoint.
    "jonsnowjonsnow/sham-pro-4b-tools-train": Path(__file__).resolve().parent.parent / "colab" / "sham_small" / "kaggle_notebooks" / "sham_pro_4b_tools",
    # 2026-12-28 (owner: «video is not trained, why? it must be»): the motion tokenizer of Sham 1's own video. Its notebook existed and was never pushed; CPU.
    "jonsnowjonsnow/sham-video-tokenizer": Path(__file__).resolve().parent.parent / "colab" / "sham_small" / "kaggle_notebooks" / "sham_video_tokenizer",
    # 2026-12-30: Qalam's own image codec (its media were never trained: the codec did not exist). CPU only: the weekly GPU stays Sham 1's.
    "jonsnowjonsnow/qalam-image-codec": Path(__file__).resolve().parents[2] / "qalam" / "notebooks" / "kaggle_image_codec",
    # 2026-12-30 (owner: use the 20 free weekly TPU hours for Qalam first): a TPU copy of Qalam's live weights, kept in its own dataset qalam-tpu-copy; it never writes qalam-state.
    "jonsnowjonsnow/qalam-tpu": Path(__file__).resolve().parents[2] / "qalam" / "notebooks" / "kaggle_tpu",
    # 2026-12-31 (owner: 10 of the weekly GPU hours are Qalam's): the same copy trained on a GPU, kept in qalam-gpu-copy. Two sessions of about 5 h a week.
    "jonsnowjonsnow/qalam-gpu": Path(__file__).resolve().parents[2] / "qalam" / "notebooks" / "kaggle_gpu",
}
QALAM_GPU = "jonsnowjonsnow/qalam-gpu"


def is_weekly(slug: str) -> bool:
    """Pushed as the repository says (its accelerator is never switched) and at most TPU_STARTS_PER_WEEK times per quota week: Qalam's TPU and GPU sessions."""
    return slug == QALAM_GPU or is_tpu(slug)

# A notebook whose repo metadata asks for the TPU (qalam-tpu) is pushed as it is (the GPU/CPU switch would strip the TPU), and at most TPU_STARTS_PER_WEEK times per quota week
# (Kaggle resets the 20 free TPU hours on Saturday 00:00 UTC; a session is at most 9 hours, so two sessions stay under 20).
TPU_STARTS_PER_WEEK = 2
TPU_MAX_RUNNING = 1


def is_tpu(slug: str) -> bool:
    src = EXTRA_KERNELS.get(slug)
    try:
        return bool(src) and bool(json.loads((src / "kernel-metadata.json").read_text(encoding="utf-8")).get("enable_tpu"))
    except Exception:
        return False


def tpu_week_full(state: dict, slug: str, now=None) -> bool:
    import datetime as _dt
    now = now or _dt.datetime.now(_dt.timezone.utc)
    week = now - _dt.timedelta(days=(now.weekday() - 5) % 7, hours=now.hour, minutes=now.minute, seconds=now.second, microseconds=now.microsecond)   # last Saturday 00:00 UTC
    starts = [t for t in (state.get("tpu_starts") or {}).get(slug, []) if t >= week.isoformat()]
    return len(starts) >= TPU_STARTS_PER_WEEK


def tpu_started(state: dict, slug: str, now=None) -> None:
    import datetime as _dt
    now = now or _dt.datetime.now(_dt.timezone.utc)
    keep = [t for t in (state.setdefault("tpu_starts", {})).get(slug, []) if t >= (now - _dt.timedelta(days=14)).isoformat()]
    state["tpu_starts"][slug] = keep + [now.isoformat()]


# The notebooks that trained Sham 1 on separate copies (path A retires them: their copies could not be merged back, the gate refused all of them). They stay in the repository and on
# Kaggle untouched; the restarter just no longer pushes them, whatever the SHAM_RESTART_KERNELS secret or the tracks still name.
RETIRED_BRANCHES = {
    "jonsnowjonsnow/notebook3-8", "jonsnowjonsnow/notebook", "jonsnowjonsnow/notebooka-bshamel",
    "jonsnowjonsnow/sham-arabic-sft", "jonsnowjonsnow/sham-repair-remerge",
}
# 2026-12-11 (owner's hand-off: "you review and decide"): Sham Pro's tools and media notebooks train the Qwen3-1.7B lineage, while the served body is Qwen3-4B-Instruct-2507 and
# hosting/gh-runner/lineage.adopt never serves a lineage trained on another donor. They are no longer restarted (a running session finishes on its own; nothing is deleted on Kaggle
# or here). Sham Pro's tool training moves to an adapter on the served 4B body; take a slug out of this set to watch it again.
PAUSED = {"jonsnowjonsnow/sham-v2-tools-train", "jonsnowjonsnow/sham-v2-media-train"}
SHAM_ONE = "jonsnowjonsnow/sham-one"
SHAM_PRO_TOOLS = "jonsnowjonsnow/sham-v2-tools-train"      # Sham Pro's tool training: measured 2026-12-10 on CPU it gains ~2 correct tool choices per 470 steps, so it also takes the GPU when one is free
# Owner's order 2026-12-11: the weekly GPU goes to Sham 1 first, then Sham Pro's tool training. sham-v2-tools-train still trains the Qwen3-1.7B lineage, while the served Sham Pro body is
# Qwen3-4B-Instruct-2507 and hosting/gh-runner/lineage.adopt never serves a lineage trained on another donor: GPU hours spent there cannot reach the served model. Only Sham 1 asks for the
# GPU until the tools training runs on the served donor; add SHAM_PRO_TOOLS back here then.
GPU_FIRST = (SHAM_ONE,)
# 2026-12-12: sham-one sat QUEUED for 3 h+ after a GPU request (Kaggle: queued counts as running, so the restarter never acted) and the line published nothing for 2.5 days.
# A GPU notebook still QUEUED this long after OUR push is pushed again on the CPU (the existing GPU_RETRY_HOURS rule asks for the GPU again later).
QUEUED_GPU_MAX_MIN = int(os.environ.get("SHAM_QUEUED_GPU_MAX_MIN", "45"))
SHAM_PRO_4B_TOOLS = "jonsnowjonsnow/sham-pro-4b-tools-train"


def cpu_hold(slug: str, accel: dict) -> bool:
    """Nothing is held off the CPU any more. The 4B tools stage was held (four CPU sessions, 0 steps): the cause was bfloat16 on a CPU without that hardware (measured 2026-12-28, the
    backward pass about 150x slower); it now trains in float32 there (sham_v2_train.cpu_float32), so it runs on the CPU while the weekly GPU is Sham 1's or used up."""
    return False


def wants_gpu(slug: str, accel: dict) -> bool:
    """Owner's order 2026-12-11: Sham 1 first, then Sham Pro's tools. Sham 1 always asks for the GPU; the 4B tools stage asks only while Sham 1's own last push got the GPU (its
    accelerator memory has no quota fallback), so it never takes the weekly hours before Sham 1 does."""
    if slug in GPU_FIRST:
        return True
    if slug == SHAM_PRO_4B_TOOLS:
        one = dict.get(accel, _key(SHAM_ONE)) or {}
        return bool(one) and not one.get("gpu_fallback_since")
    return False


class _RepoMetaApi:
    """Wraps the Kaggle api for a notebook whose source lives in this repository: "pulling" it copies the repo's kernel-metadata.json and notebook instead of calling Kaggle.

    2026-12-11: every restart of sham-one, sham-v2-tools-train and sham-v2-media-train died in kernels_pull with "HTTP 429 Too many requests (RESOURCE_EXHAUSTED)" from 2026-12-10 ~19:55Z
    (tools) and 00:50Z (sham-one) on, while evolve-push's plain `kaggle kernels push` from local files was accepted at 06:11Z. The pulled copy was thrown away anyway (the repo's metadata
    and notebook replaced it), so the pull is dropped: one Kaggle call less per restart, and the push no longer depends on the rate-limited read."""
    def __init__(self, api, src: Path):
        self._api, self._src = api, src

    def __getattr__(self, name):
        return getattr(self._api, name)

    def kernels_pull(self, slug, path, *a, **kw):
        meta = self._src / "kernel-metadata.json"
        (Path(path) / "kernel-metadata.json").write_bytes(meta.read_bytes())
        code = json.loads(meta.read_text(encoding="utf-8"))["code_file"]
        (Path(path) / code).write_bytes((self._src / code).read_bytes())
        return None


def _evolve_push_waiting() -> bool:
    """True when an evolve-push.yml run (queued / in progress) exists: it is the one waiting for a slot. Any error = no reservation."""
    import urllib.request
    tok, repo = os.environ.get("GH_TOKEN", ""), os.environ.get("GITHUB_REPOSITORY", "")
    if not tok or not repo:
        return False
    n = 0
    for st in ("in_progress", "queued"):
        req = urllib.request.Request(f"https://api.github.com/repos/{repo}/actions/workflows/evolve-push.yml/runs?status={st}&per_page=5",
                                     headers={"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=20) as r:
            n += int(json.load(r).get("total_count", 0))
    return n > 0


def main() -> int:
    slugs = [s.strip() for s in os.environ.get("SHAM_RESTART_KERNELS", "").split(",") if s.strip()]
    tracks = [s.strip() for s in os.environ.get("SHAM_RESTART_TRACKS", "").split(",") if s.strip()]
    flag = Path(__file__).with_name("RESTARTER_LIVE")       # a file in the repository (owner's decision recorded in git); SHAM_RESTART_LIVE=1 also works
    live = os.environ.get("SHAM_RESTART_LIVE") == "1" or (flag.exists() and flag.read_text(encoding="utf-8").strip() == "1")
    if not live and os.environ.get("GITHUB_EVENT_NAME") == "schedule":
        print("الوضع التجريبي: التشغيلات المجدولة لا تفعل شيئاً (المسح بطيء ويرهق حدود كاكل). شغّليه يدوياً لترَي ما سيراقبه، أو فعّلي الملف RESTARTER_LIVE.")
        return 0
    if not slugs and not tracks and not EXTRA_KERNELS:
        print("لا مسارات في SHAM_RESTART_TRACKS ولا دفاتر في SHAM_RESTART_KERNELS — لا شيء يُراقَب.")
        return 0
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "colab" / "sham_small"))
    from kaggle_auto_resume import _load_kaggle_api, resume_kernel
    from sham_inputs import fetch_dataset, publish_dataset

    api = _load_kaggle_api()
    root = fetch_dataset(STATE_DATASET)
    files = sorted(root.rglob(STATE_FILE)) if root else []
    state = json.loads(files[0].read_text(encoding="utf-8")) if files else {}
    loaded = json.dumps(state, ensure_ascii=False, sort_keys=True)
    work = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / "restarter"
    work.mkdir(parents=True, exist_ok=True)
    today = time.strftime("%Y-%m-%d", time.gmtime())
    resolved = state.get("resolved", {})
    if tracks and (resolved.get("day") != today or set(resolved.get("refs", {})) != set(tracks)):
        resolved = {"day": today, "refs": resolve_tracks(api, tracks, work / "scan")}   # once a day: the scan reads every notebook (slow, rate-limited)
        state["resolved"] = resolved
    else:
        print(f"المسارات محلولة اليوم: {len(resolved.get('refs', {}))} دفتراً")
    watch = [w for w in dict.fromkeys(list(resolved.get("refs", {}).values()) + slugs + list(EXTRA_KERNELS)) if w not in RETIRED_BRANCHES and w not in PAUSED]
    print(f"عدد الدفاتر المراقَبة: {len(watch)} | الوضع: {'حي' if live else 'تجريبي (لا دفع)'}")

    # 2026-10-17 (owner): every main notebook was on CPU for weeks (~1,000 steps per 5 h), so the model did not move. The tracks named in SHAM_GPU_TRACKS
    # (default since 2026-10-26, owner: the IMPORTANT notebooks only start on GPU: all_in_one = the one that trains the published head, chat_image_in_one = chat + media
    # tokenizers) spend Kaggle's free weekly GPU quota; they fall back to CPU when it is out and try the GPU again after a day (kaggle_auto_resume.prefer_gpu).
    # Every other notebook stays on CPU. SHAM_GPU_TRACKS="" turns this off; SHAM_GPU_TRACKS="all_in_one,ab_in_one,..." changes the set.
    gpu_tracks = [t.strip() for t in os.environ.get("SHAM_GPU_TRACKS", "all_in_one,chat_image_in_one").split(",") if t.strip()]
    gpu_slugs = {resolved.get("refs", {}).get(t) for t in gpu_tracks} - {None}

    def resume(slug, accel):
        if not live:
            return "dry-run"
        if cpu_hold(slug, accel):
            return "held: waits for the GPU (measured 2026-12-22: on the CPU the 4B tools session trains 0 steps)"
        src = EXTRA_KERNELS.get(slug)
        if src and is_weekly(slug):
            if tpu_week_full(state, slug):
                return f"held: {TPU_STARTS_PER_WEEK} accelerator sessions already this quota week"
            out = resume_kernel(slug, str(src / json.loads((src / "kernel-metadata.json").read_text(encoding="utf-8"))["code_file"]), work_dir=work / _key(slug),
                                api=_RepoMetaApi(api, src), sync_from_repo=True, auto_accelerator=False, state=accel, runtime_fixes=True)
            if out == "pushed":
                tpu_started(state, slug)
            return out
        if src:   # 4th notebook (2026-10-16): push the repo's arabic_sft/ notebook + its kernel-metadata.json (resumes from its own checkpoint dataset)
            return resume_kernel(slug, str(src / json.loads((src / "kernel-metadata.json").read_text(encoding="utf-8"))["code_file"]), work_dir=work / _key(slug), api=_RepoMetaApi(api, src),
                                 sync_from_repo=True, auto_accelerator=True, state=accel, runtime_fixes=True, prefer_gpu=wants_gpu(slug, accel))   # GPU when free, else CPU; see wants_gpu
        return resume_kernel(slug, None, work_dir=work / _key(slug), api=api, auto_accelerator=True, state=accel,
                             runtime_fixes=True, prefer_gpu=slug in gpu_slugs, force_cpu=bool(gpu_slugs) and slug not in gpu_slugs)  # SHAM_SECRETS_FALLBACK (2026-10-15); GPU only for the important ones (2026-10-26)

    # One-time breaker reset after a deliberate fix of the failure that tripped it (2026-10-15: the
    # first-cell HTTP 400 on Kaggle Secrets). Bump FIX_EPOCH only together with such a fix.
    if state.get("fix_epoch") != FIX_EPOCH:
        for _entry in state.setdefault("notebooks", {}).values():
            if isinstance(_entry, dict):
                _entry.update(blocked=False, quick_fails=0, counted_fail=False, idle_since=None)
        state["fix_epoch"] = FIX_EPOCH
        state.get("tpu_starts", {}).pop(QALAM_GPU, None)       # this week's two starts both died in the fixed crash before a step: they are given back
        print(f"إعادة ضبط قاطع الحماية مرة واحدة بعد الإصلاح: {FIX_EPOCH}")
    # NOVA1_SLOT (2026-10-21, owner-approved additive hook): Sham and Nova 1 share the Kaggle account (one Sham GPU session a week, Nova 1 the rest;
    # one finished Sham notebook held while Nova 1 runs). Inert unless training/nova1/kaggle/run_request.json enables it -- see nova1_slot.py.
    _nova_notes: list = []
    try:
        import nova1_slot
        watch, resume, _nova_notes = nova1_slot.coordinate(api, watch, resolved.get("refs", {}), gpu_slugs, state, live, resume, work)
    except Exception as _exc:
        print(f"Nova 1: تخطّي التنسيق ({type(_exc).__name__})")
    outside = 0
    try:                                                    # Nova 1's notebook shares the account (nova1_slot.py): while it runs it holds one of the five slots
        from nova1_slot import NOVA, RUNNING as _R, _status
        outside = 1 if NOVA not in watch and _status(api, NOVA) in _R else 0
    except Exception:
        pass
    # owner 2026-12-09: Sham Pro's own notebooks (sham-v2-tools-train, sham-v2-media-train) waited for days behind Sham 1's five because they sat last in the list. They take
    # the next free slots first (with the GPU tracks); Sham 1's notebooks keep the rest and restart as before. Both models are the top priority (owner's standing order).
    # 2027-01-02: Qalam's weekly GPU session waited behind every notebook that finished (all five slots refilled by priority ones) although 10 GPU hours are
    # Qalam's by the owner's order. It takes a free slot with the others; its two starts a week keep it from holding one the rest of the time.
    first = set(gpu_slugs) | {w for w in watch if "sham-v2" in w} | {SHAM_ONE, QALAM_GPU}
    # owner 2026-12-09: Sham Pro's self-evolution kernel (evolve-push.yml -> jonsnowjonsnow/sham-pro-evolve) waits for a free Kaggle slot (it polls every 5 min) but this watcher refilled every
    # freed slot at its next tick, so the kernel could starve. While an evolve-push run is waiting, the watcher leaves ONE slot free for it (and counts the kernel once it runs).
    evolve = "jonsnowjonsnow/sham-pro-evolve"
    cap = MAX_RUNNING
    try:
        from nova1_slot import RUNNING as _R2, _status as _st2
        if _st2(api, evolve) in _R2:
            outside += 1
        elif _evolve_push_waiting():
            cap = MAX_RUNNING - 1
            print("شام برو: دورة التفكيك تنتظر مكانًا في كاكل — يُترك مكان واحد حرًا لها")
    except Exception as _exc2:
        print(f"حجز مكان لدورة التفكيك: تخطّي ({type(_exc2).__name__})")
    def create(slug):
        """First push of a notebook that lives only in this repository (kernel-metadata.json + the .ipynb): Kaggle makes it on the account and starts the first run."""
        if not live:
            return "dry-run"
        src = EXTRA_KERNELS[slug]
        if is_weekly(slug) and tpu_week_full(state, slug):
            return f"held: {TPU_STARTS_PER_WEEK} accelerator sessions already this quota week"
        out = api.kernels_push(str(src))
        if is_weekly(slug) and not (getattr(out, "error", None) or (out.get("error") if isinstance(out, dict) else None)):
            tpu_started(state, slug)
        err = getattr(out, "error", None) or (out.get("error") if isinstance(out, dict) else None)
        return f"failed: {str(err)[:160]}" if err else "pushed (new notebook)"

    def snapshot(slug):
        """The last lines of the finished session's own text log (read-only; token-looking strings masked), taken before the push replaces it."""
        if not live or cpu_hold(slug, state.get("accelerator") or {}):
            return ""
        import tempfile
        from sham_kernel_log import _kaggle, mask, tail_of_log
        owner = os.environ.get("KAGGLE_USERNAME", "") or slug.split("/")[0]
        name = slug.split("/")[-1]
        with tempfile.TemporaryDirectory() as ld:
            _kaggle(["kernels", "output", f"{owner}/{name}", "-p", ld, "--file-pattern", r".*\.log$"], timeout=120)
            logs = sorted(Path(ld).rglob("*.log"))
            return tail_of_log(logs[0].read_text(encoding="utf-8", errors="replace"), SNAPSHOT_LINES) if logs else mask("(no .log file in the finished session's output)")

    notes = run(watch, api, state, resume, first=first, outside_running=outside, max_running=cap, create=create, creatable=set(EXTRA_KERNELS), snapshot=snapshot)
    notes = _nova_notes + notes
    changed = json.dumps(state, ensure_ascii=False, sort_keys=True) != loaded
    if live and files and not changed:
        print("حالة المراقب لم تتغير — لا نسخة جديدة من sham-keeper-state (كل نسخة طلب إضافي على كاكل)")
    if (live and changed) or not files:
        up = work / "upload"
        up.mkdir(exist_ok=True)
        (up / STATE_FILE).write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        for old in (root.rglob("accelerator_state.json") if root else []):
            (up / old.name).write_bytes(old.read_bytes())          # the keeper notebook's own file in the same dataset stays
        publish_dataset(up, STATE_DATASET, "restarter state", strict=False)   # bookkeeping: a rejected state upload must not abort the push cycle it records
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        Path(summary).write_text("## مراقب إعادة التشغيل\n" + "\n".join(f"- {n}" for n in notes) + "\n", encoding="utf-8")
    return 0


def _self_test() -> None:
    class Status:
        def __init__(self, name): self.status = type("S", (), {"name": name})()

    class Api:
        def __init__(self, names): self.names = names
        def kernels_status(self, slug): return Status(self.names[slug])

    t0 = 1_800_000_000.0
    st: dict = {}
    pushed = []
    def resume(slug, accel):
        accel.setdefault(slug, {})["x"] = 1
        pushed.append(slug)
        return "pushed"
    api = Api({"a/b": "COMPLETE"})
    # first sight: a grace period, no push
    run(["a/b"], api, st, resume, now=t0, log=lambda *_: None, grace_s=15 * 60)
    assert not pushed
    run(["a/b"], api, st, resume, now=t0 + 10 * 60, log=lambda *_: None, grace_s=15 * 60)
    assert not pushed                                                  # still inside the grace
    run(["a/b"], api, st, resume, now=t0 + 40 * 60, log=lambda *_: None, grace_s=15 * 60)
    assert pushed == ["a/b"]                                           # grace over: pushed
    assert all("a/b" not in k for k in st["accelerator"]) and len(st["accelerator"]) == 1   # keys are hashed
    # a notebook of ours that is not on the account yet (sham-one): created once, not skipped, and never twice within 6 h
    class Missing:
        def kernels_status(self, slug): raise ValueError("no such kernel")
    made = []
    def create(slug):
        made.append(slug)
        return "pushed (new notebook)"
    st3: dict = {}
    run(["x/new"], Missing(), st3, resume, now=t0, log=lambda *_: None, create=create, creatable={"x/new"})
    assert made == ["x/new"]
    run(["x/new"], Missing(), st3, resume, now=t0 + 3600, log=lambda *_: None, create=create, creatable={"x/new"})
    assert made == ["x/new"]                                           # not again inside 6 h
    run(["x/other"], Missing(), {}, resume, now=t0, log=lambda *_: None, create=create, creatable={"x/new"})
    assert made == ["x/new"]                                           # an unreadable notebook that is not ours to create is skipped as before
    # running: nothing
    api.names["a/b"] = "RUNNING"
    run(["a/b"], api, st, resume, now=t0 + 50 * 60, log=lambda *_: None, grace_s=15 * 60)
    assert pushed == ["a/b"]
    # two quick failures after pushes -> blocked, no third push
    st2: dict = {}
    pushed.clear()
    api2 = Api({"c/d": "COMPLETE"})
    now = t0
    run(["c/d"], api2, st2, resume, now=now, log=lambda *_: None, grace_s=15 * 60)
    now += 40 * 60
    run(["c/d"], api2, st2, resume, now=now, log=lambda *_: None, grace_s=15 * 60)
    assert len(pushed) == 1
    api2.names["c/d"] = "ERROR"
    now += 20 * 60
    run(["c/d"], api2, st2, resume, now=now, log=lambda *_: None, grace_s=15 * 60)      # first quick failure counted, grace starts
    now += 40 * 60
    run(["c/d"], api2, st2, resume, now=now, log=lambda *_: None, grace_s=15 * 60)
    assert len(pushed) == 2
    now += 20 * 60
    notes = run(["c/d"], api2, st2, resume, now=now, log=lambda *_: None, grace_s=15 * 60)   # second quick failure -> breaker
    now += 60 * 60
    notes += run(["c/d"], api2, st2, resume, now=now, log=lambda *_: None, grace_s=15 * 60)
    assert len(pushed) == 2 and any("توقّف المراقب" in n for n in notes), (pushed, notes)
    assert "c/d" not in json.dumps(st2)                                # no real name in the saved state
    # the finished session's log is read (and printed) before the push replaces it; a failing reader never stops the push
    seen: list = []
    pushed.clear()
    run(["g/h"], Api({"g/h": "COMPLETE"}), {}, resume, now=t0, log=seen.append, grace_s=0, snapshot=lambda slug: "round: no-change -- the composed copy is not BETTER")
    assert pushed == ["g/h"] and any("no-change" in m for m in seen), (pushed, seen)
    def bad_snapshot(slug): raise OSError("x")
    pushed.clear()
    run(["g/h"], Api({"g/h": "COMPLETE"}), {}, resume, now=t0, log=lambda *_: None, grace_s=0, snapshot=bad_snapshot)
    assert pushed == ["g/h"]
    # grace 0 (the default): a stopped notebook is pushed on its first sighting
    st3: dict = {}
    pushed.clear()
    run(["e/f"], Api({"e/f": "COMPLETE"}), st3, resume, now=t0, log=lambda *_: None, grace_s=0)
    assert pushed == ["e/f"]
    assert decide("RUNNING", {}, t0, 0) == "skip"
    # Kaggle runs at most 5 notebooks at once: six stopped notebooks -> five pushed (the important ones first), the sixth waits for a free slot
    six = [f"n/{c}" for c in "abcdef"]
    st6: dict = {}
    pushed.clear()
    api6 = Api({k: "COMPLETE" for k in six})
    notes6 = run(six, api6, st6, resume, now=t0, log=lambda *_: None, grace_s=0, first={"n/f"})
    assert len(pushed) == 5 and pushed[0] == "n/f" and "n/e" not in pushed and any("الحد 5" in n for n in notes6), (pushed, notes6)
    # already running ones count: 4 running + 2 stopped -> only one push
    pushed.clear()
    api7 = Api({**{k: "RUNNING" for k in six[:4]}, six[4]: "COMPLETE", six[5]: "COMPLETE"})
    run(six, api7, {}, resume, now=t0, log=lambda *_: None, grace_s=0)
    assert len(pushed) == 1, pushed
    pushed.clear()                                                  # one outside notebook (Nova 1) running: it takes a slot, so only four Sham pushes
    run(six, Api({k: "COMPLETE" for k in six}), {}, resume, now=t0, log=lambda *_: None, grace_s=0, outside_running=1)
    assert len(pushed) == 4, pushed
    # a 429 from Kaggle: no further push in this run, and none until the back-off is over (30 min, then doubling); a success clears it
    def refused(slug, accel):
        pushed.append(slug)
        return 'failed: HTTPError: HTTP 429: {"error":{"code":429,"status":"RESOURCE_EXHAUSTED"}}'
    pushed.clear()
    st8: dict = {}
    run(["p/a", "p/b"], Api({"p/a": "COMPLETE", "p/b": "COMPLETE"}), st8, refused, now=t0, log=lambda *_: None, grace_s=0)
    assert pushed == ["p/a"] and st8["kaggle_429_until"] == t0 + 1800, (pushed, st8)
    run(["p/a"], Api({"p/a": "COMPLETE"}), st8, refused, now=t0 + 600, log=lambda *_: None, grace_s=0)
    assert pushed == ["p/a"]                                                   # inside the back-off: nothing
    run(["p/a"], Api({"p/a": "COMPLETE"}), st8, refused, now=t0 + 1900, log=lambda *_: None, grace_s=0)
    assert pushed == ["p/a", "p/a"] and st8["kaggle_429_until"] == t0 + 1900 + 3600   # second refusal: 1 h
    run(["p/a"], Api({"p/a": "COMPLETE"}), st8, resume, now=t0 + 9000, log=lambda *_: None, grace_s=0)
    assert pushed[-1] == "p/a" and "kaggle_429_until" not in st8 and "kaggle_429_strikes" not in st8
    # a repo notebook is "pulled" from the repository, never from Kaggle
    import tempfile
    class NoPull:
        def kernels_pull(self, *a, **k): raise AssertionError("Kaggle pull called")
    for slug, src in EXTRA_KERNELS.items():
        with tempfile.TemporaryDirectory() as d:
            _RepoMetaApi(NoPull(), src).kernels_pull(slug, d, metadata=True)
            meta = json.loads((Path(d) / "kernel-metadata.json").read_text(encoding="utf-8"))
            assert meta["id"] == slug and (Path(d) / meta["code_file"]).stat().st_size > 0, slug
    # five CPU/GPU sessions running do not hold the TPU notebook back (Kaggle limits each accelerator on its own); a second TPU session waits
    class _St:
        def __init__(self, n): self.status = type("S", (), {"name": n})()
    class _Five:
        def __init__(self, tpu="missing"): self.tpu = tpu
        def kernels_status(self, slug):
            if slug == "jonsnowjonsnow/qalam-tpu":
                if self.tpu == "missing":
                    raise ValueError("not found")
                return _St(self.tpu)
            return _St("RUNNING")
    _cpu = ["a/1", "a/2", "a/3", "a/4", "a/5"]
    _made: list = []
    run(_cpu + ["jonsnowjonsnow/qalam-tpu"], _Five(), {}, lambda s, a: "pushed", log=lambda *_: None, create=lambda s: (_made.append(s), "pushed (new notebook)")[1],
        creatable={"jonsnowjonsnow/qalam-tpu"})
    assert _made == ["jonsnowjonsnow/qalam-tpu"], _made
    _pushed: list = []
    run(_cpu[:3] + ["jonsnowjonsnow/qalam-tpu"], _Five("RUNNING"), {}, lambda s, a: (_pushed.append(s), "pushed")[1], log=lambda *_: None)
    assert _pushed == [], _pushed
    # the TPU notebook is pushed as it is, at most twice per quota week (Saturday 00:00 UTC)
    import datetime as _dt
    assert is_tpu("jonsnowjonsnow/qalam-tpu") and not is_tpu(SHAM_ONE) and not is_tpu("jonsnowjonsnow/qalam-image-codec")
    _st: dict = {}
    _sat = _dt.datetime(2027, 1, 2, 0, 0, tzinfo=_dt.timezone.utc)
    tpu_started(_st, "x", _sat - _dt.timedelta(hours=1))
    assert not tpu_week_full(_st, "x", _sat - _dt.timedelta(minutes=30))
    tpu_started(_st, "x", _sat - _dt.timedelta(minutes=20))
    assert tpu_week_full(_st, "x", _sat - _dt.timedelta(minutes=10))
    assert not tpu_week_full(_st, "x", _sat + _dt.timedelta(hours=1))       # a new quota week
    assert GPU_FIRST == (SHAM_ONE,), GPU_FIRST                     # only Sham 1 asks for the weekly GPU outright
    assert SHAM_ONE not in PAUSED and SHAM_PRO_TOOLS in PAUSED      # Sham 1 is always watched; the 1.7B Sham Pro notebooks are not restarted
    # the 4B tools stage takes the GPU only after Sham 1 got it
    acc: dict = {}
    assert wants_gpu(SHAM_ONE, acc) and not wants_gpu(SHAM_PRO_4B_TOOLS, acc)                      # Sham 1 has not been pushed yet: the tools stage waits
    acc[_key(SHAM_ONE)] = {"gpu_fallback_since": 1.0}
    assert not wants_gpu(SHAM_PRO_4B_TOOLS, acc)                                                        # Sham 1 is on CPU for lack of quota: the tools stage stays off the GPU
    assert not cpu_hold(SHAM_PRO_4B_TOOLS, acc) and not cpu_hold(SHAM_ONE, acc)                        # ... and trains on the CPU meanwhile (float32, owner's «use CPU»)
    acc[_key(SHAM_ONE)] = {"gpu_machine_shape": "NvidiaTeslaT4"}
    assert wants_gpu(SHAM_PRO_4B_TOOLS, acc) and not wants_gpu("x/other", acc)                        # Sham 1 got the GPU: the tools stage may ask too
    assert not cpu_hold(SHAM_PRO_4B_TOOLS, acc) and not cpu_hold("x/other", acc)                       # ... and is pushed again
    assert SHAM_PRO_4B_TOOLS in EXTRA_KERNELS and SHAM_PRO_4B_TOOLS not in PAUSED
    # a GPU request still QUEUED after QUEUED_GPU_MAX_MIN minutes is pushed again on the CPU (once), never inside the limit
    q_pushed: list = []
    def q_resume(slug, accel_state):
        q_pushed.append((slug, bool((accel_state.get(_key(slug)) or {}).get("gpu_fallback_since"))))
        return "pushed"
    qt0 = 1_800_000_000.0
    qst: dict = {"notebooks": {_key(SHAM_ONE): {"last_push": qt0}}, "accelerator": {_key(SHAM_ONE): {"gpu_machine_shape": "NvidiaTeslaT4"}}}
    class QApi:
        def kernels_status(self, slug):
            class S: status = "KernelWorkerStatus.QUEUED"
            return S()
    run([SHAM_ONE], QApi(), qst, q_resume, now=qt0 + (QUEUED_GPU_MAX_MIN - 5) * 60, log=lambda *_: None, grace_s=0)
    assert q_pushed == [], q_pushed                                                                      # still inside the wait
    run([SHAM_ONE], QApi(), qst, q_resume, now=qt0 + (QUEUED_GPU_MAX_MIN + 5) * 60, log=lambda *_: None, grace_s=0)
    assert q_pushed == [(SHAM_ONE, True)], q_pushed                                                      # too long: pushed with the GPU fallback set (CPU)
    # an EMPTY saved state (no last_push at all): the first sight starts the clock, and the push comes QUEUED_GPU_MAX_MIN later
    q_pushed.clear()
    est: dict = {"notebooks": {}, "accelerator": {_key(SHAM_ONE): {"gpu_machine_shape": "NvidiaTeslaT4"}}}
    run([SHAM_ONE], QApi(), est, q_resume, now=qt0, log=lambda *_: None, grace_s=0)
    run([SHAM_ONE], QApi(), est, q_resume, now=qt0 + (QUEUED_GPU_MAX_MIN - 5) * 60, log=lambda *_: None, grace_s=0)
    assert q_pushed == [], q_pushed
    run([SHAM_ONE], QApi(), est, q_resume, now=qt0 + (QUEUED_GPU_MAX_MIN + 5) * 60, log=lambda *_: None, grace_s=0)
    assert q_pushed == [(SHAM_ONE, True)], q_pushed
    # 2026-12-26 (live): Kaggle keeps the queued session and the push answers still_running: the GPU-fallback mark is taken back (the next push and the tools stage keep the GPU), one try only
    q_pushed.clear()
    def q_kept(slug, accel_state):
        q_pushed.append(slug)
        return "still_running"
    kst: dict = {"notebooks": {_key(SHAM_ONE): {"last_push": qt0}}, "accelerator": {_key(SHAM_ONE): {"gpu_machine_shape": "NvidiaTeslaT4"}}}
    run([SHAM_ONE], QApi(), kst, q_kept, now=qt0 + (QUEUED_GPU_MAX_MIN + 5) * 60, log=lambda *_: None, grace_s=0)
    assert q_pushed == [SHAM_ONE] and not kst["accelerator"][_key(SHAM_ONE)].get("gpu_fallback_since"), kst
    assert wants_gpu(SHAM_PRO_4B_TOOLS, kst["accelerator"])                                             # the tools stage is not held for a fallback that never happened
    run([SHAM_ONE], QApi(), kst, q_kept, now=qt0 + (QUEUED_GPU_MAX_MIN + 20) * 60, log=lambda *_: None, grace_s=0)
    assert q_pushed == [SHAM_ONE], q_pushed                                                              # not tried again for the same queued session
    print("sham_restarter self-test OK")


if __name__ == "__main__":
    # the self-test runs only on request (or when there is nothing at all to watch): EXTRA_KERNELS (sham-one, the Sham Pro stages) are watched by name, with the secret and the tracks both empty
    if "--selftest" in sys.argv or not (os.environ.get("SHAM_RESTART_KERNELS") or os.environ.get("SHAM_RESTART_TRACKS") or EXTRA_KERNELS):
        _self_test()
        sys.exit(0)
    sys.exit(main())
