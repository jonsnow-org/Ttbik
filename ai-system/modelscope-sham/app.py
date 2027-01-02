"""
Sham on the ModelScope Studio (free CPU box: 2 vCPU / 16 GB / always on) — hosting and a worker for Sham's own jobs.

What it does
  * serves the trained Sham (text now; the same load path as ai-system/colab/sham_small/serve.py) through Gradio's own API, the
    mechanism this Studio's platform proxy already speaks (gradio 6.17.3):  /gradio_api/call/generate_text , /gradio_api/call/status
  * keeps itself current: every REFRESH_SECONDS it asks the ModelScope hub for the newest published checkpoint and hot-swaps it
  * reads media too (understand_media: picture / sound / video → answer; optional `teach` keeps the pair for guarded self-learning) and
    writes short videos (generate_media kind=video); media calls answer {"type": "busy"} instead of queueing behind a slow one
  * never crashes on a missing model or token: it says what it is waiting for in `status` and retries

Where the model comes from (no github.com here — ModelScope's network cannot reach it):
  a GitHub job (sham-modelscope.yml) copies Kaggle's `sham-merged-checkpoint` into the ModelScope model repo SHAM_MS_MODEL and pushes
  this folder into the Studio's git repo. The Studio only ever talks to modelscope.cn.

Settings (Studio settings → environment variables — set once by the owner, never in code):
  MODELSCOPE_API_TOKEN   the account token, needed because the model repo is private

Nothing here answers by rule: every reply is the trained model's own generation.
"""
import contextlib
import json
import os
import hmac
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
import uuid
from pathlib import Path
from fastapi import Request

os.environ["no_proxy"] = "127.0.0.1,localhost"          # Gradio's localhost self-check (same fix as the previous app in this Studio)
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "sham_small"))
sys.path.insert(0, str(HERE))
import codesign

MODEL_ID = os.environ.get("SHAM_MS_MODEL", "novaai2026/sham-merged")
os.environ.setdefault("SHAM_SELF_LEARN_DIR", str(HERE / "_selflearn"))      # experiences from understand_media wait here (self_learn.py)
# Owner's order 2026-11-08: no reply-length limit; Sham decides how long the answer is from the task, and only its context window (max_seq_len) bounds it.
# SHAM_LIMITS=closed brings the old small caps back; each cap can also be set alone.
_OPEN = os.environ.get("SHAM_LIMITS", "open").strip().lower() != "closed"
_V2 = "sham-v2" in MODEL_ID.lower()      # the new (Qwen3) body can write real answers: measured 2026-10-28, a code answer was cut mid-line at the 96-token default below
MAX_NEW_TOKENS = int(os.environ.get("SHAM_MAX_NEW_TOKENS", ("4096" if _OPEN else "768") if _V2 else ("2000" if _OPEN else "200")))
REFRESH_SECONDS = int(os.environ.get("SHAM_REFRESH_SECONDS", 1200))
STATE = {"phase": "starting", "detail": "", "step": 0, "revision": "", "loaded_at": 0, "error": ""}   # status() also names "model" (MODEL_ID): the bot only sends Sham v2 traffic to an overflow Studio that reports sham-v2
_LOCK = threading.Lock()


