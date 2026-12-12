"""
Sham Pro's picture engine on a CPU host (owner 2026-12-12: «لا، طوّر الحالي» after every picture in the bot ended on «تعذّر إنشاء الصورة»).

Why: the served body (Qwen3-4B) was never trained to write image tokens, and on the Oracle box (2 Ampere cores, no bf16 matmul) its PyTorch copy cannot even run
the token generator (mkldnn_matmul bf16 error in the host log). So a picture request had no working path at all.

What: a one-step distilled diffusion model (SDXS-512, open weights, about 1.5 GB on disk, float32 on the CPU) staged by the host beside the body
(SHAM_IMAGE_ENGINE_DIR). Sham Pro's own body turns the user's request (often Arabic) into a short English picture description, since the engine's text
encoder reads English, then the engine draws it in one step. The reply has the same shape as the token generator's ({"type": "image", "mime", "b64"}),
so the bot and the Mini App need no change. No directory staged = None (the caller keeps the old path).
"""

from __future__ import annotations

import base64
import io
import os
import re
import threading
import time

_PIPE = {"pipe": None}
_LOAD = threading.Lock()


def engine_dir() -> str:
    d = (os.environ.get("SHAM_IMAGE_ENGINE_DIR") or "").strip()
    return d if d and os.path.isfile(os.path.join(d, "model_index.json")) else ""


def _mostly_latin(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and sum(1 for c in letters if c.isascii()) >= 0.8 * len(letters)


_ASK = re.compile(r"^\s*(?:قم\s+ب|رجاءً?\s*|من\s+فضلك\s*)?(?:توليد|انشاء|إنشاء|رسم|ارسم|اصنع|ولّد|ولد|أنشئ|انشئ|اعمل|اريد|أريد)\s*(?:لي\s*)?(?:صورة|صوره|رسمة|رسمه)?\s*(?:لـ|ل)?\s*", re.I)


def subject(caption: str) -> str:
    """The thing to draw, without the request words («قم بتوليد صورة قطة» -> «قطة»)."""
    s = _ASK.sub("", (caption or "").strip())
    return s.strip(" .،!؟?") or (caption or "").strip()


def clean_prompt(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", " ", text or "", flags=re.S)
    text = text.strip().splitlines()[0] if text.strip() else ""
    text = re.sub(r"^(?:english\s+)?prompt\s*:\s*", "", text, flags=re.I).strip(" \"'`*")
    return text[:300]


def english_prompt(model, tokenizer, caption: str) -> str:
    """The body's own short English description of the requested picture; the subject itself when it is already English or the body fails."""
    what = subject(caption)
    if _mostly_latin(what):
        return what[:300]
    try:
        from sham_studio_chat import qwen3_chat_messages
        out = qwen3_chat_messages(model, tokenizer, [
            {"role": "system", "content": "Rewrite the user's picture request as one short English image prompt: the subject, the setting and a style. Write only the prompt, nothing else."},
            {"role": "user", "content": what},
        ], 48)
        prompt = clean_prompt(out)
        if prompt and _mostly_latin(prompt):
            return prompt
    except Exception as exc:  # noqa: BLE001
        print(f"sham_image_engine: prompt rewrite failed ({type(exc).__name__}: {str(exc)[:120]})", flush=True)
    return what[:300]


def _pipe():
    with _LOAD:
        if _PIPE["pipe"] is None:
            import torch
            from diffusers import AutoPipelineForText2Image
            torch.set_num_threads(max(1, int(os.environ.get("SHAM_IMAGE_THREADS", os.cpu_count() or 2))))
            p = AutoPipelineForText2Image.from_pretrained(engine_dir(), torch_dtype=torch.float32, safety_checker=None)
            p.set_progress_bar_config(disable=True)
            _PIPE["pipe"] = p
        return _PIPE["pipe"]


def render_png(prompt: str, size: int = 512, seed: int | None = None) -> bytes:
    import torch
    size = max(256, min(768, int(size) // 64 * 64))
    gen = torch.Generator().manual_seed(int(seed if seed is not None else time.time_ns() % 2_147_483_647))
    with torch.inference_mode():
        img = _pipe()(prompt[:400], num_inference_steps=1, guidance_scale=0.0, height=size, width=size, generator=gen).images[0]
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def image_result(model, tokenizer, caption: str) -> dict | None:
    """The picture for this request, or None when no engine is staged."""
    if not engine_dir():
        return None
    t0 = time.time()
    prompt = english_prompt(model, tokenizer, caption)
    png = render_png(prompt, int(os.environ.get("SHAM_IMAGE_SIZE", "512")))
    print(f"sham_image_engine: drew «{prompt[:80]}» in {time.time() - t0:.1f}s", flush=True)
    return {"type": "image", "mime": "image/png", "b64": base64.b64encode(png).decode(), "engine": "sdxs", "prompt": prompt}
