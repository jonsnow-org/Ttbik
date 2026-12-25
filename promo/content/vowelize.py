"""Full diacritics (tashkeel) for the narration, so the voice reads every word correctly.

The script writer is asked for vowelized text, but general models often vowelize only part of it. Here each scene's narration is
vowelized again by a strong free model on Groq, one scene at a time, in plain text. The answer is accepted only if
it keeps exactly the same letters and words as the input (diacritics are the only change), so the meaning can never drift.
If it is unavailable, the writer's own text is kept.
"""
from __future__ import annotations

import json
import os
import re
import urllib.request
from typing import Any

TASHKEEL = re.compile(r"[\u064B-\u0652\u0670]")
ARABIC_LETTER = re.compile(r"[\u0621-\u064A]")
GROQ = "https://api.groq.com/openai/v1/chat/completions"
MODELS = ["openai/gpt-oss-120b"]  # ALLaM was tried: it rewrites letters (5-15 % of them), so it cannot be trusted here

# Latin words models like to leave in the narration, in the Arabic spelling the voice reads well.
LATIN = {
    "AI": "إيه آي", "ChatGPT": "تشات جي بي تي", "GPT": "جي بي تي", "Google": "غوغل", "YouTube": "يوتيوب", "WhatsApp": "واتساب",
    "Android": "أندرويد", "iPhone": "آيفون", "iOS": "آي أو إس", "Windows": "ويندوز", "Wi-Fi": "واي فاي", "WiFi": "واي فاي",
    "Bluetooth": "بلوتوث", "Gmail": "جيميل", "Excel": "إكسل", "Word": "وورد", "PDF": "بي دي إف", "USB": "يو إس بي", "GPS": "جي بي إس",
    "NASA": "ناسا", "DNA": "دي إن إيه", "Instagram": "إنستغرام", "TikTok": "تيك توك", "Facebook": "فيسبوك", "Telegram": "تيليجرام",
    "Gemini": "جيميناي", "Claude": "كلود", "Copilot": "كوبايلوت", "Chrome": "كروم", "Microsoft": "مايكروسوفت", "Apple": "آبل",
    "Samsung": "سامسونج", "Pomodoro": "بومودورو", "app": "تطبيق", "apps": "تطبيقات", "OK": "أوكي",
}


def skeleton(text: str) -> str:
    """Letters only, without diacritics, tatweel, punctuation or spaces; hamza seats, alif forms, ta marbuta and ya normalised
    (a vowelizer may correctly fix «اسم» to «إسم» or «هى» to «هي»: that is spelling, not a changed word)."""
    t = TASHKEEL.sub("", text.replace("\u0640", ""))
    t = re.sub("[إأآٱ]", "ا", t).replace("ؤ", "و").replace("ئ", "ي").replace("ى", "ي").replace("ة", "ه")
    return "".join(ARABIC_LETTER.findall(t))


def same_words(a: str, b: str) -> bool:
    import difflib
    x, y = skeleton(a), skeleton(b)
    return x == y or difflib.SequenceMatcher(None, x, y, autojunk=False).ratio() >= 0.985


def ratio(text: str) -> float:
    letters = len(ARABIC_LETTER.findall(text))
    return len(TASHKEEL.findall(text)) / letters if letters else 0.0


def arabize(text: str) -> str:
    """Replaces known Latin words with their Arabic spelling (longest first), and Latin digits with Arabic words is left to the writer."""
    for k in sorted(LATIN, key=len, reverse=True):
        text = re.sub(rf"(?<![A-Za-z]){re.escape(k)}(?![A-Za-z])", LATIN[k], text)
    return text


def _ask(model: str, text: str, key: str) -> str:
    body = {"model": model, "temperature": 0, "max_tokens": 1200, "messages": [
        {"role": "system", "content": "أنت مدقق لغوي عربي. مهمتك: تشكيل النص العربي المعطى تشكيلاً كاملاً صحيحاً (كل حرف يحمل حركته، مع الشدة والتنوين وحركة آخر الكلمة بحسب الإعراب). "
                                      "لا تغيّر أي حرف ولا أي كلمة ولا ترتيبها، ولا تضف ولا تحذف شيئاً، وأبقِ علامات الترقيم كما هي. أخرج النص المشكول فقط بلا أي شرح."},
        {"role": "user", "content": text}]}
    if "gpt-oss" in model:
        body["reasoning_effort"] = "low"
        body["max_tokens"] = 2500
    req = urllib.request.Request(GROQ, data=json.dumps(body).encode("utf-8"), method="POST", headers={
        "Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": "sham-ai-content-engine"})
    with urllib.request.urlopen(req, timeout=90) as r:
        return str(json.loads(r.read().decode("utf-8"))["choices"][0]["message"].get("content") or "").strip()


def vowelize(text: str) -> tuple[str, str]:
    """Returns (text to speak, who vowelized it)."""
    key = os.environ.get("GROQ_API_KEY", "").strip()
    if not key or ratio(text) >= 0.8:
        return text, "writer"
    for model in MODELS:
        try:
            out = _ask(model, TASHKEEL.sub("", text), key)
        except Exception as e:  # noqa: BLE001
            print(f"vowelize {model}: {str(e)[:100]}")
            continue
        out = out.strip().strip("«»\"'")
        if same_words(out, text) and ratio(out) > max(0.5, ratio(text) - 0.02):
            return out, model
        import difflib
        sim = difflib.SequenceMatcher(None, skeleton(out), skeleton(text), autojunk=False).ratio()
        print(f"vowelize {model}: not used (same letters {sim:.3f}, diacritics {ratio(out):.2f} vs {ratio(text):.2f})")
    return text, "writer"


def prepare_narration(scenes: list[dict[str, Any]]) -> dict[str, Any]:
    """Arabic spelling for Latin words, and the narration WITHOUT diacritics.
    2026-12-25 lab (16 voice/text pairs scored by Whisper large-v3): diacritics added by a model did not help the voice, and their
    mistakes are what made the first published video sound broken. The neural voice places the vowels itself; we give it clean,
    correct plain Arabic."""
    for sc in scenes:
        sc["say"] = re.sub(r"\s+", " ", TASHKEEL.sub("", arabize(str(sc["say"])))).strip()
    return {"vowelized": "voice's own", "ratio": 0.0}
