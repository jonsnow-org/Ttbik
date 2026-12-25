"""Choose the next video topic: in demand, useful, evergreen enough to stay true, and new for the channel.

Signals (all free, no key): YouTube search suggestions for Arabic question seeds in the category (what people actually type),
and Google Trends daily searches for Arab countries (only technology/science items are used: news, politics, sports and people
stay out, they age fast and risk misinformation). The model turns the signals into candidate topics; code removes anything
already covered (history in the content-state release) and anything on the avoid list.
"""
from __future__ import annotations

import json
import random
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any

from llm import chat_json
from policy import channel_safe

# Channel pillars: subjects with steady Arabic search demand, that a short explainer can serve well and truthfully.
CATEGORIES: list[dict[str, Any]] = [
    {"id": "tech-tips", "ar": "حيل ونصائح تقنية للهاتف والكمبيوتر", "seeds": ["كيف اجعل الهاتف", "طريقة تسريع", "كيف احمي حسابي", "خاصية مخفية في"], "yt": "28"},
    {"id": "ai", "ar": "الذكاء الاصطناعي في الحياة اليومية", "seeds": ["كيف استخدم الذكاء الاصطناعي", "ما هو الذكاء الاصطناعي", "افضل استخدام لـ"], "yt": "28"},
    {"id": "science", "ar": "حقائق علمية مدهشة وأسئلة لماذا", "seeds": ["لماذا السماء", "لماذا نحلم", "كيف يعمل", "ماذا يحدث لو"], "yt": "27"},
    {"id": "space", "ar": "الفضاء والكون", "seeds": ["ماذا يوجد في", "كم يبعد", "كيف تكونت", "اسرار الفضاء"], "yt": "28"},
    {"id": "history", "ar": "التاريخ والحضارات وقصص الاختراعات", "seeds": ["قصة اختراع", "من اخترع", "تاريخ", "حضارة"], "yt": "27"},
    {"id": "money", "ar": "الوعي المالي والادخار الذكي (بلا نصائح استثمار)", "seeds": ["كيف ادخر", "طريقة تنظيم الراتب", "كيف اوفر", "ميزانية"], "yt": "27"},
    {"id": "productivity", "ar": "الإنتاجية وتطوير الذات والعادات", "seeds": ["كيف اركز", "كيف انظم وقتي", "عادات", "كيف اتخلص من"], "yt": "27"},
    {"id": "language", "ar": "اللغة العربية ومعلومات لغوية ممتعة", "seeds": ["معنى كلمة", "الفرق بين", "اصل كلمة", "اخطاء شائعة في"], "yt": "27"},
    {"id": "geography", "ar": "بلدان ومدن وعجائب الطبيعة", "seeds": ["اغرب دولة", "اكبر", "اعلى", "عجائب"], "yt": "27"},
    {"id": "body", "ar": "جسم الإنسان كيف يعمل (معلومات عامة لا نصائح طبية)", "seeds": ["كيف يعمل الدماغ", "لماذا نشعر", "ماذا يحدث للجسم عند", "حقائق عن جسم الانسان"], "yt": "27"},
]

# Kept out of the channel: they need a professional, change daily, or put monetization at risk.
AVOID = re.compile(
    r"(سياس|انتخاب|\bحرب\b|الحرب|\bجيش|حزب|\bالرئيس\b|\bرئيس\b|\bملك\b|\bأمير\b|طائف|مذهب|فتوى|\bحرام\b|\bحلال\b|\bدين\b|الدين\b|إباح|اباح|جنس|مخدر|سلاح|قمار|رهان|كازينو|"
    r"تداول|استثمار|ستثمر|عملة رقمية|عملات رقمية|كريبتو|بيتكوين|فوركس|اربح|ربح المال|\bعلاج|دواء|جرعة|سرطان|شفاء|تخسيس|ريجيم|"
    r"politic|election|\bwar\b|religio|casino|gambl|forex|crypto|bitcoin|invest|\bcure|\bdrug|\bdose|weight loss)",
    re.IGNORECASE,
)

UA = {"User-Agent": "Mozilla/5.0 (sham-ai-content-engine)"}


def _get(url: str, timeout: int = 20) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read()


def youtube_suggestions(seed: str) -> list[str]:
    """What people type on YouTube after `seed` (Arabic interface)."""
    url = "https://suggestqueries.google.com/complete/search?client=firefox&ds=yt&hl=ar&q=" + urllib.parse.quote(seed)
    try:
        data = json.loads(_get(url).decode("utf-8", "replace"))
        return [s for s in data[1] if isinstance(s, str)][:10]
    except Exception:  # noqa: BLE001 - a missing signal is not fatal
        return []


def google_trends(geos=("SA", "EG", "AE", "MA", "IQ")) -> list[str]:
    out: list[str] = []
    for geo in geos:
        try:
            root = ET.fromstring(_get(f"https://trends.google.com/trending/rss?geo={geo}"))
            out += [i.findtext("title") or "" for i in root.iter("item")][:15]
        except Exception:  # noqa: BLE001
            continue
    return [t for t in dict.fromkeys(out) if t and not AVOID.search(t)]


