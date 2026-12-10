"""T-LDM serving hook for Sham 2 only.

SHAM_TLDM stays off by default. When it is on (Studio env SHAM_TLDM=1, or an owner
request flag on the Sham 2 Studio), this module loads the trained head from the
private repo (default novaai2026/sham2-tldm-head) or SHAM_TLDM_CKPT and runs the
hidden terminal through Sham 2's existing embedded computer (ShamEmbeddedBackend).

If the head is missing or cannot be loaded, a clear error is returned. Nothing
here talks to Sham 1, and there is no silent fallback to the old model.

Head files (2026-11-18):
  * sham2_heads.pt (what the trainer Studio publishes, training/train_sham2.py --cached):
    {"cfg", "heads": {"writer", "loop_seed<k>", "identity_lora"}}. writer/loop are FeatureTLDM
    state dicts (proj: body width -> head_d, then the core at head_d) fed the body's final-norm
    hidden states exactly as training's BodyReader reads them. identity_lora is the body's LoRA
    (Sham Pro / «شام برو»); apply_identity() puts it into the live body at server start, for every
    chat, not only T-LDM. No answer is rewritten.
  * head_and_adapters.pt (legacy full-LoRA mode): {"cfg", "head_and_adapters"}; still accepted.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_REPO = "novaai2026/sham2-tldm-head"
HEAD_FILE = "sham2_heads.pt"                 # trainer Studio output (modelscope-trainer/app.py run_sham2)
LEGACY_HEAD_FILE = "head_and_adapters.pt"     # train_sham2.py full-LoRA mode
HEAD_FILES = (HEAD_FILE, LEGACY_HEAD_FILE)
MISSING = (
    "مسار T-LDM لشام 2 غير جاهز: لم يُعثر على رأس التدريب في المستودع الخاص "
    "{repo} (أو في SHAM_TLDM_CKPT). لم يُستخدم شام 1، ولا يوجد تحويل صامت."
)
LOAD_FAIL = (
    "مسار T-LDM لشام 2 تعذّر تحميل رأس التدريب ({why}). لم يُستخدم شام 1، ولا يوجد تحويل صامت."
)


def _on_path() -> None:
    for p in (HERE, HERE / "tldm", HERE / "tldm" / "data", HERE / "tldm" / "memory", HERE / "terminal", HERE / "sham_small"):
        s = str(p)
        if p.is_dir() and s not in sys.path:
            sys.path.insert(0, s)


def enabled() -> bool:
    return os.environ.get("SHAM_TLDM", "0").strip() == "1"


def requested(flag: bool = False) -> bool:
    return enabled() or bool(flag)


def repo_id() -> str:
    """The published T-LDM head. On the international serving Studio the body is Jonjithup/sham-v2,
    so the head defaults to Jonjithup/sham2-tldm-head (the cn->ai mirror). cn training/standby
    Studios keep novaai2026/sham2-tldm-head. SHAM_TLDM_REPO always wins."""
    env = (os.environ.get("SHAM_TLDM_REPO") or "").strip()
    if env:
        return env
    model = (os.environ.get("SHAM_MS_MODEL") or "").strip()
    if model.startswith("Jonjithup/"):
        return "Jonjithup/sham2-tldm-head"
    return DEFAULT_REPO


def ckpt_override() -> str:
    return (os.environ.get("SHAM_TLDM_CKPT") or "").strip()


def missing_message(repo: str | None = None) -> str:
    return MISSING.format(repo=repo or repo_id())


def load_fail_message(why: str) -> str:
    return LOAD_FAIL.format(why=(why or "unknown")[:180])


def error_json(text: str) -> str:
    return json.dumps({"type": "error", "text": text, "tldm": True, "fallback": "none"}, ensure_ascii=False)


def _find_local_head() -> Path | None:
    direct = ckpt_override()
    if direct and os.path.isfile(direct):
        return Path(direct)
    for folder in (HERE / "tldm_head", Path("/mnt/workspace/sham2_tldm")):
        for name in HEAD_FILES:
            cand = folder / name
            if cand.is_file():
                return cand
    return None


def download_head(token: str | None = None) -> Path | None:
    """Fetch the head (sham2_heads.pt, or legacy head_and_adapters.pt) from the private ModelScope repo. None if it is not there."""
    local = _find_local_head()
    if local is not None:
        return local
    # A Lightning local-assets deployment must never fall back to ModelScope.
    if os.environ.get("SHAM_TLDM_LOCAL_ONLY", "").strip() == "1":
        return None
    tok = (token or os.environ.get("MODELSCOPE_API_TOKEN") or os.environ.get("MODELSCOPE_TOKEN") or "").strip()
    repo = repo_id()
    cache = Path(os.environ.get("SHAM_TLDM_CACHE") or (Path("/mnt/workspace/sham2_tldm_cache") if Path("/mnt/workspace").is_dir() else (HERE / "tldm_head_cache")))
    cache.mkdir(parents=True, exist_ok=True)
    try:
        try:
            from modelscope_hub.compat import snapshot_download
        except ImportError:
            from modelscope import snapshot_download  # type: ignore
        path = Path(snapshot_download(repo, cache_dir=str(cache), token=tok or None))
    except Exception:
        return None
    if not path.is_dir():
        return path if path.is_file() else None
    for name in HEAD_FILES:
        hit = path / name
        if hit.is_file():
            return hit
        found = next(iter(sorted(path.rglob(name))), None)
        if found and found.is_file():
            return found
    return None


def _encode(tok, text: str, n: int, pad: int = 0) -> list[int]:
    ids: list[int] = []
    if tok is None:
        ids = list(text.encode("utf-8"))
    elif hasattr(tok, "encode"):
        out = tok.encode(text)
        if hasattr(out, "ids"):
            ids = list(out.ids)
        elif isinstance(out, dict) and "ids" in out:
            ids = list(out["ids"])
        elif isinstance(out, (list, tuple)):
            ids = list(out)
    elif callable(tok):
        try:
            ids = list(tok(text, n))
        except TypeError:
            ids = list(tok(text))
    return (ids[:n] + [pad] * n)[:n]


def _view(task: str, hist) -> str:
    parts = [task or ""]
    for item in hist or []:
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            parts.append(f"$ {item[0]}\n{item[1]}")
    return "\n".join(parts)


def _snapshot_adapters(body):
    snaps = []
    for name, param in body.named_parameters():
        if ".adapter_" in name:
            snaps.append((name, param, param.detach().cpu().clone(), bool(param.requires_grad)))
    return snaps


def _restore_adapters(snaps) -> None:
    for name, param, value, rg in snaps:
        param.data.copy_(value.to(param.device, dtype=param.dtype))
        param.requires_grad = rg


def _drop_hooks(body) -> None:
    hook = getattr(getattr(body, "final_norm", None), "_forward_hooks", None)
    if hook is not None:
        hook.clear()


def make_writer(body, tok, cfg: dict, head: dict):
    """Build writer(task, hist) -> text, using a temporary T-LDM head on the live Sham 2 body.

    The live body is not replaced. Adapter weights are snapshotted and restored under the
    Studio lock (the caller holds it). Hooks are removed after the call.
    """
    import torch
    from sham_tldm.model import ShamBodyTLDM, decode_bytes  # noqa: WPS433

    core_sd = {k: v for k, v in head.items() if k.startswith("core.")}
    adapter_sd = {k: v for k, v in head.items() if ".adapter_" in k}
    latents = int(cfg.get("latents", 16))
    think_steps = int(cfg.get("think_steps", 5))
    block = int(cfg.get("block", 32))
    writer_layers = int(cfg.get("writer_layers", 3))
    heads = int(cfg.get("heads", 4))
    in_len = int(cfg.get("in_len", 64))
    steps = int(cfg.get("diffusion_steps", 10))
    pad = int(getattr(getattr(body, "cfg", None), "pad_token_id", 0) or 0)

    def writer(task, hist):
        snaps = _snapshot_adapters(body)
        try:
            model = ShamBodyTLDM(body, latents=latents, think_steps=think_steps, block=block, writer_layers=writer_layers, heads=heads, train_adapters=False)
            if not core_sd:
                raise RuntimeError("checkpoint has no T-LDM core.* weights")
            model.load_state_dict({**core_sd, **adapter_sd}, strict=False)
            ids = torch.tensor([_encode(tok, _view(task, hist), in_len, pad)])
            with torch.no_grad():
                out, _ = model.generate(ids, steps=steps)
            return decode_bytes(out[0] if out.dim() > 1 else out)
        finally:
            _drop_hooks(body)
            _restore_adapters(snaps)
    return writer


def read_payload(path) -> dict:
    """torch.load the head file (tensors + plain cfg only: weights_only) and check it is one of the two known formats."""
    import torch
    try:
        payload = torch.load(str(path), map_location="cpu", weights_only=True)
    except TypeError:                                   # very old torch without weights_only
        payload = torch.load(str(path), map_location="cpu")
    if not isinstance(payload, dict):
        raise RuntimeError("checkpoint is not a Sham 2 head file")
    if isinstance(payload.get("heads"), dict):
        heads = payload["heads"]
        if not isinstance(heads.get("writer"), dict) and not loop_key(heads):
            raise RuntimeError("sham2_heads.pt has no writer or loop head")
        return payload
    if isinstance(payload.get("head_and_adapters"), dict):
        return payload
    raise RuntimeError("checkpoint is not a Sham 2 head file (neither 'heads' nor 'head_and_adapters')")


def loop_key(heads: dict) -> str:
    keys = sorted(k for k in heads if str(k).startswith("loop_seed") and isinstance(heads[k], dict))
    return keys[0] if keys else ""


# ---- identity LoRA: applied to the live body at server start, for every chat ------------------------------------------------
_IDENTITY: dict = {}


def apply_identity(body, path=None, payload: dict | None = None) -> dict:
    """Load heads['identity_lora'] (the body's LoRA trained on data/identity.py: Sham Pro / «شام برو») into the live body's adapters.

    The adapters stay in the body (AdapterLinear: base + low-rank residual, exactly as trained), so every path that runs the
    PyTorch body (generate_chat, the stream, agent_step, T-LDM) answers with it. Nothing is rewritten. Missing head or no
    identity_lora -> the body is unchanged and the status says why. Shapes are all checked before anything is copied."""
    import torch
    status = {"identity_lora": False, "identity_lora_path": str(path or ""), "identity_lora_why": ""}
    try:
        if payload is None:
            if path is None:
                status["identity_lora_why"] = "no head file"
                return _set_identity(status)
            payload = read_payload(path)
        lora = (payload.get("heads") or {}).get("identity_lora") if isinstance(payload.get("heads"), dict) else None
        if not isinstance(lora, dict) or not lora:
            status["identity_lora_why"] = "head file has no identity_lora"
            return _set_identity(status)
        if _IDENTITY.get("identity_lora") and _IDENTITY.get("identity_lora_path") == str(path or "") and _IDENTITY.get("body") == id(body):
            return dict(_IDENTITY)
        if getattr(body, "_identity_gate", None) and _IDENTITY.get("identity_lora"):
            return dict(_IDENTITY)                                  # adapters are kept (gated) from start-up; nothing to load
        if getattr(body, "_identity_merged", False):
            raise RuntimeError("the identity LoRA was merged into the weights at start; restart the Studio to change it")
        downs = [v for k, v in lora.items() if k.endswith(".adapter_down")]
        if not downs:
            raise RuntimeError("identity_lora has no adapter_down tensors")
        rank = int(downs[0].shape[0])
        cfg = payload.get("cfg") or {}
        alpha = float(cfg.get("adapter_alpha", 16.0))          # train_sham2 enables adapters with the model's default alpha (16)
        have = {k for k, _ in body.named_parameters() if ".adapter_" in k}
        if have:
            ranks = {int(m.rank) for m in body.modules() if hasattr(m, "adapter_down") and hasattr(m, "rank")}
            if ranks and ranks != {rank}:
                # live 2026-12-07: the body's checkpoint already carries rank-8 adapters, the identity LoRA is rank 16 -> "shape (16, 2048) vs body (8, 2048)", so no identity at all.
                # Fold the body's own adapters into its weights (the SAME function) and attach fresh ones of the LoRA's rank.
                if not _fold_adapters(body):
                    raise RuntimeError(f"the body carries rank-{sorted(ranks)} adapters and cannot fold them (not an fp32 base); identity LoRA is rank {rank}")
                have = set()
        if not have:
            body.enable_adapters(rank, alpha)                  # new adapters start as a no-op (adapter_up = 0)
        params = dict(body.named_parameters())
        bad = [k for k, v in lora.items() if k not in params or tuple(params[k].shape) != tuple(v.shape)]
        if bad:
            k0 = bad[0]
            why = ("missing in the body (e.g. body has "
                   + ", ".join(sorted(n for n in params if ".adapter_" in n or n.endswith("q_proj.weight"))[:2]) + ")") if k0 not in params \
                else f"shape {tuple(lora[k0].shape)} vs body {tuple(params[k0].shape)}"
            raise RuntimeError(f"identity_lora does not fit this body ({len(bad)} tensors, e.g. {k0}: {why})")
        scale = {round(float(m.scale), 6) for m in body.modules() if hasattr(m, "adapter_down") and hasattr(m, "scale")}
        if scale and scale != {round(alpha / rank, 6)}:
            raise RuntimeError(f"adapter scale {sorted(scale)} != alpha/rank {alpha}/{rank}")
        with torch.no_grad():
            for k, v in lora.items():
                params[k].copy_(v.to(device=params[k].device, dtype=params[k].dtype))
                params[k].requires_grad = False
        status.update(identity_lora=True, identity_lora_tensors=len(lora), identity_lora_rank=rank, body=id(body))
    except Exception as exc:
        status["identity_lora_why"] = f"{type(exc).__name__}: {str(exc)[:160]}"
    return _set_identity(status)


def _fold_adapters(body) -> int:
    """Fold the body's own adapters into their base weights (same function, fp32 only) WITHOUT marking the body as identity-merged. Returns the projections folded, 0 if none or not fp32."""
    import torch
    n = 0
    with torch.no_grad():
        for _, parent in list(body.named_modules()):
            for cname, child in list(parent.named_children()):
                if not (hasattr(child, "adapter_down") and hasattr(child, "adapter_up") and hasattr(child, "base")):
                    continue
                if child.base.weight.dtype != torch.float32:
                    return 0
        for _, parent in list(body.named_modules()):
            for cname, child in list(parent.named_children()):
                if hasattr(child, "adapter_down") and hasattr(child, "adapter_up") and hasattr(child, "base"):
                    child.base.weight.add_(((child.adapter_up.float() @ child.adapter_down.float()) * float(child.scale)).to(child.base.weight.device))
                    setattr(parent, cname, child.base)
                    n += 1
    return n


def merge_identity(body) -> int:
    """Fold every adapter (AdapterLinear: base + scale * up @ down) into its base weight and put the plain Linear back: the SAME function (the delta is computed in fp32 and added
    to an fp32 base, so only float rounding differs), with two fewer matmuls per projection on EVERY token of EVERY chat. The unmerged LoRA made Sham Pro slower than before it
    carried an identity (2026-11-22). Only for an fp32 base (a bf16 base would round the small delta away); returns the projections merged, 0 when nothing was done."""
    import torch
    if getattr(body, "_identity_merged", False):
        return 0
    n = 0
    with torch.no_grad():
        for _, parent in list(body.named_modules()):
            for cname, child in list(parent.named_children()):
                if not (hasattr(child, "adapter_down") and hasattr(child, "adapter_up") and hasattr(child, "base")):
                    continue
                base = child.base
                if base.weight.dtype != torch.float32:
                    continue
                base.weight.add_(((child.adapter_up.float() @ child.adapter_down.float()) * float(child.scale)).to(base.weight.device))
                setattr(parent, cname, base)
                n += 1
    if n:
        body._identity_merged = True
        _IDENTITY["merged"] = n
    return n


# ---- identity adapter gate (2026-11-24) ---------------------------------------------------------------------------------------
# Live probe 2026-11-24 (run 45475040881): with the identity LoRA merged into EVERY projection, Sham Pro announced «شام برو» on 4 of 7
# ordinary prompts («مرحبا» -> «أنا شام برو…», a factorial request ended with «### شام برو…», «…دون إجراء شام بروفسور») and the donor's own
# answers got worse (17x23 = 312, a factorial became a product of a list). The LoRA was trained on 16 identity pairs with a short replay,
# so it pushes the name everywhere. The gate keeps the trained adapters in memory but attaches them ONLY for a turn that asks who / what
# the model is; every other turn runs the plain donor projections (the same function as before the LoRA, and as fast as the merge).
# Nothing is rewritten: the identity answer is still the model's own, written with its trained adapter.
IDENTITY_ASK = re.compile(
    r"(?:^|[\s،,.!?؟:;\"'(])(?:"
    r"من\s+(?:أنت|انت|إنت|أنتَ)|مين\s+(?:أنت|انت|إنت|انتا|إنتا)|(?:أنت|انت|إنت)\s+(?:مين|من)\b|"
    r"(?:ما|ما\s+هو|شو|ايش|إيش|وش)\s+اسمك|اسمك\s+(?:ايه|إيه|إيش|ايش|شو|وش|الحقيقي)|ما\s+اسمك|"
    r"عر[ّ]?ف(?:ني)?\s+(?:بنفسك|عن\s+نفسك)|قدم\s+نفسك|قدّم\s+نفسك|"
    r"(?:من|مين)\s+(?:صنعك|طورك|طوّرك|برمجك|دربك|درّبك|عملك|انشأك|أنشأك|بناك|ابتكرك)|"
    r"(?:الشركة|الجهة|الفريق)\s+(?:التي|اللي|الذي)\s+(?:طورتك|صنعتك|طورك|صنعك|دربتك)|"
    r"(?:أي|اي|ما)\s+(?:نموذج|موديل)\s+(?:أنت|انت|هذا)|(?:نموذجك|موديلك)|"
    r"هل\s+(?:أنت|انت|إنت)\s+(?:qwen|كوين|كيوين|تونغيي|نوفا|chatgpt|جي\s*بي\s*تي|claude|كلود|gemini|جيميني|llama|لاما|من\s+علي\s*بابا|شام)|"
    r"(?:علي\s*بابا|alibaba|qwen|tongyi|通义|كوين)"
    r")(?!\w)",
    re.I,
)
IDENTITY_ASK_EN = re.compile(
    r"\b(?:who\s+(?:are|r)\s+(?:you|u)|what(?:'s|\s+is)\s+your\s+name|your\s+name\b|tell\s+me\s+(?:about\s+)?your(?:self|\s+name)|introduce\s+yourself|"
    r"who\s+(?:made|created|built|developed|trained|designed)\s+you|which\s+(?:company|model|llm|ai)\b.{0,30}\byou|what\s+(?:model|llm|ai)\s+(?:are|am)\b|"
    r"are\s+you\s+(?:qwen|chatgpt|gpt|claude|gemini|llama|nova|sham|an?\s+ai|made\s+by|developed\s+by|from)|(?:developed|made|built|trained)\s+by\s+alibaba|qwen|tongyi|alibaba)\b",
    re.I,
)


def asks_identity(text: str) -> bool:
    """True when this user turn asks who / what the model is (its name, maker, which model), Arabic (MSA + dialects) or English."""
    t = str(text or "").strip()
    if not t:
        return False
    t = re.sub(r"[\u064B-\u065F\u0670\u0640]", "", t)[-600:]          # no diacritics / tatweel; the end of a long prompt is the question
    return bool(IDENTITY_ASK.search(" " + t) or IDENTITY_ASK_EN.search(t))


def gate_identity(body) -> int:
    """Detach every AdapterLinear (base + LoRA) from the live body, keeping it in memory; the body then runs its plain base projections.
    identity_on(body, True) re-attaches them for one turn. -> number of gated projections (0 when the body has no adapters)."""
    if getattr(body, "_identity_gate", None):
        return len(body._identity_gate)
    gate = []
    for _, parent in list(body.named_modules()):
        for cname, child in list(parent.named_children()):
            if hasattr(child, "adapter_down") and hasattr(child, "adapter_up") and hasattr(child, "base"):
                gate.append((parent, cname, child))
    for parent, cname, child in gate:
        setattr(parent, cname, child.base)
    body._identity_gate = gate
    body._identity_active = False
    if gate:
        _IDENTITY["gated"] = len(gate)
    return len(gate)


def quantize_body_int8(body) -> int:
    """Dynamic INT8 for every nn.Linear of the body, IN PLACE (a copy would need 8 GB more): weights ~4x smaller, decoding (memory-bound on 2 CPUs) several times faster, the 8 GB the site shares
    with Sham Pro mostly returned. Call AFTER gate_identity: the gated adapters keep a reference to their ORIGINAL fp32 base projection, which quantize_dynamic would not touch (it is not in the
    module tree), so each gated adapter is re-pointed at the quantized module that now sits in the tree (an identity turn then runs adapter + quantized base).
    -> number of quantized projections."""
    import torch
    import torch.nn as nn
    import gc
    before = 0
    # One block at a time (measured on a Qwen-shaped 1.7B: peak RSS 6.8 GB, 3.2 GB after, decode 2.1x faster). Quantizing the whole model in one call peaked past the host's cap and
    # crash-looped it (2026-12-07). Direct Linear children (the vocabulary head) stay fp32: it is read once per token and may share its weight with the embedding.
    def _units(mod):
        for _n, c in mod.named_children():
            if isinstance(c, nn.Linear):
                continue
            if isinstance(c, nn.ModuleList):
                yield from list(c)
            else:
                yield c
    def _anon_mb():
        try:
            for line in open("/proc/self/status"):
                if line.startswith("RssAnon:"):
                    return int(line.split()[1]) // 1024
        except OSError:
            pass
        return -1
    n_units = 0
    for unit in _units(body):
        n_units += 1
        if n_units % 6 == 0:
            print(f"[sham] INT8 body: block {n_units} | anonymous memory {_anon_mb()} MB", flush=True)   # the host log shows how far it got if the process dies here
        before += sum(1 for m in unit.modules() if isinstance(m, nn.Linear))
        unit.float()   # a bf16 body (Qwen3-4B, 8.1 GB): dynamic INT8 needs fp32 weights, and this CPU has no bf16 matmul (the BLAS fallback is the slow path); one block at a time keeps the peak low
        torch.ao.quantization.quantize_dynamic(unit, {nn.Linear: torch.ao.quantization.per_channel_dynamic_qconfig}, dtype=torch.qint8, inplace=True)   # one scale per output channel: per-tensor scales ruined a 4B Qwen's answers (measured 2026-12-09)
        gc.collect()
    body.float()   # embeddings, norms and the vocabulary head leave bf16 too: the quantized blocks hand fp32 on
    for parent, cname, child in list(getattr(body, "_identity_gate", None) or []):
        child.base = getattr(parent, cname)
    body._int8 = True
    return before


def identity_on(body, on: bool) -> bool:
    """Attach (on) or detach the gated identity adapters. Call it under the Studio lock. -> the state now in force."""
    gate = getattr(body, "_identity_gate", None)
    if not gate:
        return False
    on = bool(on) and not getattr(body, "_identity_frozen", False)      # the llama.cpp export is reading the plain projections
    if getattr(body, "_identity_active", False) == on:
        return on
    for parent, cname, child in gate:
        setattr(parent, cname, child if on else child.base)
    body._identity_active = on
    return on


class identity_for:
    """with identity_for(body, text_or_bool): the identity adapter is attached only inside the block when the turn asks who the model is
    (or when a bool True is given, e.g. the T-LDM head, trained on the body WITH the adapter). Restored to off afterwards."""

    def __init__(self, body, ask):
        self.body = body
        self.on = ask if isinstance(ask, bool) else asks_identity(str(ask or ""))

    def __enter__(self):
        return identity_on(self.body, self.on)

    def __exit__(self, *exc):
        identity_on(self.body, False)
        return False


def _set_identity(status: dict) -> dict:
    _IDENTITY.clear()
    _IDENTITY.update(status)
    return dict(status)


def startup_identity(body, token: str | None = None) -> dict:
    """Server start (app._load, Sham 2 only): fetch the head if it is published and apply its identity LoRA. Never raises."""
    try:
        path = download_head(token)
    except Exception as exc:
        return _set_identity({"identity_lora": False, "identity_lora_path": "", "identity_lora_why": f"download: {type(exc).__name__}"})
    return apply_identity(body, path)


# ---- cached-mode heads (FeatureTLDM on the body's final-norm hidden states, as training's BodyReader) ----------------------
def _tok_ids(tok, text: str, n: int) -> list:
    """The tokenizer's ids for text, cut to n (no padding), as train_sham2's donor encode(text, n) before padding."""
    if tok is None:
        ids = list(text.encode("utf-8"))
    elif callable(tok) and not hasattr(tok, "encode"):
        try:
            ids = list(tok(text, n))
        except TypeError:
            ids = list(tok(text))
    else:
        out = tok.encode(text)
        ids = list(getattr(out, "ids", None) or (out.get("ids") if isinstance(out, dict) else out) or [])
    return ids[:n]


def text_ids(tok, text: str, n: int) -> list:
    """= train_sham2.text_ids: pad (0) dropped, at most n, never empty."""
    return [i for i in _tok_ids(tok, text, n) if i][:n] or [0]


def loop_ids(tok, task: str, hist, n: int) -> list:
    """= train_sham2.loop_ids: task (first 64 chars -> 32 ids), a newline, then the TAIL of the terminal history."""
    t = text_ids(tok, task[:64], 32)
    h_text = "".join(f"$ {c}\n> {r}\n" for c, r in hist)
    h = text_ids(tok, h_text, 4096) if h_text else []
    room = n - len(t) - 1
    nl = text_ids(tok, "\n", 1)
    return t + nl + (h[-room:] if room > 0 else [])


class BodyFeatures:
    """Final-norm hidden states of the live body for one id list (its own length, no padding), as train_sham2.BodyReader.
    The hook lives only for the call; the body and its weights (identity LoRA included) are used as they are."""

    def __init__(self, body):
        self.body = body
        self.d = int(body.cfg.d_model)

    def feats(self, ids: list, n: int):
        import torch
        got = []
        handle = self.body.final_norm.register_forward_hook(lambda mod, inp, out: got.append(out))
        try:
            dev = next(self.body.parameters()).device
            with torch.no_grad():
                self.body(torch.tensor([list(ids[:n]) or [0]], device=dev))
        finally:
            handle.remove()
        h = got[-1][0].float().cpu()
        out, pad = torch.zeros(1, n, self.d), torch.ones(1, n, dtype=torch.bool)
        out[0, :len(h)] = h
        pad[0, :len(h)] = False
        return out, pad


def head_generate_opts(cfg: dict) -> dict:
    """The inference options that recovered 1139 tok/s on the small writer (docs/experiments/TLDM_WRITER_SPEED_NOTES.md, #1125):
    int8 is applied in build_feature_head; here we use the same early-exit schedule the held-out gate accepted with identical text
    (parallel 0.7, end_exit, mean ~2 passes instead of the default 10). cfg / SHAM_TLDM_PARALLEL may override; 0 turns parallel off."""
    par = os.environ.get("SHAM_TLDM_PARALLEL", "")
    return {
        "steps": int(cfg.get("diffusion_steps", 10)),
        "confident": float(cfg.get("confident", 0.0)),
        "end_exit": bool(cfg.get("end_exit", True)),
        "parallel": float(par if par != "" else cfg.get("parallel", 0.7)),
    }


def _fast_head(head, cfg: dict | None = None):
    """Quantise the T-LDM head for inference (int8 of every Linear, cached latent K/V): this is what made the writer jump from 67 to 1139 tok/s.
    Off with SHAM_TLDM_FAST=0 or cfg fast=0. The frozen reader (MiniLM or the live body) is left in its own format."""
    flag = os.environ.get("SHAM_TLDM_FAST", "")
    if str((cfg or {}).get("fast", flag if flag != "" else "int8")).strip().lower() in ("0", "off", "false", "no", "fp32"):
        return head
    try:
        from sham_tldm.fast import fast_inference
        return fast_inference(head, "int8")
    except Exception as exc:  # noqa: BLE001 - keep serving in fp32; status / the log say why
        print(f"sham_tldm_serve: int8 fast path not applied ({type(exc).__name__}: {str(exc)[:120]})", flush=True)
        return head


def build_feature_head(state: dict, cfg: dict, d_in: int, block: int):
    """Rebuild a FeatureTLDM(d_in=body width, d=head_d) from its state dict; every tensor must match (strict)."""
    from sham_tldm.donor import FeatureTLDM
    pw = state.get("proj.weight")
    if pw is None:
        raise RuntimeError("head has no proj.* input layer (not a cached-mode FeatureTLDM head)")
    if int(pw.shape[1]) != int(d_in):
        raise RuntimeError(f"head reads width {int(pw.shape[1])}, the body has {d_in}")
    head = FeatureTLDM(d_in=int(d_in), d=int(pw.shape[0]), latents=int(cfg.get("latents", 16)), think_steps=int(cfg.get("think_steps", 5)), block=int(block),
                       writer_layers=int(cfg.get("writer_layers", 3)), heads=int(cfg.get("heads", 4)))
    head.load_state_dict(state, strict=True)
    head.eval()
    return _fast_head(head, cfg)


UNFILLED_SLOT = re.compile(r"@[A-Z]\d")
NO_STEP_REPLY = "تعذّر عليّ تحديد أمر مناسب لهذا الطلب."
GAVE_UP_REPLY = "I could not finish within the allowed number of steps."
HEAD_FAILURE_REPLIES = frozenset({NO_STEP_REPLY, GAVE_UP_REPLY})

# Tests may set this to (body, tok, message, hist, session, messages=None) -> (text, extra_steps).
# The live path leaves it None and answers with the Sham Pro body (qwen3_chat_messages), never the lines above.
body_answer_hook = None


def is_head_failure(reply: str) -> bool:
    """True when the command-only head produced nothing the user may see.

    Live 2026-11-24/30: on ordinary questions (and some computer tasks) the loop head wrote an unfilled
    slot or no `$` command, and make_feature_writer / drive returned NO_STEP_REPLY or GAVE_UP_REPLY as
    the user-facing `text`. That is a head failure, not an answer. It is not a cached user reply: the
    string is a constant in this file. Public generate_chat never auto-enters T-LDM; generate_tldm and
    any client that calls it still used to surface the line.
    """
    text = str(reply or "").strip()
    if not text or text in HEAD_FAILURE_REPLIES:
        return True
    return bool(UNFILLED_SLOT.search(text))


def _head_took_computer_turn(hist) -> bool:
    """True when this turn already ran (or attempted) a command / tool — not the protocol hint."""
    for item in hist or []:
        if isinstance(item, (list, tuple)) and item and not str(item[0]).startswith("@tool protocol"):
            return True
    return False


def needs_body_answer(reply: str, hist=None) -> bool:
    """Ordinary conversation and any head failure go to the body. A readable final line after a
    command or tool the head already ran may stand (the head finished a computer turn)."""
    if is_head_failure(reply):
        return True
    return not _head_took_computer_turn(hist)


# Live #1534: CN hung generate_tldm for 300s on «اشرح لي كيف أرتّب مجلد…» because the command-only
# head still entered drive() and ran (or timed out) shell commands, then held the Studio lock so
# the following cases also timed out. International finished the same long question as a body
# answer when the head did not stall. Conversation must not enter the head.
CONVERSATION_TURN = re.compile(
    r"(?is)"
    r"^\s*(?:مرحبا|أهلا|اهلا|السلام\s+عليكم|hi\b|hello\b|hey\b)"
    r"|(?:^|[\s،,])(?:اشرح|وضّح|وضح|explain)\b"
    r"|(?:ما\s+اسمي|اسمي\s+\S)"
    r"|^\s*(?:ما|من|كيف|هل|لماذا|أين|متى)\s"
    r"|^\s*(?:what|who|why|where|when)\b"
    r"|^\s*how(?:\s+do|\s+can|\s+to)\b"
)


def is_conversation_turn(message: str) -> bool:
    """True when the last user turn is ordinary chat (greeting, a question, an explanation),
    not a request to run a command on the model's computer. «how many files are in this folder?»
    is not a conversation turn: it goes to the head."""
    return bool(CONVERSATION_TURN.search(str(message or "")))


def _hist_notes(hist) -> str:
    lines = []
    for item in hist or []:
        if not isinstance(item, (list, tuple)) or not item:
            continue
        cmd = str(item[0])
        if cmd.startswith("@tool protocol"):
            continue
        result = str(item[1]) if len(item) > 1 else ""
        lines.append(f"$ {cmd}\n{result}")
    return "\n".join(lines)[:6000]


def _studio_body_paths() -> None:
    _on_path()
    for pth in (HERE / "sham_small", HERE.parent / "colab" / "sham_small"):
        s = str(pth)
        if pth.is_dir() and s not in sys.path:
            sys.path.insert(0, s)


def _body_chat(body, tok, messages: list, max_new: int = 128, temperature: float = 0.6) -> str:
    if body is None or tok is None:
        return ""
    _studio_body_paths()
    from sham_studio_chat import qwen3_chat_messages
    return str(qwen3_chat_messages(body, tok, messages, max_new, temperature=temperature) or "").strip()


def answer_from_body(body, tok, message: str, hist, session: str = "default", messages=None, max_new: int = 128) -> tuple[str, list]:
    """The Sham Pro body writes the user-facing answer. Head failure lines are never returned.

    Plain chat only, with the full conversation and any command results. The first live deploy
    after #1528 hung generate_tldm for 300s when a long «رتّب المجلد» question entered an
    embedded tool loop (and held the Studio lock, so the next case also timed out). A tool-loop
    first generate that saw only the last user turn also answered «ما اسمي؟» without «سارة».
    Computer tasks the head already commanded keep those results in the prompt; the native
    terminal smoke covers computer_run itself.
    """
    hook = body_answer_hook
    if callable(hook):
        try:
            out = hook(body, tok, message, hist, session, messages=messages, max_new=max_new)
        except TypeError:
            try:
                out = hook(body, tok, message, hist, session, messages=messages)
            except TypeError:
                out = hook(body, tok, message, hist, session)
        if isinstance(out, tuple) and len(out) == 2:
            return str(out[0] or "").strip(), list(out[1] or [])
        return str(out or "").strip(), []

    notes = _hist_notes(hist)
    user = str(message or "")
    if notes:
        user = (
            f"{user}\n\n"
            "نتائج أوامر نُفّذت على حاسوبي في هذا الدور (استخدمها في الجواب إن لزم):\n"
            + notes
        )
    msgs = []
    if isinstance(messages, list) and messages:
        for item in messages:
            if isinstance(item, dict) and item.get("role") in ("user", "assistant") and isinstance(item.get("content"), str):
                msgs.append({"role": item["role"], "content": item["content"]})
        if msgs and msgs[-1]["role"] == "user":
            msgs[-1] = {"role": "user", "content": user}
        else:
            msgs.append({"role": "user", "content": user})
    else:
        msgs = [{"role": "user", "content": user}]

    n = max(16, min(int(max_new or 128), 128))
    temp = 0.6
    if len(str(message or "").strip()) <= 60:
        # a short question gets a short, steady answer (live 2026-12-11: «ما تاريخ اليوم؟» was answered, then followed by an unrelated prayer up to the token limit)
        n, temp = min(n, 64), 0.3
    try:
        text = _body_chat(body, tok, msgs, n, temperature=temp)
    except Exception:
        text = ""
    if is_head_failure(text):
        text = notes  # a dump of what actually ran, never the apology
    return str(text or "").strip(), []


def make_feature_writer(body, tok, cfg: dict, heads: dict, reader=None):
    """writer(task, hist) -> "$ <command>" or the reply, from the cached-mode heads.

    loop_seed* (the agent-loop head, trained on task + terminal history with argument slots) drives the loop when present.
    Without it, the single-command writer head writes one command, and the next step returns its result."""
    import augment as AUG
    from sham_tldm.model import decode_bytes
    reader = reader or BodyFeatures(body)          # reader: a small frozen reader (MiniLM) instead of the live body, when the head was trained on its features
    lk = loop_key(heads)
    loop = build_feature_head(heads[lk], cfg, reader.d, int(cfg.get("loop_block", 64))) if lk else None
    single = build_feature_head(heads["writer"], cfg, reader.d, int(cfg.get("block", 32))) if isinstance(heads.get("writer"), dict) else None

    def write(head, ids, n):
        t0 = time.perf_counter()
        h, pad = reader.feats(ids, n)
        opts = head_generate_opts(cfg)
        out, _ = head.generate(h, pad, **opts)
        ms = (time.perf_counter() - t0) * 1000
        text = decode_bytes(out[0].tolist())
        print(f"sham_tldm_serve: wrote in {ms:.0f} ms (fast={getattr(head, 'fast_mode', '')} parallel={opts['parallel']})", flush=True)
        return text

    def writer(task, hist):
        pairs = [(str(x[0]), str(x[1])) for x in (hist or []) if isinstance(x, (list, tuple)) and len(x) >= 2]
        if loop is not None:
            dt, _, slots = AUG.delex(task or "")
            dh = [(AUG.apply_slots(c, slots), AUG.apply_slots(r, slots)) for c, r in pairs]
            n = int(cfg.get("loop_in_len", 96))
            out = AUG.relex(write(loop, loop_ids(tok, dt, dh, n), n), slots)
            # live 2026-11-24: «شغّل الأمر echo SHAM_OK» -> the head wrote "$ echo @T1" (a slot the task never had: it was trained on templated tasks
            # with tokens like ZX7Q-4821) and replied «الخرج: @T1». A command or reply still holding a slot invents its argument: it is not run.
            if UNFILLED_SLOT.search(out or ""):
                return NO_STEP_REPLY
            return out
        if pairs:
            return pairs[-1][1].strip() or "Done."
        n = int(cfg.get("in_len", 64))
        cmd = write(single, text_ids(tok, task or "", n), n).strip()
        return cmd if cmd.startswith("$ ") else "$ " + cmd

    writer.hints = False          # trained on the bare task: no extra context is appended to it
    writer.mode = "loop" if loop is not None else "writer"
    return writer


# ---- the small frozen reader (owner 2026-11-30: "we reached 1139 tok/s and lost it"): the head reads with paraphrase-multilingual-MiniLM instead of the live 2 B body -------------
MINILM_HEAD_FILE = "sham2_minilm_head.pt"
MINILM_REPO = os.environ.get("SHAM_TLDM_MINILM_REPO", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")
_MINILM: dict = {"err": "", "on": False}


class _MiniFeatures:
    """BodyFeatures' interface (d, feats(ids, n)) over MiniLMReader (feats(list_of_id_lists, n)); one id list in, ((1, n, d), pad mask) out."""

    def __init__(self, reader):
        self.reader = reader
        self.d = int(reader.d)

    def feats(self, ids: list, n: int):
        return self.reader.feats([list(ids)], n)


def _minilm_dir() -> Path:
    dest = Path("/mnt/workspace/sham_minilm") if Path("/mnt/workspace").is_dir() else HERE / "minilm"
    need = ("config.json", "tokenizer.json")
    if all((dest / f).is_file() for f in need) and any(dest.glob("*.safetensors")):
        return dest
    dest.mkdir(parents=True, exist_ok=True)
    errors = []
    try:
        from huggingface_hub import snapshot_download as hf_dl
        hf_dl(repo_id=MINILM_REPO, local_dir=str(dest), allow_patterns=["config.json", "model.safetensors", "tokenizer.json", "tokenizer_config.json", "sentencepiece.bpe.model", "special_tokens_map.json"])
    except Exception as exc:  # noqa: BLE001
        errors.append(f"hf:{type(exc).__name__}:{str(exc)[:100]}")
        try:
            from modelscope import snapshot_download as ms_dl
            got = Path(ms_dl(MINILM_REPO, local_dir=str(dest)))
            if got != dest:
                import shutil
                shutil.copytree(got, dest, dirs_exist_ok=True)
        except Exception as exc2:  # noqa: BLE001
            errors.append(f"ms:{type(exc2).__name__}:{str(exc2)[:100]}")
    if not (all((dest / f).is_file() for f in need) and any(dest.glob("*.safetensors"))):
        raise RuntimeError("the MiniLM reader could not be fetched (" + " | ".join(errors) + ")")
    return dest


def _minilm_sig(ckpt_path: Path) -> str:
    try:
        cand = Path(ckpt_path).parent / MINILM_HEAD_FILE
        if not cand.is_file():
            cand = next(iter(sorted(Path(ckpt_path).parent.rglob(MINILM_HEAD_FILE))), cand)
        st = cand.stat()
        return f"{st.st_size}:{int(st.st_mtime)}"
    except Exception:  # noqa: BLE001
        return ""


def minilm_head(ckpt_path: Path) -> dict | None:
    """The head trained on MiniLM features (sham2_minilm_head.pt, next to the main head file), or None. Never raises: the body-reader head keeps serving."""
    try:
        cand = Path(ckpt_path).parent / MINILM_HEAD_FILE
        if not cand.is_file():
            cand = next(iter(sorted(Path(ckpt_path).parent.rglob(MINILM_HEAD_FILE))), None) or cand
        if not cand.is_file():
            _MINILM.update(on=False, err="")
            return None
        payload = read_payload(cand)
        if str(payload.get("reader") or "") != "minilm":
            raise RuntimeError("sham2_minilm_head.pt is not a MiniLM-reader head")
        return payload
    except Exception as exc:  # noqa: BLE001
        _MINILM.update(on=False, err=f"{type(exc).__name__}: {str(exc)[:160]}")
        return None


def make_minilm_writer(payload: dict):
    """writer(task, hist) with the head on MiniLM features: reading is ~tens of ms instead of the body's seconds. The ids are MiniLM's own (the head was trained on them)."""
    from tokenizers import Tokenizer
    from sham_tldm.minilm_reader import MiniLMReader
    donor = _minilm_dir()
    tk = Tokenizer.from_file(str(donor / "tokenizer.json"))
    reader = _MiniFeatures(MiniLMReader(str(donor), threads=int(os.environ.get("SHAM_TLDM_READER_THREADS", "2"))))
    cfg = payload.get("cfg") or {}
    import torch
    writer = make_feature_writer(None, tk, cfg, payload["heads"], reader=reader)
    inner = writer

    def run(task, hist):
        with torch.no_grad():
            return inner(task, hist)
    run.hints, run.mode = inner.hints, inner.mode
    _MINILM.update(on=True, err="")
    return run


def build_chat(body, tok, ckpt_path: Path, confirm=None, memory_root: Path | None = None):
    _on_path()
    from serve_adapter import TLDMChat
    from sham_binding import ShamEmbeddedBackend

    payload = read_payload(ckpt_path)
    cfg = payload.get("cfg") or {}
    if isinstance(payload.get("heads"), dict):
        # the head was trained on the body WITH the identity LoRA: make sure the live body has it (no-op when startup applied it)
        apply_identity(body, ckpt_path, payload)
        writer = None
        mini = minilm_head(ckpt_path)
        if mini is not None:
            try:
                writer = make_minilm_writer(mini)
                cfg = mini.get("cfg") or cfg
            except Exception as exc:  # noqa: BLE001
                _MINILM.update(on=False, err=f"{type(exc).__name__}: {str(exc)[:160]}")       # the body-reader head below keeps serving; the status says why
                writer = None
        if writer is None:
            writer = make_feature_writer(body, tok, cfg, payload["heads"])
    else:
        writer = make_writer(body, tok, cfg, payload["head_and_adapters"])

    def backend_factory(session: str):
        return ShamEmbeddedBackend(session, model_id="sham_v2")

    memory_factory = None
    if memory_root is not None:
        try:
            from store import memory_for

            def memory_factory(session: str):
                return memory_for(str(memory_root), "sham_v2", session)
        except Exception:
            memory_factory = None
    return TLDMChat(writer, backend_factory, max_steps=int(cfg.get("max_steps", 5)), confirm=confirm, memory_factory=memory_factory, verify=None)


# Process-local cache: the file path we successfully opened (the writer still snapshotted per call).
_LOADED: dict = {}


def load_chat(body, tok, token: str | None = None, confirm=None):
    """-> (chat, error_text). error_text is set when the head cannot be used; chat is then None."""
    path = download_head(token)
    if path is None:
        # download_head calls the hub (snapshot_download) on every request, and a transient hub error ("Failed to check existence of
        # repo", common right after a deploy) returns None. A head already loaded in this process keeps serving: before 2026-11-25 such a
        # hiccup switched Sham Pro's T-LDM off (missing_message) until the Studio was restarted, although the head was in memory.
        if _LOADED.get("chat") is not None:
            return _LOADED["chat"], ""
        return None, missing_message()
    key = str(path) + "|" + _minilm_sig(path)            # a MiniLM head published later (a new sibling file) must be picked up without restarting the Studio
    if _LOADED.get("path") == key and _LOADED.get("chat") is not None:
        return _LOADED["chat"], ""
    try:
        mem = Path(os.environ.get("SHAM_TLDM_MEMORY") or (Path("/mnt/workspace/sham2_tldm_memory") if Path("/mnt/workspace").is_dir() else (HERE / "tldm_memory")))
        chat = build_chat(body, tok, path, confirm=confirm, memory_root=mem)
    except Exception as exc:
        return None, load_fail_message(f"{type(exc).__name__}: {exc}")
    _LOADED.clear()
    _LOADED.update(path=key, chat=chat)
    try:                                                    # terminal mesh node (sham_mesh_node.py); a no-op offline or with SHAM_MESH=0
        import sham_mesh_node
        sham_mesh_node.attach(chat)
    except Exception:
        pass
    return chat, ""


class ApprovalNeeded(Exception):
    """A sensitive command is paused for that chat's allow/deny; it was not run and no sandbox was used."""

    def __init__(self, cmd: str, question: str, hist: list):
        super().__init__(question)
        self.cmd = cmd
        self.question = question
        self.hist = list(hist)


class ToolRequested(Exception):
    """T-LDM asked Sham's app to run one existing read-only tool and return its result."""

    def __init__(self, name: str, arguments: dict, hist: list):
        super().__init__(name)
        self.name = name
        self.arguments = dict(arguments)
        self.hist = list(hist)


TLDM_READ_TOOLS = {
    "web_search", "fetch_page", "deep_research",
    "github_list_files", "github_read_file", "github_read_files",
    "github_search_code", "github_repo_scan", "github_prs", "github_ci",
}
WEB_TASK = re.compile(
    r"(?:جولة\s+بحث|ابحث|بحث|تصفح|فتّش|مصادر).{0,70}(?:الإنترنت|الانترنت|الويب|موقع|مواقع|صفحة|صفحات|الشيفرة|الأكواد)|"
    r"(?:الإنترنت|الانترنت|الويب).{0,70}(?:بحث|ابحث|تصفح)|"
    r"\b(?:search|browse|research).{0,60}\b(?:web|internet|website|online|sources|pages)\b",
    re.I,
)
WEB_TOOL_GUIDE = (
    'ابحث باستخدام $ @tool web_search {"query":"...","limit":6}؛ '
    'واقرأ الصفحة باستخدام $ @tool fetch_page {"url":"https://...","max_chars":20000}؛ '
    'ولبحث متعدد المصادر استخدم $ @tool deep_research {"question":"...","max_sources":6}؛ '
    'إذا كان GitHub متصلاً في هذا الحساب افحص المستودع بـ $ @tool github_repo_scan {"repo":"owner/name"}، '
    'واقرأ عدة ملفات بـ $ @tool github_read_files {"repo":"owner/name","paths":["README.md","src/file.ts"]}؛ '
    "إذا قالت نتيجة الأداة إن اتصال GitHub غير متاح فلا تدّع قراءة المستودع. انتظر نتيجة كل أداة ثم تابع، ولا تنفذ أي كتابة عبر هذا الجسر."
)

# Per-Studio-process pending approvals and tool requests, keyed by the T-LDM session.
_PENDING: dict = {}
_PENDING_TTL_S, _PENDING_MAX = 3600, 200
import threading as _threading
_PENDING_LOCK = _threading.Lock()


def _pending_put(sid: str, kind: str, key: str, rec: dict) -> None:
    """Several approvals / tool requests of ONE session can wait at the same time (review note #1198 §5.7): the table is keyed by session + kind + request, bounded, and expires."""
    now = time.time()
    with _PENDING_LOCK:
        for k in [k for k, v in _PENDING.items() if now - v.get("at", 0) > _PENDING_TTL_S]:
            _PENDING.pop(k, None)
        while len(_PENDING) >= _PENDING_MAX:
            _PENDING.pop(min(_PENDING, key=lambda k: _PENDING[k].get("at", 0)), None)
        _PENDING[f"{sid}\x00{kind}\x00{key}"] = dict(rec, at=now, kind=kind)


def _pending_take(sid: str, kind: str, key: str):
    """The waiting record, removed (used exactly once), or None. Another session can never take it."""
    with _PENDING_LOCK:
        return _PENDING.pop(f"{sid}\x00{kind}\x00{key}", None)


def _approval_question(cmd: str, reason: str) -> str:
    try:
        from approvals import question
        return question(cmd, reason)
    except Exception:
        return f"أمر على حاسوب شام برو الداخلي يحتاج موافقتك:\n`{cmd}` ({reason})"


def _flat(r) -> str:
    return ((r.out if getattr(r, "ok", False) else (getattr(r, "refused", None) or getattr(r, "out", "") or "")) or "").strip().replace("\n", " ")


def _denied(cmd: str, reason: str):
    class R:
        ok = False
        out = ""
        needs_confirmation = False
        refused = f"denied by the user: `{cmd}` was not run ({reason})"
    return R()


def _record_step(session: str, message: str, cmd: str, result, t0: float, owner: bool = False) -> None:
    """After the computer ran (or refused) a command: store one anonymised experience record.

    A verifier, when present, supplies verdict. Exit status alone is stored as unknown
    (not learned). This never blocks or changes work-time execution.
    """
    try:
        from sham_tldm_experience import record_command
        ok = bool(getattr(result, "ok", False))
        out = _flat(result)
        refused = str(getattr(result, "refused", "") or "")
        if refused.startswith("denied") or not ok:
            verdict = False
            rc = int(getattr(result, "code", 1) or 1)
        else:
            verdict = None
            rc = int(getattr(result, "code", 0) or 0)
        record_command(session or "anon", message, cmd, rc, stdout=out if ok else "", stderr="" if ok else (refused or out),
                       verdict=verdict, latency_s=max(0.0, time.time() - t0), source="owner" if owner else "user")
    except Exception:
        return


def drive(chat, session: str, message: str, hist=None, pending_cmd=None, approved=None, deny_list=None, owner: bool = False, pending_tool=None):
    """Hidden-terminal loop on Sham 2's existing embedded computer (ShamEmbeddedBackend / model_computer).

    Sensitive commands pause with ApprovalNeeded so THIS chat can allow or deny.
    Owner deny-list and writes outside the isolated workspace are hard-refused and
    cannot be overridden. The platform owner is exempt: their commands always run.
    Commands are never sent to a separate sandbox.
    """
    backend = chat.backend_factory(session)
    if owner:
        if hasattr(backend, "owner"):
            backend.owner = True
        if hasattr(backend, "deny_list"):
            backend.deny_list = []
    elif deny_list is not None and hasattr(backend, "deny_list"):
        backend.deny_list = list(deny_list)
    hist = list(hist or [])
    if WEB_TASK.search(message) and not any(str(item[0]).strip() == "@tool protocol" for item in hist if isinstance(item, (list, tuple)) and item):
        # A task-local instruction: T-LDM still decides whether to search, it only learns the tool syntax.
        hist.append(("@tool protocol", WEB_TOOL_GUIDE, True))
    if pending_tool:
        name, arguments, result, is_error = pending_tool
        tool_call = "@tool " + name + " " + json.dumps(arguments, ensure_ascii=False, sort_keys=True)
        value = ("error: " if is_error else "result: ") + str(result or "")
        hist.append((tool_call, value[:8000], not is_error))
    max_steps = int(getattr(chat, "max_steps", 5) or 5)
    hint_ctx = ""
    try:
        from sham_tldm_experience import evo_hints
        hint = evo_hints(message)
        hint_ctx = str((hint or {}).get("context") or "").strip()
    except Exception:
        hint_ctx = ""
    if pending_cmd:
        t0 = time.time()
        if approved:
            r = backend.run(pending_cmd, confirm=True)
            ok = bool(getattr(r, "ok", False)) and not str(getattr(r, "refused", "") or "").startswith("denied")
            hist.append((pending_cmd, _flat(r), ok))
            _record_step(session, message, pending_cmd, r, t0, owner=owner)
        else:
            r = _denied(pending_cmd, "denied by the user")
            hist.append((pending_cmd, _flat(r), False))
            _record_step(session, message, pending_cmd, r, t0, owner=owner)
    if not getattr(getattr(chat, "writer", None), "hints", True):
        hint_ctx = ""
    for _ in range(max_steps):
        asked = f"{message}\n{hint_ctx}" if hint_ctx else message
        text = str(chat.writer(asked, hist) or "").strip()
        candidate = text[2:].strip() if text.startswith("$ ") else text
        if candidate.startswith("@tool"):
            try:
                parts = candidate.split(" ", 2)
                if len(parts) != 3 or parts[0] != "@tool":
                    raise ValueError("format must be: $ @tool <name> <JSON object>")
                name = parts[1].strip()
                arguments = json.loads(parts[2])
                if not isinstance(arguments, dict):
                    raise ValueError("tool arguments must be a JSON object")
            except Exception as exc:
                hist.append(("@tool", "error: invalid tool request: " + str(exc)[:180], False))
                continue
            if name not in TLDM_READ_TOOLS:
                hist.append(("@tool " + name, "error: this tool is not available through T-LDM's read-only bridge", False))
                continue
            raise ToolRequested(name, arguments, hist)
        # The head writes commands only. A failure line, an unfilled slot, or empty text is not a
        # user answer: stop the loop so respond() can hand the turn to the body.
        if is_head_failure(text):
            return "", hist
        if not text.startswith("$ "):
            return text, hist
        cmd = text[2:].strip()
        t0 = time.time()
        r = backend.run(cmd)
        if getattr(r, "needs_confirmation", False):
            reason = getattr(r, "refused", None) or "needs approval"
            if isinstance(reason, str) and ": " in reason:
                reason = reason.split(": ", 1)[-1]
            raise ApprovalNeeded(cmd, _approval_question(cmd, reason), hist)
        hist.append((cmd, _flat(r), bool(getattr(r, "ok", False))))
        _record_step(session, message, cmd, r, t0, owner=owner)
    return GAVE_UP_REPLY, hist


def _parse_deny(raw) -> list:
    try:
        from approvals import parse_deny_list
        return parse_deny_list(raw)
    except Exception:
        if isinstance(raw, list):
            return [str(x) for x in raw]
        return [x.strip() for x in str(raw or "").splitlines() if x.strip() and not x.strip().startswith("#")]


def respond(
    body, tok, session: str, message: str, token: str | None = None, confirm=None,
    confirm_cmd: str = "", confirm_ok: bool = False, deny_list=None, owner: bool = False,
    resume_tool_name: str = "", resume_tool_arguments_json: str = "", resume_tool_result: str = "",
    resume_tool_error: bool = False, resume_tool_request_id: str = "",
    messages=None, max_new: int = 128,
) -> str:
    """Run or resume a T-LDM turn. `confirm` is accepted for compatibility but approvals
    go through confirm_cmd/confirm_ok so THIS chat's allow/deny UI can decide.

    The head sees `message` (the last user turn) and writes commands only. `messages` is the
    full conversation, used when the body writes the user-facing answer (ordinary chat, or
    any head failure). The apology lines are never returned as `text`.
    """
    chat, err = load_chat(body, tok, token=token, confirm=confirm)
    if err or chat is None:
        return error_json(err or missing_message())
    sid = session or "default"
    hist = None
    pending_cmd = None
    approved = None
    pending_tool = None
    deny = [] if owner else _parse_deny(deny_list)
    t0 = time.time()
    if resume_tool_name:
        pending = _pending_take(sid, "tool", resume_tool_request_id)
        if not pending or pending.get("tool") != resume_tool_name:
            return error_json("انتهت صلاحية طلب أداة البحث أو استُكمل من قبل أو لا يطابق الجلسة. لم تُنفَّذ أداة بديلة.")
        try:
            received_args = json.loads(resume_tool_arguments_json or "{}")
        except Exception:
            return error_json("تعذّر التحقق من معاملات أداة البحث.")
        if received_args != (pending.get("arguments") or {}):
            _pending_put(sid, "tool", resume_tool_request_id, pending)          # a wrong answer must not destroy the real request
            return error_json("معاملات استكمال أداة البحث لا تطابق الطلب الأصلي.")
        hist = list(pending.get("hist") or [])
        message = pending.get("message") or message
        pending_tool = (resume_tool_name, received_args, str(resume_tool_result or ""), bool(resume_tool_error))
    if confirm_cmd:
        pending = _pending_take(sid, "confirm", confirm_cmd)
        if not pending:
            return error_json("انتهت صلاحية طلب الموافقة أو لا يطابق الأمر المنتظر. لم يُنفَّذ الأمر، ولم يُستخدم صندوق معزول.")
        hist = list(pending.get("hist") or [])
        message = pending.get("message") or message
        pending_cmd = confirm_cmd
        approved = bool(confirm_ok)
    if not pending_cmd and not pending_tool and is_conversation_turn(message):
        try:
            body_text, extra_steps = answer_from_body(body, tok, message, [], session=sid, messages=messages, max_new=max_new)
        except Exception:
            body_text, extra_steps = "", []
        reply = str(body_text or "").strip()
        if is_head_failure(reply):
            reply = ""
        shown = []
        for item in extra_steps:
            if isinstance(item, dict) and item.get("command"):
                shown.append({"command": str(item.get("command") or "")[:300], "ok": item.get("ok", True) is not False, "result": str(item.get("result") or "")[:300]})
                if len(shown) >= 8:
                    break
        return json.dumps({"type": "text", "text": reply, "tldm": True, "computer": "model_computer", **({"computer_steps": shown} if shown else {}), **({"body": True} if reply else {})}, ensure_ascii=False)
    try:
        reply, done_hist = drive(chat, sid, message, hist=hist, pending_cmd=pending_cmd, approved=approved, deny_list=deny, owner=owner, pending_tool=pending_tool)
    except ApprovalNeeded as exc:
        _pending_put(sid, "confirm", exc.cmd, {"message": message, "hist": exc.hist, "cmd": exc.cmd, "question": exc.question})
        return json.dumps({
            "type": "confirm",
            "text": exc.question,
            "command": exc.cmd,
            "session": sid,
            "tldm": True,
            "computer": "model_computer",
        }, ensure_ascii=False)
    except ToolRequested as exc:
        request_id = secrets.token_hex(12)
        _pending_put(sid, "tool", request_id, {"id": request_id, "message": message, "hist": exc.hist, "tool": exc.name, "arguments": exc.arguments})
        return json.dumps({
            "type": "tool_request",
            "tool_name": exc.name,
            "tool_arguments": exc.arguments,
            "tool_request_id": request_id,
            "session": sid,
            "tldm": True,
            "computer": "model_computer",
        }, ensure_ascii=False)
    steps = [item for item in (done_hist or []) if isinstance(item, (list, tuple)) and item and not str(item[0]).startswith("@tool")]
    # 2026-11-24 live probe: on ordinary questions the head wrote broken commands («python3 -c "pornt iu…"», "range(@N1,@N2+1)") that failed in bash, and the turn
    # was still logged as a verified success, i.e. as a lesson for self-evolution. A turn is a success only when every command it ran succeeded.
    # Success is about the HEAD's own work, measured before the body takes over a failure.
    all_ok = all(bool(item[2]) if len(item) > 2 else True for item in steps)
    head_reply = reply
    extra_steps: list = []
    if needs_body_answer(head_reply, done_hist):
        try:
            body_text, extra_steps = answer_from_body(body, tok, message, done_hist, session=sid, messages=messages, max_new=max_new)
        except Exception:
            body_text, extra_steps = "", []
        if str(body_text or "").strip() and not is_head_failure(body_text):
            reply = body_text
        elif is_head_failure(head_reply):
            # Never leak the apology / step-limit line. Prefer a dump of what ran; otherwise empty text.
            reply = _hist_notes(done_hist)
        # else: keep readable head prose only as a last resort when the body produced nothing
    if is_head_failure(reply):
        reply = _hist_notes(done_hist)
    success = bool(head_reply) and not is_head_failure(head_reply) and all_ok and _head_took_computer_turn(done_hist)
    if steps:
        try:
            from sham_tldm_experience import log_episode
            log_episode(message, str(head_reply or ""), steps, success, time.time() - t0, verified=True, session=sid, source="owner" if owner else "user")
        except Exception:
            pass
    # what ran on the model's own computer this turn, so the app can show it as tool steps (it ran inside the Studio, the app never saw it): command, ok, a short result
    shown = [{"command": str(item[0])[:300], "ok": bool(item[2]) if len(item) > 2 else True, "result": str(item[1])[:300] if len(item) > 1 else ""} for item in steps[:8]]
    for item in extra_steps:
        if isinstance(item, dict) and item.get("command"):
            shown.append({"command": str(item.get("command") or "")[:300], "ok": item.get("ok", True) is not False, "result": str(item.get("result") or "")[:300]})
            if len(shown) >= 8:
                break
    return json.dumps({"type": "text", "text": str(reply or ""), "tldm": True, "computer": "model_computer", **({"computer_steps": shown} if shown else {}), **({"body": True} if needs_body_answer(head_reply, done_hist) and not is_head_failure(reply) and str(reply or "") != str(head_reply or "") else {})}, ensure_ascii=False)


def status_fields() -> dict:
    local = _find_local_head()
    head = str(_IDENTITY.get("identity_lora_path") or "") or (str(local) if local else "")
    return {
        "tldm": enabled(),
        "tldm_repo": repo_id(),
        "tldm_ckpt": str(local) if local else "",
        "tldm_head": bool(head),
        "tldm_loaded": bool(_LOADED.get("chat")),
        "identity_lora": bool(_IDENTITY.get("identity_lora")),
        "identity_lora_why": str(_IDENTITY.get("identity_lora_why") or ""),
        "identity_mode": "gated" if _IDENTITY.get("gated") else ("merged" if _IDENTITY.get("merged") else ("always" if _IDENTITY.get("identity_lora") else "off")),
        "tldm_mesh": _mesh_status(),
    }


def _mesh_status() -> dict:
    try:
        import sham_mesh_node
        return sham_mesh_node.status()
    except Exception as exc:
        return {"enabled": False, "error": type(exc).__name__}


if __name__ == "__main__":
    # Self-test: no network, no weights, no fallback.
    assert enabled() is False
    os.environ["SHAM_TLDM"] = "1"
    assert enabled() is True and requested(False) is True
    os.environ.pop("SHAM_TLDM", None)
    assert requested(True) is True and requested(False) is False
    assert DEFAULT_REPO in missing_message()
    assert "شام 1" in missing_message() and "تحويل صامت" in missing_message()
    err = json.loads(error_json(missing_message()))
    assert err["type"] == "error" and err["fallback"] == "none" and "شام 1" in err["text"]
    os.environ["SHAM_TLDM_CKPT"] = "/tmp/does-not-exist-sham2-head.pt"
    assert _find_local_head() is None
    os.environ.pop("SHAM_TLDM_CKPT", None)
    print("sham_tldm_serve self-test ok")
