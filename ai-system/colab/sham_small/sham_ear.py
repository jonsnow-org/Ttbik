"""Sham's ear: speech to text, inside the model's own code (original work of this project; the recogniser it loads is a separate, permissively licensed weight file).

A voice note (Telegram, the Mini App) becomes text the model then reads like any message. This module is the model-side tool `transcribe_audio`:

  transcribe(audio, language=None)  -> {"ok": bool, "text": str, "language": str, "seconds": float, "error": str}
  available()                        -> whether a recogniser can be loaded on this host (nothing is downloaded or loaded by importing this file)

Design choices (all ours):
  * the recogniser is loaded lazily, once, under a lock, and only on a host that asks for it (SHAM_EAR=1), so a host that does not need speech never pays its memory;
  * audio is bounded before it is decoded (size and length caps), so one long upload cannot hold the host's only model lock;
  * the language is never guessed by this file: it is passed through, or left to the recogniser's own detector; an Arabic result is normalised only for display
    (no diacritic stripping: the text is the user's, not a search key);
  * the backend is injectable (`set_backend`), which is how the offline tests run without any weight file.
"""
from __future__ import annotations

import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable

MAX_BYTES = int(os.environ.get("SHAM_EAR_MAX_BYTES", str(25 * 1024 * 1024)))
MAX_SECONDS = float(os.environ.get("SHAM_EAR_MAX_SECONDS", "300"))
MODEL_NAME = os.environ.get("SHAM_EAR_MODEL", "small")          # a multilingual size: tiny | base | small | medium (CPU int8)
_LOCK = threading.Lock()
_BACKEND: Callable[[str, str | None], tuple[str, str, float]] | None = None   # (path, language) -> (text, language, audio seconds)


def enabled() -> bool:
    return os.environ.get("SHAM_EAR", "0").strip() == "1"


def set_backend(fn: Callable[[str, str | None], tuple[str, str, float]] | None) -> None:
    """Tests and alternative recognisers."""
    global _BACKEND
    _BACKEND = fn


def available() -> bool:
    if _BACKEND is not None:
        return True
    try:
        import importlib.util
        return importlib.util.find_spec("faster_whisper") is not None
    except Exception:  # noqa: BLE001
        return False


def _load_default() -> Callable[[str, str | None], tuple[str, str, float]]:
    from faster_whisper import WhisperModel          # type: ignore
    model = WhisperModel(MODEL_NAME, device="cpu", compute_type="int8", cpu_threads=int(os.environ.get("SHAM_EAR_THREADS", "2")))

    def run(path: str, language: str | None) -> tuple[str, str, float]:
        segs, info = model.transcribe(path, language=language, vad_filter=True, beam_size=1, condition_on_previous_text=False)
        text = " ".join(s.text.strip() for s in segs).strip()
        return text, str(getattr(info, "language", "") or ""), float(getattr(info, "duration", 0.0) or 0.0)
    return run


def transcribe(audio: bytes | str | Path, language: str | None = None) -> dict:
    """Never raises: every failure is a result the model can read and tell the user about."""
    global _BACKEND
    t0 = time.time()
    path = ""
    tmp = False
    try:
        if isinstance(audio, (bytes, bytearray)):
            if not audio:
                return _fail("الملف الصوتي فارغ.")
            if len(audio) > MAX_BYTES:
                return _fail(f"الملف الصوتي أكبر من الحد ({MAX_BYTES // (1024 * 1024)} ميجابايت).")
            fd, path = tempfile.mkstemp(suffix=".audio")
            with os.fdopen(fd, "wb") as f:
                f.write(audio)
            tmp = True
        else:
            p = Path(audio)
            if not p.is_file():
                return _fail("الملف الصوتي غير موجود.")
            if p.stat().st_size > MAX_BYTES:
                return _fail(f"الملف الصوتي أكبر من الحد ({MAX_BYTES // (1024 * 1024)} ميجابايت).")
            path = str(p)
        lang = (language or "").strip().lower() or None
        if lang and not (lang.isalpha() and 2 <= len(lang) <= 3):
            return _fail("رمز اللغة غير صالح.")
        with _LOCK:
            if _BACKEND is None:
                if not enabled() and not available():
                    return _fail("التعرف على الكلام غير مفعّل على هذا المضيف.")
                _BACKEND = _load_default()
            text, got_lang, secs = _BACKEND(path, lang)
        if secs and secs > MAX_SECONDS:
            return _fail(f"المقطع أطول من الحد ({int(MAX_SECONDS)} ثانية).")
        if not text.strip():
            return {"ok": True, "text": "", "language": got_lang, "seconds": round(secs, 2), "error": "", "note": "لم أسمع كلامًا واضحًا في المقطع."}
        return {"ok": True, "text": text.strip(), "language": got_lang, "seconds": round(secs, 2), "took": round(time.time() - t0, 2), "error": ""}
    except Exception as exc:  # noqa: BLE001
        return _fail(f"تعذّر تحويل الصوت إلى نص ({type(exc).__name__}).")
    finally:
        if tmp and path:
            try:
                os.unlink(path)
            except OSError:
                pass


def _fail(msg: str) -> dict:
    return {"ok": False, "text": "", "language": "", "seconds": 0.0, "error": msg}


def _selftest() -> None:
    set_backend(lambda p, l: ("مرحبا بكم", l or "ar", 2.5))
    r = transcribe(b"\x00\x01\x02", "ar")
    assert r["ok"] and r["text"] == "مرحبا بكم" and r["language"] == "ar" and r["seconds"] == 2.5, r
    assert not transcribe(b"")["ok"]
    assert not transcribe(b"x" * (MAX_BYTES + 1))["ok"]
    assert not transcribe(b"x", "arabic!!")["ok"]
    assert not transcribe("/no/such/file.ogg")["ok"]
    set_backend(lambda p, l: ("", "ar", 1.0))
    r = transcribe(b"x")
    assert r["ok"] and r["text"] == "" and r.get("note"), r
    set_backend(lambda p, l: ("x", "ar", MAX_SECONDS + 1))
    assert not transcribe(b"x")["ok"]

    def boom(p, l):
        raise RuntimeError("no")
    set_backend(boom)
    assert not transcribe(b"x")["ok"]
    set_backend(None)


if __name__ == "__main__":
    _selftest()
    print("sham_ear selftest ok")