# Without a stock-video key (Pexels / Pixabay) only these pillars have enough free real footage (NASA, Wikimedia Commons).
FOOTAGE_FREE = {"space", "geography", "science"}


def usable_categories() -> list[dict[str, Any]]:
    import os
    if os.environ.get("PEXELS_API_KEY") or os.environ.get("PIXABAY_API_KEY"):
        return CATEGORIES
    return [c for c in CATEGORIES if c["id"] in FOOTAGE_FREE]


def pick_category(history: list[dict[str, Any]], rng: random.Random) -> dict[str, Any]:
    """The pillar used least recently (so the channel stays varied), ties broken at random."""
    cats = usable_categories()
    last_seen = {c["id"]: -1 for c in cats}
    for i, h in enumerate(history):
        if h.get("category") in last_seen:
            last_seen[h["category"]] = i
    order = sorted(cats, key=lambda c: (last_seen[c["id"]], rng.random()))
    return order[0]


def _norm(t: str) -> str:
    t = re.sub(r"[\u064B-\u0652\u0640]", "", t)  # tashkeel, tatweel
    t = re.sub(r"[إأآا]", "ا", t).replace("ة", "ه").replace("ى", "ي")
    return re.sub(r"[^\w]+", " ", t.lower()).strip()


def is_duplicate(topic: str, history: list[dict[str, Any]]) -> bool:
    a = set(_norm(topic).split())
    for h in history:
        b = set(_norm(h.get("topic", "")).split())
        if a and b and len(a & b) / max(1, min(len(a), len(b))) >= 0.7:
            return True
    return False


TOOL_PILLARS = {"tech-tips", "ai", "money", "productivity", "language", "body"}


def choose_topic(history: list[dict[str, Any]], seed: int | None = None, forced_category: str = "") -> dict[str, Any]:
    rng = random.Random(seed)
    cat = next((c for c in CATEGORIES if c["id"] == forced_category), None) or pick_category(history, rng)
    suggestions: list[str] = []
    for s in rng.sample(cat["seeds"], k=min(3, len(cat["seeds"]))):
        suggestions += youtube_suggestions(s)
    trends = google_trends() if cat["id"] in ("tech-tips", "ai", "science", "space") else []
    recent = [h.get("topic", "") for h in history[-60:]]
    tool_hint = ""
    if cat["id"] in TOOL_PILLARS and rng.random() < 0.4:  # some topics lead to one of our tools; most stay purely general
        try:
            from offers import catalog, topic_hint
            tool_hint = topic_hint(rng.sample(catalog(), k=min(14, len(catalog()))))
        except Exception:  # noqa: BLE001
            tool_hint = ""
    system = (
        "You plan videos for an Arabic YouTube channel of short, useful explainers (YouTube Shorts, about 50 seconds). "
        "Pick topics people really search for, that teach something true and lasting, that a narrator can explain clearly in 50 seconds, "
        "and that can be SHOWN with real video footage (nature, space, places, animals, the human body in motion, everyday objects), not abstract ideas. Never: politics, religion rulings, medical treatment or dosing, investing/trading/crypto, gambling, adult content, "
        "rumours, living people, breaking news, or promises of money. Answer in JSON."
    )
    user = (
        f"Pillar: {cat['ar']}\n"
        f"What people type on YouTube (search suggestions):\n- " + "\n- ".join(suggestions[:25] or ["(none)"]) + "\n"
        + (f"Trending searches in Arab countries today (use only if one fits the pillar and is evergreen):\n- " + "\n- ".join(trends[:25]) + "\n" if trends else "")
        + (f"Our own free tools and bots: {tool_hint}. If one of them fits this pillar naturally, make the FIRST topic a genuinely useful "
           "explainer on the task that tool helps with (teach the task itself, never an advert).\n" if tool_hint else "")
        + "Topics the channel already covered (do not repeat or rephrase them):\n- " + "\n- ".join(recent or ["(none yet)"]) + "\n\n"
        "Propose 5 different topics in Arabic. For each: a precise topic (one line), why people search it (one line), and a Wikipedia search phrase in English "
        "that would find a factual reference for it. "
        'Return JSON: {"topics": [{"topic": "...", "why": "...", "wiki": "..."}]}'
    )

    def validate(obj: Any) -> None:
        if not isinstance(obj, dict) or not isinstance(obj.get("topics"), list) or not obj["topics"]:
            raise ValueError("bad topics JSON")

    obj, model = chat_json(system, user, temperature=0.9, max_tokens=1500, validate=validate)
    for t in obj["topics"]:
        topic = str(t.get("topic", "")).strip()
        if not topic or AVOID.search(topic) or not channel_safe(topic) or is_duplicate(topic, history):
            continue
        return {"category": cat["id"], "categoryAr": cat["ar"], "ytCategory": cat["yt"], "topic": topic,
                "why": str(t.get("why", "")), "wiki": str(t.get("wiki", "")), "signals": suggestions[:10], "topicModel": model}
    raise RuntimeError("every proposed topic was a duplicate or off-limits")