def _free_mb() -> int:
    try:
        with open("/proc/meminfo", encoding="ascii") as f:
            return next(int(line.split()[1]) // 1024 for line in f if line.startswith("MemAvailable:"))
    except (OSError, StopIteration, ValueError):
        return 0


def _agent_slots() -> int:
    """How many agents decode together. SHAM_EXTRA_SLOTS decides; else it follows the free memory: a 4B body is budgeted 650 MB per agent
    (keeping 3 GB spare: with 2 GB spare the Studio's process died on the first two chats at once, live 2026-12-26), Sham 1 is small."""
    fixed = os.environ.get("SHAM_EXTRA_SLOTS", "").strip()
    if fixed:
        return max(0, int(fixed))
    free = _free_mb()
    return max(0, min(4, (free - 3000) // 650)) if _V2 else 4


def _build_extra_chat_models() -> list:
    """The agents' slots: sequences of ONE shared llama.cpp context over the SAME mapped weights (sham_batch.py), so that agents working together are decoded in
    one batch on this server (owner's rule: a multi-agent system, never a request queue). The primary context keeps serving pictures, sound and the heads."""
    import copy
    import dataclasses
    import serve
    import sham_gguf
    primary = serve._state["model"]
    fm0 = sham_gguf.cached_fast(primary)
    if fm0 is None:
        return None            # not built yet: the pool asks again at a later chat
    n = _agent_slots()
    if n <= 0:
        print(f"sham_slots: no agent slots ({_free_mb()} MB free)", flush=True)
        return []
    from sham_batch import BatchEngine
    ctx = int(os.environ.get("SHAM_EXTRA_CTX", "8192" if _V2 else "2048"))
    ctx = min(ctx, int(getattr(primary.cfg, "max_seq_len", ctx) or ctx))
    engine = BatchEngine(fm0.path, slots=n, ctx_per_slot=ctx, threads=os.cpu_count() or 4, park_dir=os.environ.get("SHAM_PARK_DIR", str(HERE / "_parked")),
                         cells=int(os.environ.get("SHAM_AGENT_CELLS", "0") or 0) or max(ctx, n * min(ctx, 2048)))
    out = []
    for i in range(n):
        fm = engine.slot(i)
        alias = copy.copy(primary)       # a new object over the same tensors: the fast copy is found by object id
        alias.__dict__["batch_slot"] = fm
        if dataclasses.is_dataclass(getattr(primary, "cfg", None)):
            alias.__dict__["cfg"] = dataclasses.replace(primary.cfg, max_seq_len=ctx)       # prompts are trimmed to what an agent's slot holds
        sham_gguf._FAST[(id(alias), "prebuilt")] = fm
        sham_gguf.KIND[id(alias)] = sham_gguf.KIND.get(id(primary), "gguf")
        out.append(alias)
    print(f"sham_slots: {len(out)} agent slot(s) in one shared context ({ctx} tokens each, {_free_mb()} MB free after)", flush=True)
    return out


def _primary_model():
    import serve
    return serve._state["model"]


from sham_slots import SlotPool  # noqa: E402
from sham_plain import plain_turns  # noqa: E402  (after _LOCK: the pool shares it)
_SLOTS = SlotPool(_primary_model, _LOCK, _build_extra_chat_models, lambda: _busy_wait())
try:        # Sham's own parent / child agents (sham_computer.run_children) write on these slots
    import sham_computer as _sham_computer
    _sham_computer.AGENT_SLOTS = _SLOTS.take
except Exception as _exc:  # noqa: BLE001 - without it the children run one after another
    print(f"sham_slots: agents have no slots ({type(_exc).__name__})", flush=True)
HOT = HERE / "_hot"            # signed code synced from the model repo (studio_code/): new code reaches the Studio without a Redeploy click
_PROC = {"p": None, "sig": ""}


# The CENTRAL KNOWLEDGE BANK (sham_bank.py): what the crawlers and notebooks collected, compressed and indexed, published by .github/workflows/sham-bank.yml to the private ModelScope repo
# SHAM_BANK_REPO. The v1 Studio holds it (the v2 Studio's RAM belongs to the 4B model (Qwen3-4B-Instruct-2507); SHAM_BANK=1 turns it on there) and answers `bank_search` for BOTH Shams and Nova.
BANK_ID = os.environ.get("SHAM_BANK_REPO", "novaai2026/sham-bank")
BANK_MAX_BYTES = int(os.environ.get("SHAM_BANK_MAX_MB", "1200")) * 2**20
_BANK = {"bank": None, "sha": "", "error": "", "checked": 0}


def _bank_enabled() -> bool:
    if os.environ.get("SHAM_BANK_LOCAL_DIR", "").strip():        # the host staged the bank from the repository release: no ModelScope needed
        return True
    if os.environ.get("SHAM_LIGHTNING_LOCAL_ONLY", "").strip() == "1":
        return False
    return os.environ.get("SHAM_BANK", "0" if _V2 else "1").strip().lower() not in ("0", "off", "false", "no")


def _bank_refresh() -> None:
    """Fetch the bank when its manifest changed (a small file read first), then open it (memory-mapped: little RAM). Never raises: the Studio must not depend on the bank."""
    if not _bank_enabled():
        return
    local = os.environ.get("SHAM_BANK_LOCAL_DIR", "").strip()
    if local:
        try:
            m = json.loads((Path(local) / "bank_manifest.json").read_text(encoding="utf-8"))
            if m.get("sha") != _BANK["sha"]:
                _hot_path()
                import sham_bank
                bank = sham_bank.Bank(local)
                _BANK.update(bank=bank, sha=m["sha"], error="", checked=int(time.time()))
                _say(f"knowledge bank loaded (local): {len(bank):,} passages ({m.get('built', '')})")
        except Exception as exc:  # noqa: BLE001
            _BANK["error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
        return
    try:
        os.environ["TQDM_DISABLE"] = "1"
        from modelscope.hub.api import HubApi
        from modelscope.hub.file_download import model_file_download
        from modelscope import snapshot_download
        token = next((v for v in (os.environ.get("MODELSCOPE_TOKEN", "").strip(), os.environ.get("MODELSCOPE_API_TOKEN", "").strip()) if v), "")
        if token:
            HubApi().login(token)
        cache = HERE / "_bank_cache"
        manifest = json.loads(Path(model_file_download(BANK_ID, "bank_manifest.json", cache_dir=str(cache))).read_text(encoding="utf-8"))
        _BANK["checked"] = int(time.time())
        if manifest.get("sha") == _BANK["sha"]:
            return
        if int(manifest.get("bytes", 0)) > BANK_MAX_BYTES:
            _BANK["error"] = f"bank too large for this Studio ({int(manifest.get('bytes', 0)) >> 20} MB > {BANK_MAX_BYTES >> 20} MB)"
            return
        path = snapshot_download(BANK_ID, cache_dir=str(cache))
        _hot_path()
        import sham_bank
        bank = sham_bank.Bank(path)
        _BANK.update(bank=bank, sha=manifest["sha"], error="")
        _say(f"knowledge bank loaded: {len(bank):,} passages ({manifest.get('built', '')})")
    except Exception as exc:  # noqa: BLE001
        _BANK["error"] = f"{type(exc).__name__}: {str(exc)[:160]}"


def _hot_path() -> None:
    """sham_bank / sham_kb / sham_encoder_np live in sham_small/ next to the deployed code; make sure that folder is importable."""
    for cand in (HERE / "sham_small", HOT / "sham_small"):
        if cand.exists() and str(cand) not in sys.path:
            sys.path.append(str(cand))


def _bank_worker() -> None:
    time.sleep(90)                                       # let the model load first
    while True:
        _bank_refresh()
        time.sleep(600 if _BANK["bank"] is None else 1800)


def bank_search(query: str = "", k: float = 4) -> str:
    """Search the central knowledge bank (BM25 fused 80/20 with the small encoder). Read-only. -> JSON {ok, results:[{text, source, score, approx}], passages, sha}."""
    bank = _BANK["bank"]
    if bank is None:
        return json.dumps({"ok": False, "error": _BANK["error"] or "the knowledge bank is not loaded yet", "enabled": _bank_enabled()}, ensure_ascii=False)
    try:
        q = str(query or "").strip()
        if not q:
            return json.dumps({"ok": False, "error": "give a question or keywords"}, ensure_ascii=False)
        res = bank.search(q[:600], max(1, min(8, int(k or 4))))
        return json.dumps({"ok": True, "passages": len(bank), "sha": _BANK["sha"][:12], "results": res}, ensure_ascii=False)
    except Exception as exc:  # noqa: BLE001
        return json.dumps({"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}"}, ensure_ascii=False)


def _say(msg: str) -> None:
    """One clear line per phase in the run log (the download progress bars are switched off: they filled the 10,000-line log by themselves)."""
    try:
        mem = {l.split(":")[0]: int(l.split()[1]) // 1024 for l in open("/proc/meminfo") if l.split(":")[0] in ("MemTotal", "MemAvailable")}
        extra = f" | RAM free {mem.get('MemAvailable', 0)} of {mem.get('MemTotal', 0)} MB"
    except Exception:
        extra = ""
    print(f"[sham] {time.strftime('%H:%M:%S')} {msg}{extra}", flush=True)


def _token() -> str:
    return os.environ.get("MODELSCOPE_API_TOKEN") or os.environ.get("MODELSCOPE_TOKEN") or ""


def _download() -> Path:
    # Lightning recovery path: use the exact, pre-staged Sham Pro assets from Kaggle.
    # This branch is explicit and fail-closed; it never calls ModelScope or falls back to Sham 1.
    local_root = (os.environ.get("SHAM_LOCAL_MODEL_DIR") or "").strip()
    if local_root:
        local = Path(local_root).expanduser().resolve()
        required = ["final_merged.pt", "sham_small_tokenizer.json", "image_tokenizer.pt", "audio_tokenizer.pt"]
        if os.environ.get("SHAM_PRO_REQUIRE_FULL", "").strip() == "1":
            # Full Pro includes native video. Both files must belong to this exact v2 body/tokenizer pair.
            required.extend(("motion_tokenizer.pt", "motion_rows.pt"))
        missing = [name for name in required if not (local / name).is_file() or (local / name).stat().st_size == 0]
        if missing:
            raise RuntimeError("local Sham Pro asset set is incomplete: " + ", ".join(missing))
        _say(f"using explicit local Sham Pro asset directory {local}; ModelScope download disabled")
        return local

    if os.environ.get("SHAM_LIGHTNING_LOCAL_ONLY", "").strip() == "1":
        raise RuntimeError("SHAM_LIGHTNING_LOCAL_ONLY=1 but SHAM_LOCAL_MODEL_DIR is not configured; refusing all ModelScope downloads.")

    import contextlib
    cache = HERE / "_models"
    # The media bundle is ~2.16 GiB. Do not start a new multi-gigabyte snapshot
    # download on an almost-full 8 GiB Studio when a complete cached model can
    # keep serving; report the low-space condition instead of filling the disk.
    min_free = int(float(os.environ.get("SHAM_MIN_REFRESH_FREE_GIB", "2.6")) * (1024 ** 3))
    try:
        free = shutil.disk_usage(HERE).free
    except OSError:
        free = min_free
    if free < min_free:
        cached = sorted(cache.rglob("final_merged.pt"), key=lambda p: p.stat().st_mtime, reverse=True) if cache.exists() else []
        for ckpt in cached:
            if (ckpt.parent / "sham_small_tokenizer.json").is_file():
                _say(f"disk low ({free / 2**30:.2f} GiB free): keeping cached model; skipped snapshot refresh")
                return ckpt.parent
        _say(f"disk low ({free / 2**30:.2f} GiB free) but no complete cached model; first download may fail")
    os.environ["TQDM_DISABLE"] = "1"                         # no progress bars in the log
    from modelscope import snapshot_download
    from modelscope.hub.api import HubApi
    # Both secrets hold the same account token, but a Studio can also carry a platform-injected MODELSCOPE_API_TOKEN: try each distinct candidate until the private repo opens.
    cands = []
    for name in ("MODELSCOPE_TOKEN", "MODELSCOPE_API_TOKEN"):
        v = os.environ.get(name, "").strip()
        if v and v not in [c[1] for c in cands]:
            cands.append((name, v))
    _say("tokens: " + (", ".join(f"{n} (length {len(v)})" for n, v in cands) or "none") + f"; model id {MODEL_ID}")     # names and lengths only, never a value
    path = None
    last_exc = None
    for name, tok in (cands or [("none", "")]):
        try:
            if tok:
                HubApi().login(tok)
            _say(f"downloading {MODEL_ID} (with {name})")
            with open(os.devnull, "w") as quiet, contextlib.redirect_stderr(quiet):       # bars that ignore TQDM_DISABLE write to stderr
                path = Path(snapshot_download(MODEL_ID, cache_dir=str(cache)))
            break
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            _say(f"download with {name} failed: {type(exc).__name__}: {str(exc)[:100]}")
    if path is None:
        raise last_exc if last_exc else RuntimeError("no model path")
    _say("download finished")
    return path


def _load(model_dir: Path) -> None:
    import serve
    ckpt = next(iter(sorted(model_dir.rglob("final_merged.pt"))), None) or next(iter(sorted(model_dir.rglob("*.pt"))), None)
    tok = next(iter(sorted(model_dir.rglob("sham_small_tokenizer.json"))), None)
    if ckpt is None or tok is None:
        raise RuntimeError("المستودع لا يحوي نقطة الحفظ أو مقطّع النص بعد")
    if STATE["phase"] != "ready":
        STATE.update(phase="loading")                              # a hot swap of a newer checkpoint keeps serving the old one meanwhile
    _say(f"loading the model into memory ({ckpt.stat().st_size // 2**20} MB file)")
    head = None
    if _V2:
        # Sham 2 only: the published T-LDM head file also carries the identity LoRA (Sham Pro / «شام برو»). Missing head = the body
        # serves as it is (tldm stays off); this never falls back to Sham 1 and never rewrites an answer.
        try:
            import sham_tldm_serve as _tldm
            head = _tldm.download_head(_token())
        except Exception as exc:
            print(f"Sham 2 head not fetched ({type(exc).__name__}: {str(exc)[:120]})", flush=True)
    with _LOCK:
        serve.load_model(checkpoint_path=str(ckpt), tokenizer_path=str(tok))
        if _V2:
            try:
                import sham_tldm_serve as _tldm
                if os.environ.get("SHAM_IDENTITY_LORA", "1").strip().lower() in ("0", "off", "false", "no"):
                    ident = {"identity_lora": False, "identity_lora_why": "off (SHAM_IDENTITY_LORA=0)"}
                else:
                    ident = _tldm.apply_identity(serve._state["model"], head)
                    if ident.get("identity_lora") and os.environ.get("SHAM_IDENTITY_GATE", "1").strip().lower() not in ("0", "off", "false", "no"):
                        # 2026-11-24: merged into every projection the LoRA announced «شام برو» on ordinary turns and bent the donor's answers. Gated: the
                        # adapter is attached only for a turn that asks who / what the model is; every other turn runs the plain donor projections.
                        gated = _tldm.gate_identity(serve._state["model"])
                        _say(f"identity LoRA gated on {gated} projections (attached only when a turn asks who the model is)")
                    elif ident.get("identity_lora") and os.environ.get("SHAM_MERGE_IDENTITY", "1").strip().lower() not in ("0", "off", "false", "no"):
                        merged = _tldm.merge_identity(serve._state["model"])      # same answers, two fewer matmuls per projection per token
                        _say(f"identity LoRA merged into {merged} projections (faster, same function)" if merged else "identity LoRA kept unmerged (not an fp32 body)")
            except Exception as exc:
                ident = {"identity_lora": False, "identity_lora_why": f"{type(exc).__name__}: {str(exc)[:120]}"}
            STATE["identity_lora"] = bool(ident.get("identity_lora"))
            _say("identity LoRA (Sham Pro) applied to the body for every chat" if ident.get("identity_lora")
                 else f"identity LoRA not applied: {ident.get('identity_lora_why') or 'no head'}")
            if os.environ.get("SHAM_PRO_REQUIRE_FULL", "").strip() == "1":
                tldm_state = _tldm.status_fields()
                if not ident.get("identity_lora") or not tldm_state.get("tldm") or not tldm_state.get("tldm_head"):
                    raise RuntimeError(
                        "Full Sham Pro serving refused: required sham2_heads.pt identity_lora/T-LDM head "
                        "is missing or failed to load. No Sham 1 fallback is permitted."
                    )
    if _V2:
        model = serve._state.get("model")
        cfg = getattr(model, "cfg", None)
        resize = getattr(model, "resize_max_seq_len", None)
        if cfg is not None and callable(resize):
            current = int(getattr(cfg, "max_seq_len", 2048))
            try:
                requested = int(os.environ.get("SHAM_MAX_SEQ_LEN", "16384"))
            except (TypeError, ValueError):
                requested = current
            target = min(32768, max(current, requested))   # Qwen3-4B's own native window is 32768; the old hard stop at 8192 was ours
            if target > current:
                resize(target)
                _say(f"extended Qwen3 context from {current} to {target} tokens (RoPE; weights unchanged)")
    _prebuilt = None
    _gg = os.environ.get("SHAM_BODY_GGUF", "").strip() if _V2 else ""
    if _gg and Path(_gg).is_file():
        # Owner 2026-12-10 (a better donor on what Oracle offers): the body's llama.cpp file is built once on a big runner from this same Sham-class body and checked there against
        # PyTorch (scripts/transplant/build_body.py --gguf). Every reply decodes through it (sham_studio_chat._decoder / _roll_tokens), so the PyTorch body stays memory-mapped
        # bf16 (no fp32 copy of the weights; pages are read only for what still runs in PyTorch). Refused or unloadable = the fp32 body below, as before.
        try:
            from sham_gguf import attach_prebuilt
            with _LOCK:
                _prebuilt = attach_prebuilt(serve._state["model"], _gg)
            if _prebuilt is not None:
                from sham_gguf import fast_kind
                STATE["fast_decode"] = f"llama.cpp ({fast_kind(serve._state['model'])})"
                _say(f"body decodes through the prebuilt llama.cpp file {Path(_gg).name}")
        except Exception as exc:
            _say(f"prebuilt llama.cpp body not used ({type(exc).__name__}: {str(exc)[:120]}); PyTorch fp32 body")
            _prebuilt = None
    if _V2 and _prebuilt is None and os.environ.get("SHAM_INT8_BODY", "0").strip().lower() not in ("1", "on", "true", "yes"):
        # A bf16 body (the pristine Qwen3 bodies ship in bf16) has no fast matmul on the Oracle CPU: it must be fp32, like the body that served before.
        try:
            import torch
            with _LOCK:
                _bm = serve._state["model"]
                if next(_bm.parameters()).dtype == torch.bfloat16:
                    _bm.float()
                    _say("body converted from bf16 to fp32")
        except Exception as exc:
            _say(f"fp32 conversion failed: {type(exc).__name__}: {str(exc)[:120]}")
    if _V2 and os.environ.get("SHAM_INT8_BODY", "0").strip().lower() in ("1", "on", "true", "yes"):
        # owner-approved 2026-12-07: Sham Pro's 2B fp32 body read ~8 GB per token on the 2-CPU host (7-31 s replies) and filled the server's memory; dynamic INT8 for the projections.
        try:
            import sham_tldm_serve as _tldm_q
            with _LOCK:
                n_q = _tldm_q.quantize_body_int8(serve._state["model"])
            _say(f"body quantized to dynamic INT8 ({n_q} projections)")
            STATE["int8_body"] = n_q
        except Exception as exc:
            _say(f"INT8 body not applied ({type(exc).__name__}: {str(exc)[:120]}); fp32 body kept")
    if _V2:
        # What this machine really does with the body, written to the host log (nobody can see it otherwise): 64-token prefill and 4 single-token steps, the CPUs and the load around them.
        try:
            import time as _t
            import torch
            _m = _prebuilt or serve._state["model"]
            _ids = torch.randint(0, 1000, (1, 64))
            with _LOCK, torch.no_grad():
                _t0 = _t.time(); _out = _m(_ids); _pre = _t.time() - _t0
                _t0 = _t.time()
                for _ in range(4):
                    if _prebuilt is not None:          # the llama.cpp copy keeps its cache: one real decoding step each
                        _out = _m(_ids[:, :1], past_key_values=_out[2], use_cache=True)
                    else:
                        _m(_ids[:, :1])
                _dec = (_t.time() - _t0) / 4
                if _prebuilt is not None:
                    _prebuilt.llm.reset()
            _say(f"self-test ({'llama.cpp ' + str(STATE.get('fast_decode')) if _prebuilt is not None else 'PyTorch'}): 64-token prefill {_pre:.1f}s, one token {'with' if _prebuilt is not None else 'without'} cache {_dec:.2f}s | cpus {os.cpu_count()} threads {torch.get_num_threads()} load {os.getloadavg()[0]:.1f}")
        except Exception as exc:
            _say(f"self-test failed: {type(exc).__name__}: {str(exc)[:120]}")
        if _prebuilt is not None:
            try:
                with _LOCK:
                    _say(_tune_fast(_prebuilt, serve._state["text_tokenizer"]))
            except Exception as exc:
                _say(f"decode tuning failed: {type(exc).__name__}: {str(exc)[:160]}")
    # video: whether a motion tokenizer is loaded and whether Sham's own motion rows are trained for it (sham_motion_rows.py)
    STATE["video"] = {"motion_tokenizer": serve._state.get("motion_tokenizer") is not None,
                      **{k: v for k, v in (serve._state.get("motion_rows_status") or {}).items() if k in ("motion_rows", "motion_rows_metrics")}}
    if os.environ.get("SHAM_PRO_REQUIRE_FULL", "").strip() == "1":
        video = STATE["video"]
        if not video.get("motion_tokenizer") or video.get("motion_rows") != "trained":
            raise RuntimeError(
                "Full Sham Pro serving refused: native motion_tokenizer.pt and motion_rows.pt "
                "must load and match this exact checkpoint. No slide-show or untrained-motion fallback is allowed."
            )
    try:        # the agents' shared context is built HERE, with nobody waiting and its memory measured, never while a chat is being written
        _SLOTS.build_now()
    except Exception as exc:  # noqa: BLE001
        _say(f"agent slots not built at start: {type(exc).__name__}: {str(exc)[:120]}")
    STATE.update(phase="ready", detail=str(serve._state.get("source", "")), loaded_at=int(time.time()), error="",
                 context_tokens=int(getattr(getattr(serve._state.get("model"), "cfg", None), "max_seq_len", 0)))
    _say("ready: the model is loaded")
    # Sham v2 (4B) builds its llama.cpp copy only when SHAM_GGUF_V2=1: on this 2-CPU Studio the export competes with the replies for minutes (owner's "مرحبا" went to the background leg right
    # after the first GGUF-enabled deploy, 2026-11-09), so it stays off until it is measured on the live Studio. Sham v1 keeps its copy as before.
    # 2026-11-24: Sham Pro (v2) builds it too, by default: live probe run 45475040881 measured its PyTorch body at ~3 tokens/s (a code answer took 41-58 s). With the identity
    # adapter GATED (not merged) the body's plain projections are exactly the donor, so the q8_0 copy is that donor; an identity turn decodes in PyTorch with its adapter.
    _v2_fast = os.environ.get("SHAM_GGUF_V2", "1") == "1" and (not STATE.get("identity_lora") or bool(getattr(serve._state.get("model"), "_identity_gate", None)))
    if _prebuilt is None and os.environ.get("SHAM_GGUF", "1").strip().lower() not in ("0", "off", "false", "no") and (not _V2 or _v2_fast):      # both Shams decode through a llama.cpp copy (several times faster); built in the background, the first reply never waits for it; skipped when disk / memory are short
        def _prepare_fast():
            try:
                try:
                    os.nice(10)                    # the export yields the CPU to the replies (this thread only matters on Linux; harmless elsewhere)
                except Exception:
                    pass
                from sham_gguf import fast_model, plain_view
                # Sham v1 (a ~100M model) decodes through the 8-bit copy by default: the 4-bit copy (q4_k_m) agreed with PyTorch on only 4 of 6 test prompts in the live Studio log (2026-11-15) and costs ~3% loss;
                # q8_0 costs ~0.3% and must agree on 6/6, otherwise PyTorch itself decodes. SHAM_GGUF_KIND=q4_k_m brings the old format back.
                body = serve._state["model"]
                # 2026-11-25: the export reads a plain VIEW of the body (same tensors, its own module tree), taken under _LOCK while no turn has the identity adapter attached.
                # Before, the body was frozen for the whole export and an identity question asked meanwhile got the donor's answer (deploy smoke run 45491658168: «أنا مساعد ذكاء اصطناعي»).
                with _LOCK:
                    view = plain_view(body)
                STATE["fast_decode"] = "building"
                # 2026-11-25 (owner-approved): Sham Pro (v2, 2.09B on 2 vCPUs) decodes through q4_k_m (~1.5-2x the q8_0 speed, ~2.7% loss; identity turns still decode in
                # PyTorch with the adapter). On the ~10 GB Studio the f16 + q4_k_m pair did not fit, so sham_gguf now writes Q8_0 first and requantises it (no f16 file);
                # a q4_k_m copy that disagrees with PyTorch falls back to q8_0. Sham v1 keeps q8_0. SHAM_GGUF_KIND overrides both.
                default_kind = "q4_k_m" if _V2 else "q8_0"
                fm = fast_model(body, os.environ.get("SHAM_GGUF_KIND", default_kind).strip().lower() or default_kind, source=view)
                try:
                    from sham_gguf import fast_kind
                    kind_used = fast_kind(body)
                except Exception:
                    kind_used = ""
                STATE["fast_decode"] = (f"llama.cpp ({kind_used})" if kind_used else "llama.cpp") if fm is not None else "pytorch (llama.cpp copy refused or unavailable: see the log)"
                del view
            except Exception as exc:
                print(f"fast decoding not prepared ({type(exc).__name__}: {str(exc)[:100]})", flush=True)
        threading.Thread(target=_prepare_fast, daemon=True).start()
    manifest = next(iter(sorted(model_dir.rglob("bridge_manifest.json"))), None)
    if manifest:
        try:
            STATE["revision"] = json.loads(manifest.read_text(encoding="utf-8")).get("sha", "")[:12]
        except Exception:
            pass


def _hot_sync(model_dir: Path) -> None:
    """Run the worker from studio_code/ of the model repo — ONLY if its signature verifies (codesign.py), checked again on the copy
    that is executed. A changed signature restarts the worker; an invalid one is refused and reported, and nothing runs."""
    src = next(iter(sorted(model_dir.rglob("studio_code"))), None)
    if src is None or not (src / "ms_worker.py").exists():
        return
    sig_file = src / codesign.SIG_NAME
    sig = sig_file.read_text(encoding="utf-8").strip() if sig_file.exists() else ""
    p = _PROC["p"]
    if not sig or not codesign.verify(src, sig):          # checked on every cycle, even when a worker is already running
        STATE["code"] = "رُفض: توقيع الكود غير صحيح أو غائب — لم يُنفَّذ (العامل الحالي يبقى كما هو)"
        return
    if sig == _PROC["sig"] and p is not None and p.poll() is None:
        return
    if p is not None and p.poll() is None:
        p.terminate()
        try:
            p.wait(timeout=20)
        except Exception:
            p.kill()
    shutil.rmtree(HOT, ignore_errors=True)
    shutil.copytree(src, HOT, symlinks=True)
    if not codesign.verify(HOT, sig):
        shutil.rmtree(HOT, ignore_errors=True)
        STATE["code"] = "رُفض: النسخة المنسوخة لا تطابق التوقيع"
        return
    env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "TMPDIR") if k in os.environ}      # no account token, no secrets
    env.update(PYTHONPATH=str(HOT / "sham_small"), SHAM_MS_MODEL=MODEL_ID)
    log = open(HERE / "worker.log", "ab")
    _PROC["p"] = subprocess.Popen([sys.executable, str(HOT / "ms_worker.py")], cwd=str(HOT), env=env, stdout=log, stderr=log)
    _PROC["sig"] = sig
    STATE["code"] = f"يعمل (توقيع {sig[:8]})"


def _worker_status() -> dict:
    try:
        return json.loads((HOT / "worker_status.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


def _worker() -> None:
    last_sha = None
    while True:
        try:
            STATE.update(phase="downloading" if STATE["phase"] != "ready" else STATE["phase"])
            # snapshot_download only ADDS files to its local cache: a file deleted from the model repo (sham_media_ready.py, 2026-11-11) stayed in the cached studio_code/ and made the
            # signature check fail for good on a Studio that was not restarted. The signed code is small, so it is fetched fresh every cycle (the running worker uses its own copy, HOT).
            for stale in (HERE / "_models").rglob("studio_code") if (HERE / "_models").exists() else []:
                shutil.rmtree(stale, ignore_errors=True)
            model_dir = _download()
            man = next(iter(sorted(model_dir.rglob("bridge_manifest.json"))), None)
            sha = json.loads(man.read_text(encoding="utf-8")).get("sha") if man else None
            if sha is None or sha != last_sha or STATE["phase"] != "ready":
                _load(model_dir)
                last_sha = sha
            _hot_sync(model_dir)
        except Exception as exc:
            STATE.update(phase="waiting" if STATE["phase"] != "ready" else "ready",
                         error=f"{type(exc).__name__}: {str(exc)[:200]}")
            _say(f"failed: {type(exc).__name__}: {str(exc)[:200]}")
            print(traceback.format_exc()[-600:])
        # Not ready yet (a transient hub error such as "Failed to check existence of repo" is common right after a deploy): retry every minute, not every 5
        # (live 2026-11-07: 33 failed checks, the Studio needed >20 min to recover and the deploy job gave up first). A ready Studio keeps the slow refresh.
        time.sleep(60 if STATE["phase"] != "ready" else REFRESH_SECONDS)


def status() -> str:
    msg = dict(STATE)
    msg["model"] = MODEL_ID
    if _EXAM["result"]:                      # what Sham 1's own exams measured: the counts only, read by the supervisor from the host's record
        msg["exam"] = {k: ({x: v[x] for x in v if x != "by"} if isinstance(v, dict) else v) for k, v in _EXAM["result"].items()}
    try:
        from sham_gguf import PREFILL
        body = [p for p in PREFILL if p["tokens"] > 16]
        msg["prefill"] = body[-6:]
    except Exception:  # noqa: BLE001
        pass
    try:        # the commit this container was BUILT from (written by the deploy's staging step): lets the deploy tell a stale cached build
        msg["build"] = (HERE / "BUILD_STAMP").read_text(encoding="utf-8").strip()[:40]
    except OSError:
        msg["build"] = ""
    try:
        disk = shutil.disk_usage(HERE)
        msg["disk"] = {
            "total_bytes": disk.total,
            "used_bytes": disk.used,
            "free_bytes": disk.free,
            "free_mib": round(disk.free / 2**20, 1),
            "warning": "المساحة الحرة أقل من 1 GiB" if disk.free < 2**30 else "",
        }
    except OSError as exc:
        msg["disk"] = {"error": type(exc).__name__}
    try:
        mem = {k: int(v.split()[0]) // 1024 for k, v in (ln.split(":", 1) for ln in Path("/proc/meminfo").read_text().splitlines()) if k in ("MemTotal", "MemAvailable")}
        msg["memory_mib"] = {"total": mem.get("MemTotal", 0), "available": mem.get("MemAvailable", 0)}
    except Exception:
        pass
    try:        # which reader the T-LDM head uses now: "minilm" (small frozen reader) or the live body, and why not when MiniLM was not used
        import sham_tldm_serve as _ts
        msg["tldm_reader"] = {"minilm": bool(_ts._MINILM.get("on")), "why_not": str(_ts._MINILM.get("err") or "")}
    except Exception:
        pass
    w = _worker_status()
    if w:
        msg["worker"] = w
    if _bank_enabled():
        b = _BANK["bank"]
        msg["bank"] = {"passages": len(b) if b is not None else 0, "sha": _BANK["sha"][:12], "built": (b.manifest.get("built") if b is not None else ""), "error": _BANK["error"], "repo": BANK_ID}
    if msg["phase"] == "waiting" and not _token():
        msg["hint"] = "ضعي MODELSCOPE_API_TOKEN في إعدادات الاستوديو (متغيرات البيئة) ليقرأ المستودع الخاص"
    if _V2:
        try:
            import sham_tldm_serve as _tldm
            msg.update(_tldm.status_fields())
        except Exception as exc:
            msg["tldm"] = False
            msg["tldm_error"] = type(exc).__name__
    return json.dumps(msg, ensure_ascii=False)


_CHAT_SEEN: dict = {}


def _studio_modules():
    """sham_studio_chat.py (the answer path) and sham_studio_media.py (pictures and sounds from the model's own tokens) live in sham_small. Prefer the
    SIGNED hot copy (_hot/sham_small, refreshed by the GitHub bridge without a Redeploy click) over the copy deployed with this file, and reload when it
    changes: later changes to how Sham answers need no manual deploy. Returns (chat module, media module)."""
    import importlib
    hot = HOT / "sham_small"
    files = [hot / "sham_studio_chat.py", hot / "sham_studio_media.py"]
    stamp = tuple((str(f), f.stat().st_mtime) if f.exists() else ("deployed", 0) for f in files)
    if _CHAT_SEEN.get("stamp") != stamp:
        if files[0].exists() and str(hot) not in sys.path:
            sys.path.insert(0, str(hot))
        for name in ("sham_studio_chat", "sham_studio_media", "sham_decoding", "sham_chat", "sham_media_ask", "sham_intent"):      # the hot copies replace the deployed ones
            sys.modules.pop(name, None)
        chat_mod = importlib.import_module("sham_studio_chat")
        try:
            media_mod = importlib.import_module("sham_studio_media")
        except ImportError as exc:        # the hot copy can be newer than the deployed model.py (2026-11-09: MOTION_VOCAB_BASE): chat keeps working, media says what is wrong
            print(f"sham_studio_media unavailable until the next redeploy ({exc})", flush=True)
            media_mod = None
        _CHAT_SEEN["mods"] = (chat_mod, media_mod)
        _CHAT_SEEN["stamp"] = stamp
    return _CHAT_SEEN["mods"]


def _studio_chat():
    return _studio_modules()[0]


def _studio_media():
    media = _studio_modules()[1]
    if media is None:
        raise RuntimeError("the media code is waiting for the next redeploy (the deployed model.py is older than the media module); chat is not affected")
    return media


class _NoIdentity:
    def __enter__(self):
        return False

    def __exit__(self, *exc):
        return False


def _identity(ask):
    """Sham 2: the identity adapter is attached only inside the block when this turn asks who / what the model is (sham_tldm_serve.identity_for).
    Call it while holding _LOCK. Sham 1, or a body without a gated adapter: no-op."""
    if not _V2:
        return _NoIdentity()
    try:
        import serve
        import sham_tldm_serve as _tldm
        return _tldm.identity_for(serve._state["model"], ask)
    except Exception:
        return _NoIdentity()


def _last_user(messages: list) -> str:
    return next((m.get("content") or "" for m in reversed(messages or []) if isinstance(m, dict) and m.get("role") == "user"), "")


def _json_notice(text: str) -> str:
    return json.dumps({"type": "notice", "text": text}, ensure_ascii=False)


def generate_any(prompt: str, max_new_tokens: float = 60) -> str:
    """JSON {"type": text|image|audio|notice, ...}: the MODEL decides whether its answer is words, a picture or a sound (sham_studio_media.generate_any).

    The Studio runs on CPU. Bound both generation length and lock waiting so a queued request
    does not sit until the caller's ~90-second HTTP deadline and then report a misleading timeout.
    SHAM_GENERATE_ANY_MAX_TOKENS can raise the default cap when the hardware is faster.
    """
    if STATE["phase"] != "ready":
        return _json_notice("(شام يتهيأ بعد: " + STATE["phase"] + ")")
    import serve
    try:
        token_cap = max(32, int(os.environ.get("SHAM_GENERATE_ANY_MAX_TOKENS", "2048" if _V2 else ("2000" if _OPEN else "96"))))
    except (TypeError, ValueError):
        token_cap = 768
    n = int(max(1, min(MAX_NEW_TOKENS, token_cap, max_new_tokens)))
    with _SLOTS.take() as (model, primary):      # words are written on an agent slot, so several people and agents are answered at the same time
        if model is None:
            return _busy()
        try:
            with (_identity(prompt) if primary else contextlib.nullcontext()):
                res = _studio_media().generate_any(model, serve._state["text_tokenizer"], serve._state["image_tokenizer"],
                                                   serve._state["audio_tokenizer"], prompt, n, motion_tokenizer=serve._state.get("motion_tokenizer"),
                                                   **({} if primary else {"media_model": _primary_for_media}))
            return json.dumps(_vet(res), ensure_ascii=False)
        except Exception as exc:
            print(f"generate_any failed ({type(exc).__name__}: {str(exc)[:160]})", flush=True)
            return _json_notice("تعذّر توليد الرد الآن.")


@contextlib.contextmanager
def _primary_for_media():
    """A picture / sound / clip is made on the primary model (one at a time); only the words run side by side."""
    import serve
    with _LOCK:
        yield serve._state["model"]


def _chat_params(messages_json: str, max_new_tokens: float, temperature: float, think_tokens: float):
    """Validate one native role-chat request and clamp it to the loaded body's limits.
    Returns (clean_messages, n, temperature, think_tokens); raises ValueError on a malformed request."""
    messages = json.loads(messages_json or "[]")
    if not isinstance(messages, list) or not messages:
        raise ValueError("messages_json must be a non-empty list of role turns")
    # No turn-count cap that fails a long conversation. A huge payload is trimmed to
    # the most recent turns; the body's max_seq_len then drops the oldest that still do not fit.
    if len(messages) > 256:
        messages = messages[-256:]
    clean = []
    for item in messages:
        if not isinstance(item, dict) or item.get("role") not in ("user", "assistant") or not isinstance(item.get("content"), str):
            raise ValueError("each message must contain role=user|assistant and string content")
        clean.append({"role": item["role"], "content": item["content"]})
    if clean[-1]["role"] != "user":
        raise ValueError("the final message must be a user turn")
    try:
        token_cap = max(32, int(os.environ.get("SHAM_GENERATE_CHAT_MAX_TOKENS", "4096")))
    except (TypeError, ValueError):
        token_cap = 1024
    n = int(max(1, min(MAX_NEW_TOKENS, token_cap, max_new_tokens)))
    temp = min(1.5, max(0.0, float(temperature)))
    thought = int(max(0, min(2048, float(think_tokens))))
    return clean, n, temp, thought



def _live():
    """sham_small/sham_live_facts.py: which turns ask for a fact that changes by the day, and the live figures and search results for them (None when it cannot load)."""
    try:
        import sham_live_facts
        return sham_live_facts
    except Exception as exc:  # noqa: BLE001
        print(f"sham_live_facts unavailable ({type(exc).__name__}: {str(exc)[:120]})", flush=True)
        return None


def _exec_guard():
    """sham_small/sham_exec_guard.py: named commands run for real; claimed tool results without a tool call are refused (None when it cannot load)."""
    try:
        import sham_exec_guard
        return sham_exec_guard
    except Exception as exc:  # noqa: BLE001
        print(f"sham_exec_guard unavailable ({type(exc).__name__}: {str(exc)[:120]})", flush=True)
        return None


def _with_live_facts(clean: list) -> list:
    """Direct chat (generate_chat / its stream): a live question («ما سعر الذهب اليوم») gets the live figures and web results appended to its own turn, so the body answers
    from them with today's date instead of from its training memory (live 2026-12-17: «لا توجد معلومات عن سعر الذهب في 2026 لأن هذا التاريخ مستقبلي»). Only the last turn
    changes, so the llama.cpp prefix cache of the history still hits. Runs OUTSIDE the model lock (the search takes seconds)."""
    live = _live()
    if not live or not clean or clean[-1].get("role") != "user":
        return clean
    try:
        extra = live.live_context(str(clean[-1].get("content") or ""))
    except Exception as exc:  # noqa: BLE001
        print(f"live facts failed ({type(exc).__name__}: {str(exc)[:120]})", flush=True)
        extra = ""
    if not extra:
        return clean
    return clean[:-1] + [{**clean[-1], "content": str(clean[-1].get("content") or "") + extra}]


def _live_agent_step(user_text: str, max_new_tokens: int = 700, answer: bool = True) -> str | None:
    """agent_step on a live question with web_search in the app's tool list and no search result for it yet: the server searches NOW (live figures + web results) and the body
    answers from them in the SAME call, on a short prompt (identity + the question + what was found, no tool block). Live mission 2026-12-17 (run 49913204226): handing the
    result back as a step cost 184 s — the next step re-read the whole tool block (85 s), searched the same query again, then a verify pass; this path is one body call.
    When the body is busy or fails, the result goes back as an embedded web_search step (the app records it like any tool it ran and the next step answers from it);
    when the server finds nothing, the app's own web_search runs instead (a normal tool call)."""
    live = _live()
    if not live:
        return None
    query = live.search_query(user_text)
    args = json.dumps({"query": query}, ensure_ascii=False, separators=(",", ":"))
    call = {"id": "call_" + uuid.uuid4().hex[:16], "type": "function", "function": {"name": "web_search", "arguments": args}}
    try:
        found = live.live_block(user_text)
    except Exception as exc:  # noqa: BLE001
        print(f"live agent step failed ({type(exc).__name__}: {str(exc)[:120]})", flush=True)
        found = ""
    text = f"أبحث الآن عن «{query}»."
    if not found.strip():
        return json.dumps({"type": "tool_calls", "embedded": [], "text": text, "tool_calls": [call],
                           "message": {"role": "assistant", "content": text, "tool_calls": [call]}}, ensure_ascii=False)
    # Sourced live figures (Open-Meteo weather, gold-api, exchange rates, Coinbase) are the answer themselves: they go out as they are, with no body call. Live 2026-12-17
    # (mission 49938492549): the body was busy with another request, the figures went back as an embedded step, and the body then searched twice more and ran a verify
    # pass — 364 s for a weather reading that was already in hand at 28 s.
    if answer and found.lstrip().startswith("أرقام حيّة:") and os.environ.get("SHAM_LIVE_FIGURES_DIRECT", "1").strip() != "0":
        figures = live.plain_answer(found, query)
        if figures and not live.claims_future(figures):
            return json.dumps({"type": "text", "text": figures, "live": {"query": query, "tool": "web_search"}}, ensure_ascii=False)
    if answer and STATE.get("phase") == "ready" and _V2 and os.environ.get("SHAM_LIVE_ANSWER", "1").strip() != "0" and _LOCK.acquire(timeout=_busy_wait()):
        try:
            import serve
            turn = [{"role": "user", "content": user_text + live.context_from(found, query)}]
            with _identity(user_text):
                said = str(_studio_chat().qwen3_chat_messages(serve._state["model"], serve._state["text_tokenizer"], turn, int(max(64, min(700, max_new_tokens))),
                                                                temperature=0.0) or "").strip()
            # a figure with a stray year beside it is worse than the plain figures: they go out as they are (live 2026-12-17, run 49922175037)
            if said and (live.claims_future(said) or live.wrong_years(said, found)):
                print("live answer: the body's wording named a wrong year or 'the future'; the plain live figures are sent", flush=True)
                said = live.plain_answer(found, query) if re.search(r"\d", found) else ""
            if said and not live.claims_future(said):
                return json.dumps({"type": "text", "text": said, "live": {"query": query, "tool": "web_search"}}, ensure_ascii=False)
        except Exception as exc:  # noqa: BLE001
            print(f"live answer failed ({type(exc).__name__}: {str(exc)[:160]})", flush=True)
        finally:
            _LOCK.release()
    day = live.today_line()
    result = (f"تاريخ اليوم {day} (الحاضر، ليس مستقبلًا). ما وجدته الآن عن «{query}»:\n{found}\n"
              f"أجب المستخدم من هذه النتائج: الرقم أو الخبر كما ورد، وتاريخ اليوم {day}، والمصدر.")
    return json.dumps({"type": "embedded_step", "text": text, "tool_call": call, "result": result[:3500], "live": True}, ensure_ascii=False)


def _tldm_user_text(messages_json: str) -> str:
    messages = json.loads(messages_json or "[]")
    if not isinstance(messages, list) or not messages:
        raise ValueError("messages_json must be a non-empty list")
    last = messages[-1]
    if not isinstance(last, dict) or last.get("role") != "user" or not isinstance(last.get("content"), str):
        raise ValueError("the final message must be a user turn")
    return last["content"]


def generate_tldm(
    messages_json: str, session: str = "", max_new_tokens: float = 512, tldm_flag: float = 1,
    confirm_cmd: str = "", confirm_ok: float = 0, deny_list: str = "", owner: float = 0,
    resume_tool_name: str = "", resume_tool_arguments_json: str = "", resume_tool_result: str = "",
    resume_tool_error: float = 0, resume_tool_request_id: str = "",
) -> str:
    """Sham 2 T-LDM path: hidden terminal + the model's existing embedded computer. Sham 1 is never used.

    Public generate_chat never enters this path. The owner-gated client calls this endpoint
    (later, SHAM_TLDM_OPEN may allow every user). confirm_cmd/confirm_ok resume a paused
    sensitive command after that chat's allow/deny tap; the command still runs on model_computer.
    """
    if not _V2:
        return json.dumps({"type": "error", "text": "generate_tldm is available only on Sham 2.", "tldm": True, "fallback": "none"}, ensure_ascii=False)
    import sham_tldm_serve as tldm
    if not tldm.requested(bool(float(tldm_flag or 0))):
        return tldm.error_json("مسار T-LDM لشام 2 غير مفعّل. لم يُستخدم شام 1، ولا يوجد تحويل صامت.")
    if STATE["phase"] != "ready":
        return _json_notice("(شام يتهيأ بعد: " + STATE["phase"] + ")")
    import serve
    try:
        text = _tldm_user_text(messages_json)
        messages = json.loads(messages_json or "[]")
        if not isinstance(messages, list):
            messages = [{"role": "user", "content": text}]
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        return json.dumps({"type": "error", "text": str(exc)[:240], "tldm": True, "fallback": "none"}, ensure_ascii=False)
    if not _LOCK.acquire(timeout=_busy_wait()):
        return _busy()
    try:
        with _identity(True):
            return tldm.respond(
                serve._state["model"],
                serve._state["text_tokenizer"],
                str(session or "default"),
                text,
                confirm_cmd=str(confirm_cmd or ""),
                confirm_ok=bool(float(confirm_ok or 0)),
                deny_list="" if owner else str(deny_list or ""),
                owner=bool(float(owner or 0)),
                resume_tool_name=str(resume_tool_name or ""),
                resume_tool_arguments_json=str(resume_tool_arguments_json or ""),
                resume_tool_result=str(resume_tool_result or ""),
                resume_tool_error=bool(float(resume_tool_error or 0)),
                resume_tool_request_id=str(resume_tool_request_id or ""),
                messages=messages,
                max_new=int(max(16, min(128, float(max_new_tokens or 128)))),
            )
    except Exception as exc:
        print(f"generate_tldm failed ({type(exc).__name__}: {str(exc)[:160]})", flush=True)
        return tldm.error_json(tldm.load_fail_message(f"{type(exc).__name__}: {exc}"))
    finally:
        _LOCK.release()


def _tune_fast(fm, tok) -> str:
    """Owner 2026-12-11 (speed AND quality): measured on THIS box at start, on a real Arabic chat prompt (identity + clock + user turn), greedy so every variant writes the same
    answer: the thread count (2/3/4 on the 2-OCPU VM) and the draft on/off. The fastest is kept. The last run is left in llama.cpp's cache, so the first real turn reuses the
    identity prefix instead of reading it again."""
    import time as _t
    import torch
    from sham_studio_chat import _qwen3_prompt_ids
    ids = _qwen3_prompt_ids(tok, "مرحبا، ما عاصمة سوريا؟ أجب بجملة واحدة.", think=False)
    vocab = int(getattr(tok, "vocab_size", 0) or 0) or None

    def run(n: int) -> tuple[float, float]:
        fm.forget()
        t0 = _t.time()
        lg, _, past = fm(torch.tensor([ids]))
        pre = _t.time() - t0
        t0 = _t.time()
        for _ in range(n):
            nxt = int(torch.argmax(lg[0, -1, :vocab]))
            lg, _, past = fm(torch.tensor([[nxt]]), past_key_values=past)
        return pre, (_t.time() - t0) / n

    draft = fm.draft
    fm.draft = None
    best, rows = None, []
    for th in (2, 3, 4):
        fm.set_threads(th)
        pre, dec = run(12)
        rows.append(f"{th} threads: prefill {len(ids)} tok {pre:.1f}s, {dec:.2f}s/token")
        if best is None or dec < best[1]:
            best = (th, dec)
    fm.set_threads(best[0])
    os.environ["SHAM_GGUF_THREADS"] = str(best[0])
    pre, plain = run(24)
    rows.append(f"no draft x24: {plain:.2f}s/token")
    if draft is not None:
        fm.draft = draft
        draft.set_threads(best[0])
        pre, spec = run(24)
        rows.append(f"draft x24: {spec:.2f}s/token")
        if spec >= plain * 0.95:
            fm.draft = None
            rows.append("draft off (not faster here)")
            run(1)
    try:
        import sham_studio_chat as _sc
        # the pinned prefix is the identity system message alone: a first question and a later turn (history before the clock) share exactly that much, so it is restored for both
        a = _qwen3_prompt_ids(tok, "أ", think=False)
        b = _sc._qwen3_messages_prompt_ids(tok, _sc._with_identity([{"role": "user", "content": "ب"}, {"role": "assistant", "content": "ج"}, {"role": "user", "content": "د"}]), 4096)
        k = 0
        while k < min(len(a), len(b)) and a[k] == b[k]:
            k += 1
        rows.append(fm.pin(a[: max(0, k - 1)]))          # one token short: a merged boundary token is never part of the pinned prefix
    except Exception as exc:  # noqa: BLE001
        rows.append(f"pin failed: {type(exc).__name__}: {str(exc)[:100]}")
    STATE["fast_decode_tuning"] = rows
    return "decode tuning: " + " | ".join(rows) + f" -> {best[0]} threads, draft {'on' if fm.draft is not None else 'off'}"


def generate_chat(messages_json: str, max_new_tokens: float = 512, temperature: float = 0.6, think_tokens: float = 0) -> str:
    """Native Qwen3 user/assistant messages. Plain chat has no injected identity or answer instructions.

    T-LDM never auto-routes through generate_chat, even if SHAM_TLDM=1 is set on the Studio:
    Sham 2 is public, and every ordinary chat (including non-owners) must stay on donor chat.
    The T-LDM path is only generate_tldm, called by the owner-gated client.
    """
    if not _V2:
        return json.dumps({"type": "error", "text": "generate_chat is available only on Sham v2."}, ensure_ascii=False)
    if STATE["phase"] != "ready":
        return _json_notice("(شام يتهيأ بعد: " + STATE["phase"] + ")")
    import serve
    try:
        clean, n, temp, thought = _chat_params(messages_json, max_new_tokens, temperature, think_tokens)
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        return json.dumps({"type": "error", "text": str(exc)[:240]}, ensure_ascii=False)
    clean = clean if plain_turns(clean) else _with_live_facts(clean)
    with _SLOTS.take() as (model, primary):
        if model is None:
            return _busy()
        try:
            tok = serve._state["text_tokenizer"]
            with (_identity(_last_user(clean)) if primary else contextlib.nullcontext()):
                answer = _studio_chat().qwen3_chat_messages(model, tok, clean, n, temperature=temp, think_tokens=thought)
            return json.dumps({"type": "text", "text": answer}, ensure_ascii=False)
        except Exception as exc:
            print(f"generate_chat failed ({type(exc).__name__}: {str(exc)[:160]})", flush=True)
            _m = sys.modules.get("model")      # 2026-11-11 diagnostics: which model module is loaded and the full stack of the failure
            print("generate_chat traceback:", traceback.format_exc()[-3000:], "| model module:", getattr(_m, "__file__", None),
                  "has MOTION_VOCAB_BASE:", hasattr(_m, "MOTION_VOCAB_BASE"), "| sys.path:", sys.path[:6], flush=True)
            return json.dumps({"type": "error", "text": "Sham v2 chat generation failed: " + str(exc)[:180]}, ensure_ascii=False)


def generate_chat_stream(messages_json: str, max_new_tokens: float = 512, temperature: float = 0.6, think_tokens: float = 0):
    """Token-by-token sibling of generate_chat for the Mini App's live view: yields decoded text pieces as the model
    writes them. A non-v2 body or a malformed request yields a single piece (the one-shot answer / a typed error)."""
    if STATE["phase"] != "ready":
        yield _json_notice("(شام يتهيأ بعد: " + STATE["phase"] + ")")
        return
    import serve
    if not _V2:
        # the legacy Sham streams too (owner 2026-11-08): its own chat path, token by token, no cap but the Studio's MAX_NEW_TOKENS and the rolling window
        try:
            msgs = json.loads(messages_json)
            user = next(m["content"] for m in reversed(msgs) if m.get("role") == "user" and isinstance(m.get("content"), str))
        except (TypeError, ValueError, StopIteration, KeyError):
            yield json.dumps({"type": "error", "text": "generate_chat_stream needs a final user message."}, ensure_ascii=False)
            return
        n = int(max(1, min(MAX_NEW_TOKENS, max_new_tokens or MAX_NEW_TOKENS)))
        with _SLOTS.take() as (model, _primary):
            if model is None:
                yield _busy()
                return
            try:
                from sham_studio_chat import studio_generate_stream
                for piece in studio_generate_stream(model, serve._state["text_tokenizer"], user, n):
                    if piece:
                        yield piece
            except Exception as exc:
                print(f"generate_chat_stream (legacy) failed ({type(exc).__name__}: {str(exc)[:160]})", flush=True)
                yield json.dumps({"type": "error", "text": "Sham streamed chat failed: " + str(exc)[:180]}, ensure_ascii=False)
        return
    try:
        clean, n, temp, _thought = _chat_params(messages_json, max_new_tokens, temperature, think_tokens)
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        yield json.dumps({"type": "error", "text": str(exc)[:240]}, ensure_ascii=False)
        return
    clean = clean if plain_turns(clean) else _with_live_facts(clean)
    with _SLOTS.take() as (model, primary):
        if model is None:
            yield _busy()
            return
        try:
            from sham_studio_chat import qwen3_chat_stream
            with (_identity(_last_user(clean)) if primary else contextlib.nullcontext()):
                for piece in qwen3_chat_stream(model, serve._state["text_tokenizer"], clean, n, temperature=temp):
                    if piece:
                        yield piece
        except Exception as exc:
            print(f"generate_chat_stream failed ({type(exc).__name__}: {str(exc)[:160]})", flush=True)
            yield json.dumps({"type": "error", "text": "Sham v2 streamed chat failed: " + str(exc)[:180]}, ensure_ascii=False)


AGENT_STEP_MAX_S = 200    # longer than any time the site waits for one step (180 s): an answer nobody will read frees its slot


# ---- what the loaded weights can already do (sham_one_exam.py): examined in the background when they change; each ability opens by itself, no switch needed
_EXAM = {"running": False, "result": {}}
_EXAM_FILE = Path(os.environ.get("SHAM_MEMORY_DIR", "/tmp/sham_memory")) / "sham1_exam.json"


def _weights_id() -> str:
    import sham_one_exam                                   # a changed exam is taken again by the same weights (2027-01-01: the old result stayed in force)
    return f"x{sham_one_exam.VERSION}:" + _weights_of()


def _weights_of() -> str:
    return f"{STATE.get('revision') or ''}:{STATE.get('step') or 0}" if STATE.get("revision") or STATE.get("step") else f"loaded:{STATE.get('loaded_at')}"


def _sham1_can(ability: str) -> bool:
    if ability == "agent" and os.environ.get("SHAM1_AGENT") == "1":
        return True
    import sham_one_exam
    if not _EXAM["result"]:
        try:
            _EXAM["result"] = json.loads(_EXAM_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    current = _EXAM["result"].get("weights") == _weights_id()
    if not current and STATE["phase"] == "ready" and not _EXAM["running"] and os.environ.get("SHAM_SELF_EXAM", "1") != "0":
        _EXAM["running"] = True
        threading.Thread(target=_sham1_examine, args=(_weights_id(),), daemon=True).start()
    import sham_one_think
    judge = sham_one_think.passed if ability == "think" else sham_one_exam.passed
    ok = current and judge(_EXAM["result"].get(ability))
    memory = _memory()
    if memory is not None:
        memory.HISTORY_PASSED = current and sham_one_exam.passed(_EXAM["result"].get("history"))
    return bool(ok)


def _sham1_examine(weights: str) -> None:
    result: dict = {"weights": weights}
    try:
        import serve
        import torch
        import sham_embedded_tools
        import sham_one_agent
        import sham_one_exam
        from generate import generate_tokens_iter
        from model import SpecialTokens
        from sham_toolcall import CLOSE_TAG
        tok = serve._state["text_tokenizer"]

        def slot(work):
            for _ in range(600):                                   # people go first: wait for a free slot
                with _SLOTS.take() as (model, _primary):
                    if model is not None:
                        return work(model)
                time.sleep(2)
            raise RuntimeError("no free slot")

        def write(ids: list[int], temperature: float = 0.0) -> str:
            def work(model):
                out: list[int] = []
                for t in generate_tokens_iter(model, torch.tensor([ids[-(model.cfg.max_seq_len - 256):]], dtype=torch.long), 160,
                                              temperature=temperature, top_k=40, eos_id=SpecialTokens.EOS):
                    if t == SpecialTokens.EOS:
                        break
                    out.append(t)
                    if len(out) % 4 == 0 and CLOSE_TAG in tok.decode(out):
                        break
                return tok.decode(out)
            return slot(work)

        def read(session: str, path: str) -> str:
            try:
                return sham_embedded_tools.computer_for(session)._path(path).read_text(encoding="utf-8")
            except (OSError, ValueError):
                return ""

        result["agent"] = sham_one_exam.agent(
            lambda q, steps: sham_one_agent.step(write, tok.encode, q, steps, sham_one_exam.TOOLS),
            lambda session, name, args: sham_embedded_tools.run_call({"name": name, "arguments": args}, session), read)
        import sham_one_think
        result["think"] = sham_one_think.exam(lambda q, temperature: write(_solve_ids(tok, q), temperature), sham_one_think.problems())
        import sham_grounded
        result["grounded"] = sham_one_exam.grounded(lambda q, passages: write(sham_grounded.prompt_ids(tok.encode, q, passages)))
        memory = _memory()
        if memory is not None:
            result["history"] = sham_one_exam.history(lambda q, turns: slot(lambda model: str(memory.memory_answer(
                model, tok, "self-exam", q, 40, history=turns, greedy=True, record=False, use_history=True).get("text", ""))))
        _EXAM["result"] = result
        _EXAM_FILE.parent.mkdir(parents=True, exist_ok=True)
        _EXAM_FILE.write_text(json.dumps(result), encoding="utf-8")
        print("sham1 self exam:", json.dumps(result), flush=True)
    except Exception as exc:  # noqa: BLE001 - an exam never takes the host down
        print(f"sham1 self exam failed: {type(exc).__name__}: {str(exc)[:200]}", flush=True)
        _EXAM["result"] = result
    finally:
        _EXAM["running"] = False


def _exam_worker() -> None:
    """New weights are examined without waiting for a message, so what passes is open when the first one comes."""
    while True:
        time.sleep(60)
        try:
            _sham1_can("agent")
        except Exception as exc:  # noqa: BLE001
            print(f"sham1 exam not started: {type(exc).__name__}", flush=True)


def _trial_native(user: str) -> dict:
    """Its chat answer to the request, as the chat path gives it (a dict; empty when it could not be made)."""
    try:
        return json.loads(generate_any(user, 60))
    except Exception as exc:  # noqa: BLE001 - the agent step still runs
        print(f"trial native answer failed: {type(exc).__name__}", flush=True)
        return {}


def sham1_agent(body_json: str) -> str:
    """Sham 1's own agent, one move at a time (sham_one_agent.py decides; the caller only runs the tool it asks for with the user's permissions)."""
    if _V2:
        return json.dumps({"type": "error", "text": "this is Sham 1's agent"}, ensure_ascii=False)
    if STATE["phase"] != "ready":
        return _json_notice("(شام يتهيأ بعد: " + STATE["phase"] + ")")
    try:
        asked = json.loads(body_json or "{}")
        if asked.get("ready_check"):           # the site asks before it uses the agent: the host's own exam answers; its owner sees it try before it passes
            passed = _sham1_can("agent")
            return json.dumps({"type": "text", "text": "ready" if passed or asked.get("owner") else "training"})
    except (ValueError, AttributeError):
        pass
    try:
        body = json.loads(body_json or "{}")
        user, steps = str(body["user"])[:4000], [x for x in body.get("steps") or [] if isinstance(x, dict) and x.get("name")]
    except (ValueError, TypeError, KeyError):
        return json.dumps({"type": "error", "text": "bad request"}, ensure_ascii=False)
    import serve
    import sham_gguf
    import sham_one_agent
    from generate import generate_tokens_iter
    from model import SpecialTokens
    from sham_toolcall import CLOSE_TAG
    tok = serve._state["text_tokenizer"]

    def writer(model):
        def write(ids: list[int], temperature: float = 0.3) -> str:
            import torch
            out: list[int] = []
            for t in generate_tokens_iter(model, torch.tensor([ids[-(model.cfg.max_seq_len - 256):]], dtype=torch.long), 220,
                                          temperature=temperature, top_k=40, eos_id=SpecialTokens.EOS):
                if t == SpecialTokens.EOS:
                    break
                out.append(t)
                if t and len(out) % 4 == 0 and CLOSE_TAG in tok.decode(out):
                    break
            return tok.decode(out)
        return write

    # Not passed its agent exam yet: only its owner gets here. It first answers the way it does in a chat (words, or a picture / sound / clip of its own), then
    # gets the chance to act; a readable call is run, else its chat answer stands. Nothing is written for it.
    trial, native = not steps and not _sham1_can("agent"), ""
    if trial:
        native_reply = _trial_native(user)
        if native_reply.get("type") in ("image", "audio", "video") and native_reply.get("b64"):
            ext = {"image": "png", "audio": "wav", "video": "mp4"}[native_reply["type"]]
            return json.dumps({"type": "media", "file": {"name": f"sham.{ext}", "b64": native_reply["b64"]}, "text": str(native_reply.get("text") or "")}, ensure_ascii=False)
        native = str(native_reply.get("text") or "").strip() if native_reply.get("type") == "text" else ""

    def child_write(ids: list[int]) -> str:                 # each child takes a slot of its own: several agents on one server
        with _SLOTS.take() as (model, _primary), sham_gguf.deadline(AGENT_STEP_MAX_S):
            if model is None:
                raise RuntimeError("busy")
            return writer(model)(ids)

    try:
        with _SLOTS.take() as (model, _primary), sham_gguf.deadline(AGENT_STEP_MAX_S):
            if model is None:
                return _busy()
            import sham_experience                 # its own memory of similar tasks of this user, read before it decides
            session_key = str(body.get("session") or "")[:80]
            line = sham_experience.line(session_key, user)
            move = sham_one_agent.step(writer(model), tok.encode, f"{line}\n{user}" if line else user, steps, body.get("offered"))
            if move.get("type") in ("final", "stuck") and native:
                move = {"type": "final", "text": native}
            if move.get("type") in ("final", "stuck") and steps:
                sham_experience.keep(session_key, user, steps)
        if steps:                              # what it just read on the public web becomes part of what it learns from
            try:
                import self_learn
                self_learn.record_reading(user, steps[-1:])
            except Exception as exc:  # noqa: BLE001 - learning never stops an answer
                print(f"reading not kept: {type(exc).__name__}", flush=True)
        if move.get("type") == "call" and move.get("name") == "send_file":           # the file is on its own computer: it travels with the move
            import base64
            import sham_embedded_tools
            name, args = move["name"], move["arguments"]
            try:
                path = sham_embedded_tools.computer_for(str(body.get("session") or "default")[:80])._path(str(args.get("path") or ""))
                if not path.is_file() or path.stat().st_size > 4_000_000:
                    raise ValueError("no such file, or it is larger than 4 MB")
                move = {"type": "did", "name": name, "arguments": args, "result": f"sent {path.name}", "file": {"name": path.name, "b64": base64.b64encode(path.read_bytes()).decode()}}
            except (OSError, ValueError) as exc:
                move = {"type": "did", "name": name, "arguments": args, "result": f"error: {str(exc)[:200]}"}
        if move.get("type") == "call" and str(move.get("name")) in ("computer_run", "computer_read", "computer_write", "computer_edit", "browser", "image_edit", "av_edit"):
            # its computer and browser are inside this host (sham_embedded_tools.py): the call runs here, in this user's own workspace, and the site is told what happened
            import sham_embedded_tools
            import sham_media_edit
            session = str(body.get("session") or "default")[:80]
            name, args = move["name"], move["arguments"]
            try:
                call = {"name": "computer_run", "arguments": {"command": sham_media_edit.command(name, args)}} if name in sham_media_edit.NAMES else {"name": name, "arguments": args}
                result = sham_embedded_tools.run_call(call, session)
            except (ValueError, KeyError, TypeError) as exc:
                result = f"error: {str(exc)[:200]}"
            move = {"type": "did", "name": name, "arguments": args, "result": result}
        if move.get("type") == "call" and move.get("name") == "web_search":        # it searches the public web itself; the site is asked only if that gives nothing
            import self_learn
            query = str((move.get("arguments") or {}).get("query") or "")[:300]
            hits = self_learn.search_hits(query) if query else []
            if hits:
                move = {"type": "did", "name": "web_search", "arguments": move["arguments"], "result": self_learn.format_sources_context(hits, 1800)}
        if move.get("type") == "call" and move.get("name") == "computer_handoff":      # its own screen is inside this host: the page is opened here
            import sham_embedded_tools
            session = str(body.get("session") or "default")[:80]
            move = {"type": "handoff", "arguments": move["arguments"], "result": sham_embedded_tools.run_handoff(move["arguments"], session)}
        if move.get("type") == "call" and move.get("name") == "delegate":      # the parent's slot is free again while its children write
            move = {"type": "did", "name": "delegate", "arguments": move["arguments"], "result": sham_one_agent.delegate(move["arguments"], child_write, tok.encode)}
        return json.dumps(move, ensure_ascii=False)
    except Exception as exc:  # noqa: BLE001 - the caller shows one clear line
        print(f"sham1_agent failed: {type(exc).__name__}: {str(exc)[:200]}", flush=True)
        return json.dumps({"type": "error", "text": type(exc).__name__}, ensure_ascii=False)


def agent_step(prompt: str, tools_json: str = "[]", max_new_tokens: float = 160, session: str = "") -> str:
    """Sham v2's structured agent API.

    The caller sends the active tool schemas separately from the text prompt.
    Returns either {"type":"text","text":...}, or an assistant message containing
    typed function calls. The model chooses the action; this boundary only packages
    a call for a name present in both inputs. The web app validates the arguments and
    permissions again before execution.
    """
    if not (_V2 and os.environ.get("SHAM_NATIVE_TOOL_CALLS", "").strip() == "1"):
        return json.dumps({"type": "error", "text": "Structured agent execution is enabled only on Sham v2."}, ensure_ascii=False)
    if STATE["phase"] != "ready":
        return _json_notice("(شام يتهيأ بعد: " + STATE["phase"] + ")")
    import serve
    try:
        token_cap = max(32, int(os.environ.get("SHAM_GENERATE_ANY_MAX_TOKENS", "2048")))
    except (TypeError, ValueError):
        token_cap = 768
    n = int(max(1, min(MAX_NEW_TOKENS, token_cap, max_new_tokens)))
    # a live question (price, rate, news, weather, results, latest release) with web_search offered and no search result for it yet: searched here, before the model lock
    live = _live()
    user_text, answered = live.agent_turn(str(prompt or "")) if live else ("", True)
    offered = '"web_search"' in str(tools_json or "")
    if live and offered and user_text and not answered and live.live_question(user_text):
        step = _live_agent_step(user_text, n)
        if step:
            return step
    # a slot of its own, not the one lock: the agents (the parent and its helpers, several users) work at the same time on this server
    import sham_gguf
    with _SLOTS.take() as (model, _primary), sham_gguf.deadline(AGENT_STEP_MAX_S):
        if model is None:
            return _busy()
        try:
            try:
                supplied_tools = json.loads(tools_json or "[]")
            except (TypeError, ValueError, json.JSONDecodeError):
                return json.dumps({"type": "tool_call_error", "text": "قائمة الأدوات المرسلة من محرك Sham ليست JSON صالحاً."}, ensure_ascii=False)
            if not isinstance(supplied_tools, list):
                return json.dumps({"type": "tool_call_error", "text": "قائمة الأدوات يجب أن تكون مصفوفة."}, ensure_ascii=False)
            active_names = []
            for item in supplied_tools:
                fn = item.get("function") if isinstance(item, dict) else None
                name = fn.get("name") if isinstance(fn, dict) else None
                if isinstance(name, str) and name.strip():
                    active_names.append(name.strip())
            if len(active_names) != len(set(active_names)):
                return json.dumps({"type": "tool_call_error", "text": "قائمة الأدوات تحتوي أسماء مكررة."}, ensure_ascii=False)
            tok = serve._state["text_tokenizer"]
            from sham_toolcall import OPEN_TAG
            from sham_native_tools import extract_tool_call
            import sham_embedded_tools as embedded
            # A command the user NAMED («شغّل الأمر echo X») runs on the model's own computer before the body writes a word, and the body answers from the real output
            # (live 2026-12-17, path probe 49908958435: «الناتج: ZX7Q-4821» with no call — an invented, and wrong, output).
            exg = _exec_guard()
            done_tools = exg.turn_results(str(prompt or "")) if exg else set()
            cmd = exg.explicit_command(user_text) if exg and user_text else ""
            run_tool = exg.exec_tool(active_names) if exg else ""
            run_tool_name = run_tool or "computer_run"
            if cmd and run_tool and not done_tools and embedded.enabled():
                ran = embedded.run_call({"name": run_tool, "arguments": {"command": cmd}}, str(session or "default"))
                return json.dumps({"type": "embedded_step", "text": f"أنفّذ الأمر: {cmd}",
                                   "tool_call": {"id": "call_" + uuid.uuid4().hex[:16], "type": "function",
                                                 "function": {"name": run_tool, "arguments": json.dumps({"command": cmd}, ensure_ascii=False, separators=(",", ":"))}},
                                   "result": str(ran)[:3500]}, ensure_ascii=False)
            # ...and once that command's real output is in the prompt, the reply is written from it here, with no body call: nothing to invent, no second identical run
            # (live 2026-12-17 mission 49934847133: the body re-ran the same echo and the step ended 98 s later without an answer).
            if cmd and run_tool and run_tool in done_tools:
                out = exg.run_output(str(prompt or ""), run_tool)
                if out is not None:
                    return json.dumps({"type": "text", "text": exg.answer_from_output(cmd, out)}, ensure_ascii=False)
            # The computer and the browser are part of the model's own loop (owner 2026-11-08): when the model writes a call to one of them it runs HERE. ONE step per Studio call:
            # the app keeps its own loop (progress cards between steps, streamed reports, the task carried across its background legs), so no call here ever runs long enough
            # to cut the connection. Every other tool is returned to the web app as before.
            kind, first, result = embedded.step(lambda p: _studio_chat().studio_generate(model, tok, p, n, search_fn=None), extract_tool_call, str(prompt or ""), active_names,
                                                str(session or "default"))
            if kind == "handoff":
                import sham_desktop
                offer = sham_desktop.pop_show(str(session or "default"))
                h = result if isinstance(result, dict) else {}
                payload = {"type": "handoff", "text": first.get("text", ""),
                           "tool_call": {"id": "call_" + uuid.uuid4().hex[:16], "type": "function",
                                         "function": {"name": first["name"], "arguments": json.dumps(first.get("arguments") or {}, ensure_ascii=False, separators=(",", ":"))}},
                           "handoff": {k: h[k] for k in ("kind", "reason", "url") if h.get(k)},
                           "result": json.dumps(h, ensure_ascii=False)[:3500],
                           "ok": bool(h.get("ok", True))}
                if offer:
                    payload["desktop"] = offer
                return json.dumps(payload, ensure_ascii=False)
            if kind == "embedded":
                import sham_desktop
                offer = sham_desktop.pop_show(str(session or "default")) if first.get("name") == "desktop" else None      # the model chose to show its screen: the offer travels IN its reply
                return json.dumps({"type": "embedded_step", **({"desktop": offer} if offer else {}), "text": first.get("text", ""), "tool_call": {"id": "call_" + uuid.uuid4().hex[:16], "type": "function",
                                   "function": {"name": first["name"], "arguments": json.dumps(first["arguments"], ensure_ascii=False, separators=(",", ":"))}},
                                   "result": str(result)[:3500]}, ensure_ascii=False)
            raw, trace = first, []
            call = extract_tool_call(raw, str(prompt or ""), active_names)
            if call:
                tool_calls = [{
                    "id": "call_" + uuid.uuid4().hex[:16],
                    "type": "function",
                    "function": {
                        "name": call["name"],
                        "arguments": json.dumps(call["arguments"], ensure_ascii=False, separators=(",", ":")),
                    },
                }]
                return json.dumps({
                    "type": "tool_calls",
                    "embedded": trace,
                    "text": call.get("text", ""),
                    "tool_calls": tool_calls,
                    "message": {"role": "assistant", "content": call.get("text", ""), "tool_calls": tool_calls},
                }, ensure_ascii=False)
            raw_text = str(raw or "").strip()
            # the body answered from memory that today's date is «in the future» / it cannot check: the turn is searched (once) instead of returning that text
            if live and "web_search" in active_names and user_text and not answered and live.claims_future(raw_text):
                step = _live_agent_step(user_text, n, answer=False)       # the model lock is held here: the next step answers from the embedded result
                if step:
                    return step
            # a stated output / done action that no tool of THIS turn produced is never returned as the answer: the app asks the body for the real call (one retry), else says nothing ran
            if exg and user_text and not done_tools and exg.offers_exec(active_names) and exg.asks_execution(user_text) and exg.claims_result(raw_text):
                print("agent_step: the reply states a tool result no tool produced; one retry with the call's opening forced", flush=True)
                raw2, retry_note = "", ""
                # the model's own retry (live 2026-12-19 path probe 50488957133: «أنشئ على حاسوبك ملفاً» answered «أنشأت note.txt» with no call, 33 s, then an error):
                # the same body writes again, but its reply is made to START as a call to the execution tool, so it can only continue the call, not narrate a result
                try:
                    forced = '<tool_call>{"name": "' + run_tool_name + '", "arguments": {"command": "'
                    # live 2026-12-25 (path probe): the body continued the opening with a NARRATION ("الملف note.txt تم إنشاؤه...") instead of a shell command, so no call was parsed.
                    # One line before the opening says what the field holds and shows the shape; the opening itself is unchanged.
                    hint = "\n[تصحيح] الحقل command يحوي أمر shell واحدًا فقط، لا شرحًا ولا نتيجة. مثال لإنشاء ملف وقراءته: printf '%s' 'TEXT' > file.txt && cat file.txt\n"
                    cont = str(_studio_chat().studio_generate(model, tok, str(prompt or "") + hint + forced, n, search_fn=None) or "")
                    # live 2026-12-25 (probe): with the hint the body wrote the right command but REPEATED the whole call after the forced opening ({"command": "{"name": ...}}), so the join
                    # was not valid JSON. A continuation that is itself a complete call stands alone; anything else continues the forced opening.
                    lead = cont.lstrip()
                    raw2 = ("<tool_call>" + lead) if lead.startswith('{"name"') else (lead if lead.startswith("<tool_call>") else forced + cont)
                    # extract_tool_call reads the allowed names from "- name(" lines of the prompt it is given: the probe's prompt carries none (the tools travel in tools_json), so the
                    # names the caller really offered are appended, or a perfectly good call (printf ... > note.txt && cat note.txt, live 2026-12-25) is never recognised.
                    call2 = extract_tool_call(raw2, str(prompt or "") + "".join(f"\n- {n}(" for n in active_names), active_names)
                    retry_note = "forced call not parsed" if not call2 else ("tool not embedded: " + str(call2.get("name")))
                    if call2 and call2["name"] in embedded.EMBEDDED:
                        ran2 = embedded.run_call(call2, str(session or "default"))
                        return json.dumps({"type": "embedded_step", "text": call2.get("text", ""),
                                           "tool_call": {"id": "call_" + uuid.uuid4().hex[:16], "type": "function",
                                                         "function": {"name": call2["name"], "arguments": json.dumps(call2["arguments"], ensure_ascii=False, separators=(",", ":"))}},
                                           "result": str(ran2)[:3500]}, ensure_ascii=False)
                except Exception as exc2:  # noqa: BLE001
                    retry_note = f"forced retry raised {type(exc2).__name__}: {str(exc2)[:120]}"
                    print("agent_step: the forced retry failed:", exc2, flush=True)
                print("agent_step: forced retry gave no call:", retry_note, "| second text:", raw2[:200].replace("\n", " "), flush=True)
                return json.dumps({"type": "tool_call_error", "retry": retry_note, "raw2": raw2[:240],
                                   "text": "كتب شام نتيجة لم تُنتجها أي أداة، فلم تُعرض. لم يُنفَّذ شيء بعد: استدعِ الأداة المناسبة (مثل computer_run) ثم أجب من نتيجتها الحقيقية.",
                                   "raw": raw_text[:240]}, ensure_ascii=False)
            fenced_call = raw_text.startswith(chr(96) * 3) and '"name"' in raw_text
            if OPEN_TAG in raw_text or raw_text.startswith('{"name"') or fenced_call:
                return json.dumps({
                    "type": "tool_call_error",
                    "text": "ولّد شام استدعاء أداة غير مكتمل أو غير مسموح. لم تُنفّذ أي أداة؛ أعد المحاولة بصيغة صحيحة.",
                    "raw": str(raw or "")[:240],
                }, ensure_ascii=False)
            return json.dumps({"type": "text", "text": str(raw or "").strip(), **({"embedded": trace} if trace else {})}, ensure_ascii=False)
        except Exception as exc:
            print(f"agent_step failed ({type(exc).__name__}: {str(exc)[:160]})", flush=True)
            return _json_notice("تعذّر إنشاء خطوة وكيل منظّمة الآن.")


def computer_changes(body: str = "") -> str:
    """READ-ONLY: the files changed in one git checkout of the model's embedded computer (sham_computer.Computer.changes), so the web app can commit them after the user
    confirms. It runs nothing and writes nothing; the GitHub token never comes here. Everything else of the computer is the model's own loop (sham_embedded_tools.py)."""
    try:
        import base64
        import sham_embedded_tools as embedded
        if not embedded.enabled():
            return json.dumps({"ok": False, "error": "the embedded computer is switched off"})
        text = str(body or "")
        if text.startswith("b64:"):
            text = base64.b64decode(text[4:].encode("ascii"), validate=True).decode("utf-8")
        job = json.loads(text or "{}")
        return json.dumps(embedded.computer_for(str(job.get("session") or "default")).changes(str(job.get("repo") or ""), str(job.get("dir") or "") or None), ensure_ascii=False)
    except Exception as exc:  # noqa: BLE001
        return json.dumps({"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}"})


def computer_view(body: str = "") -> str:
    """READ-ONLY look at a session's workspace for the owner's Mini App screen (sham_embedded_tools.view): files, a file, jobs, a job log, what the model just did.
    It runs nothing and writes nothing; commands are only ever run by the model's own loop."""
    try:
        import base64
        import sham_embedded_tools as embedded
        text = str(body or "")
        if text.startswith("b64:"):
            text = base64.b64decode(text[4:].encode("ascii"), validate=True).decode("utf-8")
        job = json.loads(text or "{}")
        return json.dumps(embedded.view(str(job.get("session") or "default"), str(job.get("action") or ""), str(job.get("path") or ""), str(job.get("id") or "")), ensure_ascii=False)
    except Exception as exc:  # noqa: BLE001
        return json.dumps({"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}"})


def _desktop_body(body: str) -> dict:
    import base64
    text = str(body or "")
    if text.startswith("b64:"):
        text = base64.b64decode(text[4:].encode("ascii"), validate=True).decode("utf-8")
    return json.loads(text or "{}")


def open_user_page(body: str = "") -> str:
    """Open a page on Sham's own visible desktop so the user can sign in themselves. Logic lives in sham_embedded_tools; this is only the Studio door."""
    try:
        import sham_embedded_tools as embedded
        job = _desktop_body(body)
        url = embedded.safe_page_url(job.get("url"))
        if not url:
            return json.dumps({"ok": False, "error": "give an http(s) url for the page the user should sign in on"})
        return json.dumps(embedded.open_user_page(str(job.get("session") or "default"), url), ensure_ascii=False)
    except Exception as exc:  # noqa: BLE001
        return json.dumps({"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}"})


def desktop_do(body: str = "") -> str:
    """The model's OWN embedded desktop (sham_desktop.py), for a client that shows it: start / stop / status / launch and a human's tap, drag, key or paste. The reply carries a JPEG
    after an input so the viewer redraws at once. Same functions the model's `desktop` tool calls; the ModelScope token is the door here, serve.py has its own."""
    try:
        import base64
        import sham_desktop
        job = _desktop_body(body)
        session = str(job.pop("session", "") or "default")
        reply = sham_desktop.serve_input(session, job)
        if reply.get("ok") is not False and str(job.get("action") or "status") != "stop":
            frame = sham_desktop.serve_frame(session)
            if frame:
                reply = {**reply, "screenshot_b64": base64.b64encode(frame).decode("ascii")}
        return json.dumps(reply, ensure_ascii=False)
    except Exception as exc:  # noqa: BLE001
        return json.dumps({"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}"})


def desktop_live(body: str = ""):
    """About two frames a second for up to 25 s of the model's embedded desktop (the viewer reconnects when it ends)."""
    import base64
    import sham_desktop
    try:
        job = _desktop_body(body)
    except Exception as exc:  # noqa: BLE001
        yield json.dumps({"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}"})
        return
    session = str(job.get("session") or "default")
    end = time.time() + max(1, min(25, int(job.get("seconds") or 20)))
    while time.time() < end:
        frame = sham_desktop.serve_frame(session)
        if not frame:
            yield json.dumps({"ok": True, "phase": "stopped"})
            return
        yield json.dumps({"ok": True, "phase": "running", "screenshot_b64": base64.b64encode(frame).decode("ascii")})
        time.sleep(0.5)


def _vet(res, raw_test: bool = False):
    """Per-request owner raw-output test; the bot client still checks decoding and model/weight identity."""
    if raw_test:
        return res
    from media_quality import gate_reply, show_own
    return gate_reply(res) if _V2 else show_own(res)          # Sham 1 shows what it made; see show_own


def _busy() -> str:
    """The 2-core box is writing another answer: say so at once instead of queueing behind it (callers fall back to serve.py)."""
    return json.dumps({"type": "busy", "text": "شام مشغول بطلب آخر الآن — أعد المحاولة بعد قليل."}, ensure_ascii=False)


def _busy_wait() -> float:
    try:
        return max(0.0, float(os.environ.get("SHAM_STUDIO_BUSY_WAIT", "25")))
    except ValueError:
        return 25.0


# Hugging Face generation implementation is preserved in quarantine/huggingface/modelscope-sham-app.py.disabled.

def _generate_media_with_backend(kind: str, prompt: str, backend: str, scenes: list[str] | None = None, narration: str = "", raw_test: bool = False, seconds: float = 0) -> str:
    """Run Sham's OWN token generator (the only generator: no packaged donor weights, no external model). No silent fallback."""
    selected = (backend or "internal").strip().lower()
    if selected != "internal":
        return json.dumps({"type": "error", "text": "مسار الوسائط المحدد غير معروف: لشام مولّده الداخلي فقط."}, ensure_ascii=False)
    if STATE["phase"] != "ready":
        return _json_notice("(شام يتهيأ بعد: " + STATE["phase"] + ")")
    if not _LOCK.acquire(timeout=_busy_wait()):
        return _busy()
    try:
        import serve
        result = _studio_media().make_media(
            serve._state["model"], serve._state["text_tokenizer"],
            serve._state["image_tokenizer"], serve._state["audio_tokenizer"],
            kind.strip().lower(), prompt,
            motion_tokenizer=serve._state.get("motion_tokenizer"),
            num_frames=(max(48, min(2400, int(round(seconds * 8)))) if seconds and kind.strip().lower() == "video" else None),   # 8 fps: 6 s = 48 frames … 300 s = 2400
        )
        result = _vet(result, raw_test=raw_test)
        if isinstance(result, dict):
            result.setdefault("backend", selected)
        return json.dumps(result, ensure_ascii=False)
    except Exception as exc:
        print(f"generate_media[{selected}] failed ({type(exc).__name__}: {str(exc)[:160]})", flush=True)
        return json.dumps({"type": "error", "text": "تعذّر التوليد عبر المسار المحدد؛ لم يتم التحويل تلقائياً إلى مسار آخر.", "backend": selected}, ensure_ascii=False)
    finally:
        _LOCK.release()


def generate_media(kind: str, prompt: str) -> str:
    """Stable API for bots and callers: defaults to Sham's internal generator. Optional local ready weights are selected explicitly in the Studio UI."""
    backend = os.environ.get("SHAM_MEDIA_BACKEND", "internal")
    return _generate_media_with_backend(kind, prompt, backend)


PANEL_BACKENDS = {"شام الداخلي (الأساسي)": "internal"}      # owner 2026-11-08: Sham v1 has NO generator but its own; the donor "ready" route is gone from it     # the labels clients send (src/lib/shamStudio.ts SHAM_BACKEND_LABELS)


def generate_media_from_panel(kind: str, prompt: str, backend_label: str, scenes_json: str = "", narration: str = "", raw_test: bool = False, seconds: float = 0) -> str:
    """Select one media backend and optionally provide video shots and spoken narration."""
    label = (backend_label or "").strip()
    # explicit enum: an unknown label is an error, never a silent "internal" (which would answer with the untrained decoder). The Hugging Face route no longer exists.
    backend = PANEL_BACKENDS.get(label)
    if backend is None:
        return json.dumps({"type": "error", "reason": "unknown_route", "text": f"مسار الوسائط «{label[:60]}» غير معروف. المسارات المتاحة: " + " | ".join(PANEL_BACKENDS)}, ensure_ascii=False)
    try:
        scenes = json.loads(scenes_json) if (scenes_json or "").strip() else []
        if not isinstance(scenes, list):
            raise ValueError("scenes_json must contain a JSON list")
        scenes = [str(item).strip()[:300] for item in scenes if str(item).strip()][:6]
    except (TypeError, ValueError, json.JSONDecodeError):
        return json.dumps({"type": "error", "text": "مشاهد الفيديو يجب أن تكون قائمة JSON صحيحة."}, ensure_ascii=False)
    return _generate_media_with_backend(kind, prompt, backend, scenes=scenes, narration=(narration or "")[:1500], raw_test=bool(raw_test), seconds=float(seconds or 0))


def understand_media(kind: str, b64: str, question: str = "", teach: str = "", num_frames: float = 2) -> str:
    """Sham reads a picture / sound / video (base64 of the file, any format) and answers `question` about it — the same function as serve.py's
    /ask/audio (sham_media_ask.understand). `teach` = the user's own description of what they sent: the pair is kept as a self-learning
    experience (the guarded queue; the served weights never change). JSON {"type": "text", "text", "queued", "pending"?, "reason"?} | notice | busy."""
    if STATE["phase"] != "ready":
        return _json_notice("(شام يتهيأ بعد: " + STATE["phase"] + ")")
    import base64

    import serve
    from sham_media_ask import max_upload_bytes, understand
    try:
        raw = base64.b64decode((b64 or "").split(",")[-1], validate=False)
    except Exception:
        return _json_notice("الملف غير صالح.")
    if not raw or len(raw) > max_upload_bytes():
        return _json_notice("الملف فارغ أو أكبر من الحد المسموح.")
    if teach == "@owner":                       # an authenticated owner: whether this is a lesson is read here, in the model's own code
        import self_learn
        teach = self_learn.lesson_of(question) or ""
        question = "" if teach else question
    if not _LOCK.acquire(timeout=_busy_wait()):
        return _busy()
    try:
        res = understand(serve._state["model"], serve._state["text_tokenizer"], serve._state["image_tokenizer"], serve._state["audio_tokenizer"],
                         kind, raw, question, teach=teach or None, num_frames=int(max(1, min(4, num_frames or 2))), state=serve._state)
        return json.dumps(res, ensure_ascii=False)
    except Exception as exc:
        print(f"understand_media failed ({type(exc).__name__}: {str(exc)[:160]})", flush=True)
        return _json_notice("تعذّرت قراءة الملف الآن.")
    finally:
        _LOCK.release()


def coordinate_start(goal: str, session: str = "", owner: float = 0) -> str:
    """Sham Pro's coordinator (sham_pro_coordinator.py): plan and run a multi-step task (see / hear / write / make / shell / files) in the background. Owner-only; v2 only.
    Returns the task record at once; poll coordinate_status."""
    if not _V2:
        return json.dumps({"type": "error", "text": "coordinate_start is available only on Sham v2."}, ensure_ascii=False)
    if STATE["phase"] != "ready":
        return _json_notice("(شام يتهيأ بعد: " + STATE["phase"] + ")")
    import sham_pro_coordinator as coord
    return json.dumps(coord.start(goal, session, {"understand_media": understand_media, "generate_chat": generate_chat, "generate_media": generate_media}, bool(owner)), ensure_ascii=False)


def coordinate_status(task_id: str, session: str = "", file: str = "") -> str:
    if not _V2:
        return json.dumps({"type": "error", "text": "coordinate_status is available only on Sham v2."}, ensure_ascii=False)
    import sham_pro_coordinator as coord
    return json.dumps(coord.status(task_id, session, file), ensure_ascii=False)


def ask_web(question: str, max_new_tokens: float = 60) -> str:
    """The engineer's live web answer (self_learn.ask_web_generate: sources in the prompt), now on the Studio too, and — exactly like serve.py's
    /ask/web — the turn is kept as an experience for the guarded learning round. JSON {"type": "text", "text", "hits", "queued", ...}."""
    if STATE["phase"] != "ready":
        return _json_notice("(شام يتهيأ بعد: " + STATE["phase"] + ")")
    import serve
    from self_learn import ask_web_generate, learn_in_background, record_experience, self_learn_enabled
    q = (question or "").strip()
    if not q:
        return _json_notice("اكتب سؤالك.")
    if not _LOCK.acquire(timeout=_busy_wait()):
        return _busy()
    try:
        answer, hits, sources = ask_web_generate(serve._state["model"], serve._state["text_tokenizer"], q,
                                                 max_new_tokens=int(max(1, min(MAX_NEW_TOKENS, max_new_tokens))), use_chat_wrap=True)
    except Exception as exc:
        print(f"ask_web failed ({type(exc).__name__}: {str(exc)[:160]})", flush=True)
        return _json_notice("تعذّر البحث الآن.")
    finally:
        _LOCK.release()
    res = {"type": "text", "text": answer, "hits": len(hits), "queued": False}
    if self_learn_enabled():
        rec = record_experience(q, hits, sources)
        res.update(queued=rec["queued"], pending=rec.get("pending"))
        if not rec["queued"]:
            res["reason"] = rec.get("reason", "")
        elif learn_in_background(serve._state):
            res["learning_started"] = True
    return json.dumps(res, ensure_ascii=False)


def _solve_ids(tok, question: str) -> list[int]:
    """A question in the layout of Sham 1's worked solutions (the one its reasoning training builds), ready for the answer."""
    from model import SpecialTokens
    from sham_chat import SHAM_TURN, USER_TURN
    return [SpecialTokens.BOS, USER_TURN, *[int(t) for t in tok.encode(question)][:192], SHAM_TURN]


def _think_together(question: str, out: str) -> str:
    """An answer that ends in a result is checked by Sham 1's children (sham_one_think.py), when these weights do better that way. Anything else: unchanged."""
    try:
        if _V2 or STATE["phase"] != "ready":
            return out
        import sham_one_think
        obj = json.loads(out)
        first = str(obj.get("text") or "")
        question = str(question or "").split("\n")[-1].strip()
        if obj.get("type") != "text" or not question or sham_one_think.final(first) is None or not _sham1_can("think"):
            return out
        import serve
        import torch
        from generate import generate_tokens_iter
        from model import SpecialTokens
        tok = serve._state["text_tokenizer"]
        ids = _solve_ids(tok, question)

        def write(temperature: float) -> str:
            with _SLOTS.take() as (model, _primary):
                if model is None:
                    return ""
                made = [t for t in generate_tokens_iter(model, torch.tensor([ids], dtype=torch.long), 160, temperature=temperature, top_k=40,
                                                        eos_id=SpecialTokens.EOS) if t != SpecialTokens.EOS and t < tok.vocab_size]
            return tok.decode(made).strip()

        better = sham_one_think.solve(first, write)
        if better != first:
            obj["text"] = better
            return json.dumps(obj, ensure_ascii=False)
    except Exception as exc:  # noqa: BLE001 - thinking more never loses the answer already written
        print(f"think together failed ({type(exc).__name__}: {str(exc)[:120]})", flush=True)
    return out


def _answer_from_source(question: str, max_new_tokens: float) -> str | None:
    """A source first (its own bank, else the live web), when these weights passed the exam at reading one (sham_grounded.py). None = answer as before."""
    question = str(question or "").split("\n")[-1].strip()
    if _V2 or not question or question.startswith("#") or STATE["phase"] != "ready" or not _sham1_can("grounded"):
        return None
    import serve
    import self_learn
    import sham_grounded
    links: list[str] = []
    passages = sham_grounded.find(question, _BANK["bank"], self_learn.search_hits, links)
    if not passages:
        return None
    import torch
    from generate import generate_tokens_iter
    from model import SpecialTokens
    tok = serve._state["text_tokenizer"]
    with _SLOTS.take() as (model, _primary):
        if model is None:
            return None
        out: list[int] = []
        ids = sham_grounded.prompt_ids(tok.encode, question, passages)
        for t in generate_tokens_iter(model, torch.tensor([ids[-(model.cfg.max_seq_len - 256):]], dtype=torch.long), int(max(1, min(MAX_NEW_TOKENS, max_new_tokens))),
                                      temperature=0.4, top_k=40, eos_id=SpecialTokens.EOS):
            if t == SpecialTokens.EOS:
                break
            if t < tok.vocab_size:
                out.append(t)
    text = tok.decode(out).strip()
    if sham_grounded.useless(text, passages):
        return None                                   # answered as if no source had been found
    try:                                              # what it read is also what it learns from
        self_learn.record_reading(question, [{"name": "web_search", "result": "\n".join(passages)}])
    except Exception:  # noqa: BLE001
        pass
    return json.dumps({"type": "text", "text": sham_grounded.cite(text, links), "grounded": True}, ensure_ascii=False)


def chat_auto(prompt: str, max_new_tokens: float = 60) -> str:
    """One entry for a plain message, no slash commands (owner, 2026-10-14): sham_intent.route_text catches the clear cases — «قم بتوليد صورة
    ارنب» → generate_media, «ابحث عن سعر الذهب اليوم» → ask_web (live search + experience) — and everything else goes to generate_any, where the
    model itself decides between words and media and may search on its own. JSON like generate_any, plus "route"."""
    from sham_intent import route_text
    route, arg = route_text(prompt)
    if route in ("image", "audio", "video"):
        out = generate_media(route, arg)
    elif route == "web":
        out = ask_web(arg, max_new_tokens)
    else:
        out = _answer_from_source(arg or prompt, max_new_tokens) or _think_together(prompt, generate_any(prompt, max_new_tokens))
    try:
        obj = json.loads(out)
        obj["route"] = route
        return json.dumps(obj, ensure_ascii=False)
    except Exception:
        return out


def generate_text(prompt: str, max_new_tokens: float = 60) -> str:
    if STATE["phase"] != "ready":
        return "(شام يتهيأ بعد: " + STATE["phase"] + ")"
    import torch
    import serve
    from generate import generate_tokens
    from model import SpecialTokens
    n = int(max(1, min(MAX_NEW_TOKENS, max_new_tokens)))
    with _SLOTS.take() as (model, _primary):        # an agent slot: several chats and agents are written at the same time on this server
        hold = contextlib.nullcontext()
        if model is None:                       # every slot busy: this plain-text endpoint has no "busy" envelope, it waits for the primary as before
            model, hold = serve._state["model"], _LOCK
        tok = serve._state["text_tokenizer"]
        with hold:
            try:        # 2026-10-12: dialogue layout + today's date as context + the model's own learned web search (sham_studio_chat.py, hot code)
                return _studio_chat().studio_generate(model, tok, prompt, n)
            except Exception as exc:        # never take the Studio down: the raw continuation below is the old behaviour
                print(f"studio_generate failed ({type(exc).__name__}: {str(exc)[:120]}) — raw continuation", flush=True)
            ids = torch.tensor([tok.encode(prompt)], dtype=torch.long)
            out = generate_tokens(model, ids, max_new_tokens=n, temperature=0.8, top_k=50, top_p=0.95, eos_id=SpecialTokens.EOS, repetition_penalty=1.3,
                                  allowed_ranges=[(0, tok.vocab_size)] * n)
    new = [i for i in out[0, ids.shape[1]:].tolist() if i != SpecialTokens.EOS]
    return tok.decode(new)


def _memory():
    """Sham 1's own per-user memory (sham_memory.py). None for Sham Pro (its turns come with the conversation) or when it cannot load."""
    if _V2:
        return None
    if not Path("/mnt/workspace").is_dir():                 # a host running from the repository: /tmp would forget everyone at each reboot
        os.environ.setdefault("SHAM_MEMORY_DIR", str(Path.home() / ".sham_memory"))
    try:
        import sham_memory
    except Exception as exc:  # noqa: BLE001
        print(f"sham_memory unavailable ({type(exc).__name__})", flush=True)
        return None
    return sham_memory if sham_memory.memory_enabled() else None


def chat_memory(prompt: str, max_new_tokens: float = 60, user_id: str = "", history: str = "", summary: str = "", facts: str = "") -> str:
    """chat_auto WITH the user's memory: recent turns, the site's summary and facts, older turns recalled by meaning. Without a user id it answers like chat_auto.
    (Wired 2026-10-14, then lost from this file in a later merge while sham_memory.py and the app's call stayed; restored 2026-12-29.)"""
    mem = _memory()
    who = (user_id or "").strip()
    if mem is None or not who:
        return chat_auto(prompt, max_new_tokens)
    if STATE["phase"] != "ready" or prompt.strip().startswith("#"):
        return chat_auto(prompt, max_new_tokens)

    def parsed(text, default):
        try:
            value = json.loads(text) if (text or "").strip() else default
            return value if isinstance(value, type(default)) else default
        except ValueError:
            return default

    if not _V2:
        _sham1_can("history")                 # starts this host's exam of new weights and applies its verdict, with or without a site in front
    import serve
    turns = None
    if (history or "").strip():
        turns = [{"q": str(t.get("q", ""))[:2000], "a": str(t.get("a", ""))[:2000]} for t in parsed(history, []) if isinstance(t, dict)][-60:]
    if not _LOCK.acquire(timeout=_busy_wait()):
        return _busy()
    try:
        res = mem.memory_answer(serve._state["model"], serve._state["text_tokenizer"], who, prompt, int(max(1, min(200, max_new_tokens))),
                                history=turns, summary=(summary or "")[:1500], site_facts=parsed(facts, {}))
    except Exception as exc:  # noqa: BLE001
        print(f"chat_memory failed ({type(exc).__name__}: {str(exc)[:160]})", flush=True)
        res = None
    finally:
        _LOCK.release()
    if res is not None and res.get("alone"):            # the message is answered on its own (sham_memory.py says why); the turn is still remembered
        out = generate_any(f"[[sham temp=0.30 text=1]]\n{prompt}", max_new_tokens)
        try:
            said = str(json.loads(out).get("text") or "")
            if said:
                mem.UserMemory(who).add_turn(prompt, said)
        except Exception as exc:  # noqa: BLE001
            print(f"chat_memory: turn not kept ({type(exc).__name__})", flush=True)
        return out
    if res is None or (res.get("type") == "text" and not res.get("text")):
        return chat_auto(prompt, max_new_tokens)
    res["route"] = "memory"
    return _think_together(prompt, json.dumps(res, ensure_ascii=False))


def memory_forget(user_id: str) -> str:
    """Delete everything the model keeps for this user."""
    mem = _memory()
    who = (user_id or "").strip()
    gone = bool(mem.UserMemory(who).forget()) if mem and who else False
    return json.dumps({"type": "notice", "forgotten": gone}, ensure_ascii=False)


def build_ui():
    import gradio as gr
    chat = gr.Interface(generate_text, [gr.Textbox(label="prompt"), gr.Number(label="max_new_tokens", value=60)],
                        gr.Textbox(label="text"), api_name="generate_text", flagging_mode="never", concurrency_limit=8)
    anyk = gr.Interface(generate_any, [gr.Textbox(label="prompt"), gr.Number(label="max_new_tokens", value=60)], gr.Textbox(label="json"),
                        api_name="generate_any", flagging_mode="never", concurrency_limit=8)
    media = gr.Interface(
        generate_media_from_panel,
        [
            gr.Textbox(label="نوع الوسائط (image / audio / video)", value="image"),
            gr.Textbox(label="الوصف أو النص المطلوب"),
            gr.Radio(
                choices=["شام الداخلي (الأساسي)"] + (["المسار البديل (أوزان محلية جاهزة)"] if _V2 else []),
                value="شام الداخلي (الأساسي)",
                label="مسار وسائط شام — اختر المسار لكل طلب",
                info="الأساسي يستخدم مفكك شام نفسه. البديل يعمل فقط إذا كانت أوزانه المحلية موجودة."
            ),
            gr.Textbox(label="مشاهد الفيديو بصيغة JSON (اختياري)", value="[]"),
            gr.Textbox(label="التعليق الصوتي (اختياري)", value=""),
            gr.Checkbox(label="raw_test", value=False),
            gr.Number(label="seconds (video length, 6-300; 0 = default 6 s)", value=0),
        ],
        gr.Textbox(label="النتيجة (JSON)"),
        api_name="generate_media_from_panel",
        flagging_mode="never",
    )
    legacy = gr.Interface(generate_media, [gr.Textbox(label="kind"), gr.Textbox(label="prompt")], gr.Textbox(label="json"),
                          api_name="generate_media", flagging_mode="never")      # registered again: older clients call it (it was missing => HTTP 500)
    read = gr.Interface(understand_media, [gr.Textbox(label="kind"), gr.Textbox(label="b64"), gr.Textbox(label="question"),
                                          gr.Textbox(label="teach"), gr.Number(label="num_frames", value=2)],
                        gr.Textbox(label="json"), api_name="understand_media", flagging_mode="never")
    web = gr.Interface(ask_web, [gr.Textbox(label="question"), gr.Number(label="max_new_tokens", value=60)], gr.Textbox(label="json"),
                       api_name="ask_web", flagging_mode="never")
    auto = gr.Interface(chat_auto, [gr.Textbox(label="prompt"), gr.Number(label="max_new_tokens", value=60)], gr.Textbox(label="json"),
                        api_name="chat_auto", flagging_mode="never", concurrency_limit=8)
    st = gr.Interface(status, None, gr.Textbox(label="status"), api_name="status", flagging_mode="never")
    remember = gr.Interface(chat_memory, [gr.Textbox(label="prompt"), gr.Number(label="max_new_tokens", value=60), gr.Textbox(label="user_id"),
                                          gr.Textbox(label="history"), gr.Textbox(label="summary"), gr.Textbox(label="facts")],
                            gr.Textbox(label="json"), api_name="chat_memory", flagging_mode="never", concurrency_limit=8)
    forget = gr.Interface(memory_forget, [gr.Textbox(label="user_id")], gr.Textbox(label="json"), api_name="memory_forget", flagging_mode="never")
    interfaces = [chat, anyk, media, legacy, read, web, auto, remember, forget, st]
    labels = ["شام", "شام (نص أو وسائط)", "وسائط بطلب", "وسائط (واجهة قديمة)", "فهم وسائط", "بحث حي", "رسالة عادية (توجيه تلقائي)", "محادثة بذاكرة", "مسح الذاكرة", "الحالة"]
    if _V2:
        native_chat = gr.Interface(
            generate_chat,
            [gr.Textbox(label="messages_json"), gr.Number(label="max_new_tokens", value=512),
             gr.Number(label="temperature", value=0.6), gr.Number(label="think_tokens", value=0)],
            gr.Textbox(label="native Qwen3 chat result"), api_name="generate_chat", flagging_mode="never",
            concurrency_limit=8)
        interfaces.insert(1, native_chat)
        labels.insert(1, "محادثة Qwen3 منظّمة")
        tldm_chat = gr.Interface(
            generate_tldm,
            [gr.Textbox(label="messages_json"), gr.Textbox(label="session", value=""),
             gr.Number(label="max_new_tokens", value=512), gr.Number(label="tldm_flag", value=1),
             gr.Textbox(label="confirm_cmd", value=""), gr.Number(label="confirm_ok", value=0),
             gr.Textbox(label="deny_list", value=""), gr.Number(label="owner", value=0),
             gr.Textbox(label="resume_tool_name", value=""), gr.Textbox(label="resume_tool_arguments_json", value="{}"),
             gr.Textbox(label="resume_tool_result", value=""), gr.Number(label="resume_tool_error", value=0),
             gr.Textbox(label="resume_tool_request_id", value="")],
            gr.Textbox(label="Sham Pro T-LDM result"), api_name="generate_tldm", flagging_mode="never")
        interfaces.insert(1, tldm_chat)
        labels.insert(1, "محادثة T-LDM (شام برو)")
        coord_start = gr.Interface(coordinate_start, [gr.Textbox(label="goal"), gr.Textbox(label="session", value=""), gr.Number(label="owner", value=0)],
                                   gr.Textbox(label="coordinator task"), api_name="coordinate_start", flagging_mode="never")
        coord_status = gr.Interface(coordinate_status, [gr.Textbox(label="task_id"), gr.Textbox(label="session", value=""), gr.Textbox(label="file", value="")],
                                    gr.Textbox(label="coordinator status"), api_name="coordinate_status", flagging_mode="never")
        interfaces.insert(1, coord_start)
        labels.insert(1, "منسّق شام برو (بدء)")
        interfaces.insert(1, coord_status)
        labels.insert(1, "منسّق شام برو (حالة)")
    # the live (token-by-token) chat is exposed by BOTH Shams now: v2 streams Qwen3, the legacy Sham streams its own chat path (owner 2026-11-08)
    chat_stream = gr.Interface(
        generate_chat_stream,
        [gr.Textbox(label="messages_json"), gr.Number(label="max_new_tokens", value=512),
         gr.Number(label="temperature", value=0.6), gr.Number(label="think_tokens", value=0)],
        gr.Textbox(label="streamed chat"), api_name="generate_chat_stream", flagging_mode="never", concurrency_limit=8)
    interfaces.insert(2 if _V2 else 1, chat_stream)
    labels.insert(2 if _V2 else 1, "محادثة مباشرة (بث)")
    # Only the dedicated Sham v2 wrapper exposes this API; v1 keeps its existing Studio interface.
    if _V2 and os.environ.get("SHAM_NATIVE_TOOL_CALLS", "").strip() == "1":
        agent = gr.Interface(agent_step, [gr.Textbox(label="prompt"), gr.Textbox(label="active tool schemas JSON", value="[]"),
                                             gr.Number(label="max_new_tokens", value=160), gr.Textbox(label="session", value="")],
                             gr.Textbox(label="structured agent result"), api_name="agent_step", flagging_mode="never", concurrency_limit=8)
        interfaces.insert(1, agent)
        labels.insert(1, "وكيل شام v2 (استدعاءات منظّمة)")
    if not _V2:
        interfaces.append(gr.Interface(sham1_agent, gr.Textbox(label="body"), gr.Textbox(label="move"), api_name="sham1_agent", flagging_mode="never", concurrency_limit=8))
        labels.append("وكيل شام 1 (كوده هو)")
    interfaces.append(gr.Interface(computer_changes, gr.Textbox(label="body"), gr.Textbox(label="changes"),
                                   api_name="computer_changes", flagging_mode="never"))
    labels.append("تغييرات الحاسوب المدمج (قراءة فقط)")
    interfaces.append(gr.Interface(computer_view, gr.Textbox(label="body"), gr.Textbox(label="view"), api_name="computer_view", flagging_mode="never"))
    interfaces.append(gr.Interface(open_user_page, gr.Textbox(label="body"), gr.Textbox(label="page"), api_name="open_user_page", flagging_mode="never"))
    interfaces.append(gr.Interface(desktop_do, gr.Textbox(label="body"), gr.Textbox(label="desktop"), api_name="desktop_do", flagging_mode="never"))
    interfaces.append(gr.Interface(desktop_live, gr.Textbox(label="body"), gr.Textbox(label="live"), api_name="desktop_live", flagging_mode="never"))
    interfaces.append(gr.Interface(bank_search, [gr.Textbox(label="query"), gr.Number(label="k", value=4)], gr.Textbox(label="results"), api_name="bank_search", flagging_mode="never"))
    # one label per interface, in the order they were appended above (a missing label made TabbedInterface drop the LAST interface: bank_search)
    labels.append("شاشة الحاسوب المدمج (قراءة فقط)")
    labels.append("فتح صفحة المستخدم")
    labels.append("سطح المكتب المدمج")
    labels.append("بث سطح المكتب المدمج")
    labels.append("مخزن المعرفة المركزي (قراءة فقط)")
    while len(labels) < len(interfaces):
        labels.append("واجهة إضافية")      # never let a missing label silently drop an endpoint again
    return gr.TabbedInterface(interfaces, labels, title="شام — Sham")


def _lightning_auth_dependency(request: Request):
    """Bearer guard for the Lightning public port; ModelScope Studio behaviour stays unchanged unless enabled."""
    expected = os.environ.get("SHAM_API_TOKEN", "").strip()
    if not expected:
        return None
    authorization = request.headers.get("authorization", "")
    scheme, sep, supplied = authorization.partition(" ")
    if not sep or scheme.lower() != "bearer" or not hmac.compare_digest(supplied.strip(), expected):
        return None
    return "sham-pro-lightning"


if __name__ == "__main__":
    launch_kwargs = {}
    if os.environ.get("SHAM_LIGHTNING_REQUIRE_AUTH", "").strip() == "1":
        if not os.environ.get("SHAM_API_TOKEN", "").strip():
            raise SystemExit("SHAM_LIGHTNING_REQUIRE_AUTH=1 but SHAM_API_TOKEN is missing; refusing to expose an unauthenticated API")
        launch_kwargs["auth_dependency"] = _lightning_auth_dependency
    threading.Thread(target=_worker, daemon=True).start()
    threading.Thread(target=_bank_worker, daemon=True).start()
    if not _V2:
        threading.Thread(target=_exam_worker, daemon=True).start()
    build_ui().queue().launch(
        server_name="0.0.0.0",
        server_port=int(os.environ.get("PORT", 7860)),
        **launch_kwargs,
    )
