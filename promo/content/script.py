"""Write one video: a grounded, original Arabic script split into scenes, plus YouTube metadata.

Grounding: the topic's Wikipedia article (Arabic first, then English) is fetched through the public API and given to the
model as the only source of facts; numbers, dates and names must come from it or be left out. The article is cited in the
description. This keeps the channel truthful and its content original (our own words, our own visuals), which is what
YouTube asks of channels in its Partner Programme.
"""
from __future__ import annotations

import json
import random
import re
import urllib.parse
import urllib.request
from typing import Any

from llm import chat_json
from topics import AVOID
from policy import blocked_part

UA = {"User-Agent": "sham-ai-content-engine (educational videos)"}
TASHKEEL = re.compile(r"[\u064B-\u0652\u0670]")
ARABIC = re.compile(r"[\u0600-\u06FF]")
EARNINGS = re.compile(r"(اربح|اكسب)\s+(المال|أموال|دخل)|أرباح\s*مضمونة|دخل\s*(يومي|شهري)|guaranteed\s+(profit|income)|make\s+money", re.I)


def _json(url: str) -> Any:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25) as r:
        return json.loads(r.read().decode("utf-8"))


def _article(lang: str, title: str) -> str:
    page = _json(f"https://{lang}.wikipedia.org/w/api.php?action=query&prop=extracts&explaintext=1&exsectionformat=plain&format=json&redirects=1&titles=" + urllib.parse.quote(title))
    return next(iter(page["query"]["pages"].values())).get("extract", "")


def _keywords(text: str) -> set[str]:
    t = TASHKEEL.sub("", text.lower())
    t = re.sub(r"[إأآ]", "ا", t).replace("ة", "ه")
    stop = {"كيف", "لماذا", "ماذا", "متى", "اين", "هل", "ما", "هو", "هي", "في", "من", "على", "عن", "الى", "او", "و", "the", "of", "and", "how", "why", "what", "a", "in", "to", "is"}
    return {re.sub(r"^(ال|وال|بال)", "", w) for w in re.findall(r"[\w]{3,}", t) if w not in stop}


ADULT = re.compile(r"penile|penis|sexual|erotic|erection|porn|genital|vagina|orgasm|نكاح|جنسي|جنسية|انتصاب|القضيب|المهبل", re.I)


def _relevant(text: str, title: str, *queries: str) -> bool:
    """The article must really be about the topic: at least two topic words appear in its title or its opening, and it is never about
    an adult subject (a word shared by chance once matched an article that has no place in an educational video)."""
    if ADULT.search(title) or ADULT.search(text[:1500]):
        return False
    body = _keywords(title + " " + text[:800])
    want = set().union(*(_keywords(q) for q in queries if q))
    return len(want & body) >= min(2, len(want))


def wikipedia_context(query: str, topic: str) -> dict[str, str]:
    """Best matching article: the English search phrase first (precise), its Arabic version when there is one, else Arabic search.
    An article that is not about the topic is never used (a wrong reference is worse than none)."""
    empty = {"lang": "", "title": "", "url": "", "text": ""}

    def pack(lang: str, title: str, text: str) -> dict[str, str]:
        return {"lang": lang, "title": title, "url": f"https://{lang}.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_")), "text": text[:2800]}

    try:
        if query:
            s = _json("https://en.wikipedia.org/w/api.php?action=query&list=search&format=json&srlimit=3&srsearch=" + urllib.parse.quote(query))
            for hit in s.get("query", {}).get("search", []):
                en_title = hit["title"]
                en_text = _article("en", en_title)
                if len(en_text) < 400 or not _relevant(en_text, en_title, query):
                    continue
                ll = _json("https://en.wikipedia.org/w/api.php?action=query&prop=langlinks&lllang=ar&format=json&redirects=1&titles=" + urllib.parse.quote(en_title))
                links = next(iter(ll["query"]["pages"].values())).get("langlinks") or []
                if links:
                    ar_title = links[0]["*"]
                    ar_text = _article("ar", ar_title)
                    if len(ar_text) >= 600:
                        return pack("ar", ar_title, ar_text)
                return pack("en", en_title, en_text)
        s = _json("https://ar.wikipedia.org/w/api.php?action=query&list=search&format=json&srlimit=3&srsearch=" + urllib.parse.quote(topic))
        for hit in s.get("query", {}).get("search", []):
            text = _article("ar", hit["title"])
            if len(text) >= 400 and _relevant(text, hit["title"], topic):
                return pack("ar", hit["title"], text)
    except Exception:  # noqa: BLE001 - no reference: the writer stays with general knowledge and avoids exact numbers
        pass
    return empty


# the two formats: a Short (vertical, about a minute) and a long video (16:9, three to four minutes, the main YouTube feed)
FORMATS = {
    "short": {"scenes": (7, 9), "hard_scenes": (5, 11), "words": (125, 160), "hard_words": (90, 175), "secs": 65, "kind": "YouTube Shorts"},
    "long": {"scenes": (14, 18), "hard_scenes": (10, 20), "words": (430, 510), "hard_words": (300, 540), "secs": 210, "kind": "YouTube video"},
}
FMT = dict(FORMATS["short"])


def use_format(name: str) -> None:
    FMT.clear()
    FMT.update(FORMATS.get(name, FORMATS["short"]))


SYSTEM_T = """You write scripts for an Arabic educational {kind} channel called «شام AI».
Style: Modern Standard Arabic that sounds natural when spoken, warm and confident, like a good teacher; short sentences; no slang.
Structure ({s0} to {s1} scenes, {w0} to {w1} Arabic words of narration in total, about {secs} seconds):
1) a hook question or surprising fact in the first scene (under 12 words),
2) the explanation in clear steps or facts, one idea per scene, each adding something new: why it happens, a concrete example, what it means for the viewer,
3) a short memorable conclusion,
4) the last scene ends with the takeaway (the call to follow is added for you).
Language: correct, natural Modern Standard Arabic; every word must be a real word; no formulas, symbols, equations or Latin abbreviations.
Truth rules: use ONLY facts found in the reference text below or common general knowledge; never invent numbers, dates, studies or quotes;
if the reference does not support a claim, leave the claim out. The video must directly answer its title's question from start to end:
the reference is background only, and if it is about a side subject (for example leap seconds for «what if Earth stopped spinning»),
use only what fits and answer the real question from well-known science. Never drift to another subject. No medical, legal, religious-ruling or financial-investment advice. No promises of money.
Advertiser friendly: suitable for all ages; no profanity, no graphic violence or disasters shown for shock, no weapons, drugs, gambling or adult themes, no politics or current conflicts, no insults to any group, and never address children directly.
Original value: this is our own explanation, not a list read from an encyclopedia. Connect the facts into one story, give a comparison or everyday example of your own, and end the explanation with a short takeaway saying why it matters. Do not open every video the same way.
For every scene give:
- "say": the narration in clean, correct Arabic WITHOUT diacritics (a neural voice reads it; wrong diacritics make it sound broken), complete sentences ending with a full stop or question mark; write numbers as digits (e.g. 384,400 كيلومتر), never spelled out; no Latin letters (write brand names in Arabic letters, e.g. «واتساب»); end the last scene with exactly «تابع شام إيه آي ليصلك جديد كل يوم.»
- "headline": 1 to 4 Arabic words shown big on screen: the key fact or idea of this scene (never a label like «خاتمة» or «النتيجة» or «سؤال»).
- "footage": 2 to 3 English words naming REAL stock video footage that shows this scene's subject literally (something a camera can film: "ocean waves aerial", "honey bee flower", "city traffic night", "earth from space"). When the sentence has nothing filmable (a date, a name, a number), show the video's main subject instead. Never abstract ideas, people talking, text, icons, check marks, charts, screens with graphics or animations: always a real object, place, animal or action.
- "footage_alt": two other short English footage searches for the same scene, broader than the first.
- "visual": an English prompt for an illustration of this scene (used only if no footage exists): realistic, no text, no logos, no faces.
- "query": 2 to 3 English keywords for a real photo of the scene's subject (used only if no footage exists).
Also give: "subject_footage" (2 to 3 English words: the main filmable subject of the whole video, e.g. "giant sequoia tree"), "title" (YouTube title in Arabic, under 70 characters, curiosity + clarity, no clickbait lies, may end with one emoji),
"thumb" (2 to 4 Arabic words for the cover), "description" (2-3 Arabic sentences summarizing the video), "tags" (8-12 Arabic and English search tags),
"hashtags" (3 Arabic hashtags without spaces). Answer with JSON only."""


def system_prompt() -> str:
    return SYSTEM_T.format(kind=FMT["kind"], s0=FMT["scenes"][0], s1=FMT["scenes"][1], w0=FMT["words"][0], w1=FMT["words"][1], secs=FMT["secs"])


# the closing call, picked by the title (stable between the draft and the review); each keeps «تابع», which the picture picker looks for
OUTROS = (
    "تابع شام إيه آي ليصلك جديد كل يوم.",
    "إن أفادك هذا، تابع شام إيه آي.",
    "تابع شام إيه آي، فغداً سؤال جديد.",
    "للمزيد من هذه الأسئلة، تابع شام إيه آي.",
)


def _validate(obj: Any) -> None:
    from vowelize import arabize
    from voice import display_words
    if not isinstance(obj, dict):
        raise ValueError("not an object")
    scenes = obj.get("scenes")
    lo, hi = FMT["hard_scenes"]
    if not isinstance(scenes, list) or not (lo <= len(scenes) <= hi):
        raise ValueError(f"need {FMT['scenes'][0]} to {FMT['scenes'][1]} scenes in \"scenes\"")
    words = 0
    for s in scenes:
        for k in ("say", "headline", "footage"):
            if not str(s.get(k, "")).strip():
                raise ValueError(f"a scene is missing \"{k}\"")
        s["say"] = arabize(str(s["say"]))
        latin = re.findall(r"[A-Za-z][A-Za-z0-9.-]*", s["say"])
        if latin:
            raise ValueError(f"Latin letters in the narration ({', '.join(latin[:3])}): write them in Arabic letters")
        # the captions viewers read are the narration without diacritics (the channel name shown as «شام AI»)
        s["say"] = TASHKEEL.sub("", s["say"])
        # «و18.5» shows on screen as a stray letter next to the number: the conjunction stands apart from a figure
        s["say"] = re.sub(r"(?<![\u0621-\u064a])و(?=\d)", "و ", s["say"])
        if re.search(r"[⁄/÷×=^%]", s["say"]):
            raise ValueError("a symbol (/, ⁄, =, %…) in the narration: say it in words (e.g. «جزء من 86400»)")
    # the call to follow is always the same, correctly written sentence (a model once wrote the channel's name wrong)
    last = scenes[-1]
    parts = [x for x in re.split(r"(?<=[.؟!])\s+", str(last["say"]).strip()) if x and "تابع" not in x]
    last["say"] = " ".join(parts + [OUTROS[len(str(obj.get("title", ""))) % len(OUTROS)]])
    label = re.compile(r"\s*(تابعنا|تابع|اشترك|خاتمة|الخاتمة|النهاية|ختام|سؤال|السؤال|النتيجة|مقدمة|الخلاصة|خلاصة|نصيحة|نصائح|ملاحظة|معلومة|حقيقة|تذكير)\s*[.!؟]?\s*")
    for k, s in enumerate(scenes):
        if label.fullmatch(str(s.get("headline", ""))):
            # a label is no headline: the first and last scenes show the video's own subject, the others their key words
            src = str(obj.get("thumb") or obj.get("title") or "") if k in (0, len(scenes) - 1) else str(s["say"])
            s["headline"] = " ".join(re.sub(r"[^\w\s]", "", src).split()[:4]) or s["headline"]
    for s in scenes:
        s["caption"] = " ".join(display_words(s["say"]))
        words += len(s["caption"].split())
    if not (FMT["hard_words"][0] <= words <= FMT["hard_words"][1]):
        raise ValueError(f"the narration totals {words} words; it must be {FMT['words'][0]} to {FMT['words'][1]} words in total")
    for k in ("title", "thumb", "description"):
        if not str(obj.get(k, "")).strip():
            raise ValueError(f"missing {k}")
    blob = json.dumps(obj, ensure_ascii=False)
    if EARNINGS.search(blob):
        raise ValueError("earnings promise")
    if AVOID.search(str(obj.get("title", "")) + " " + str(obj.get("description", ""))):
        raise ValueError("off-limits subject in title/description")
    public = " ".join([str(obj.get(k, "")) for k in ("title", "thumb", "description")] + [str(t) for t in obj.get("tags", [])]
                      + [str(s.get("caption", "")) + " " + str(s.get("headline", "")) for s in scenes])
    bad = blocked_part(public)
    if bad:
        raise ValueError(f"this text would be refused by the channel's rules: «{bad}» (rewrite it; the brand is written «شام AI»)")


REVIEW_T = """You are a strict Arabic editor and fact checker for a short educational video. You get its scenes as JSON.
Fix every grammar, spelling or word-choice mistake in "say" (plain Arabic without diacritics, no Latin letters, natural when read aloud),
fix any sentence that is unclear or factually wrong, and make every "headline" the scene's
key idea in 1 to 4 words (never a label such as «سؤال» or «خاتمة» or «تابعنا»). Keep the same number of scenes, the same order, the
same meaning and about the same length ({w0} to {w1} words in total); keep "footage", "footage_alt", "visual" and "query" as they are.
The video's title is given: if any scene drifts away from answering that title's question, rewrite it so the whole video answers it.
Fact check every claim of who, when, where, how many, "the first" or "invented": keep it only if the reference text states it or it is
undisputed common knowledge; otherwise rewrite that sentence as a true, more general statement (for example, paper was invented in China,
Egypt wrote on papyrus; hieroglyphs never became an alphabet). Never invent dates or numbers. Answer with the corrected JSON only: {"scenes": [...]}."""


def review_script(obj: dict[str, Any], ref_text: str) -> dict[str, Any]:
    """A second pass by a model acting as editor. Kept only if the corrected script still passes every check."""
    scenes = [{k: s.get(k, "") for k in ("say", "headline", "footage", "footage_alt", "visual", "query")} for s in obj["scenes"]]
    user = "Title: " + str(obj.get("title", "")) + "\n" + json.dumps({"scenes": scenes}, ensure_ascii=False) + "\n\nReference text:\n" + (ref_text[:3500] or "(none)")

    def ok(ans: Any) -> None:
        new = ans.get("scenes") if isinstance(ans, dict) else None
        if not isinstance(new, list) or len(new) != len(scenes):
            raise ValueError(f"return exactly {len(scenes)} scenes")
        trial = {**obj, "scenes": [{**old, "say": str(n.get("say", "")), "headline": str(n.get("headline", ""))} for old, n in zip(obj["scenes"], new)]}
        _validate(trial)

    try:
        ans, model = chat_json(REVIEW_T.replace("{w0}", str(FMT["words"][0])).replace("{w1}", str(FMT["words"][1])), user,
                               temperature=0.2, max_tokens=4500 if FMT["secs"] < 100 else 8000, validate=ok)
    except Exception as e:  # noqa: BLE001 - the first draft is already valid
        print(f"review skipped: {str(e)[:80]}")
        return obj
    obj["scenes"] = [{**old, "say": str(n["say"]), "headline": str(n["headline"])} for old, n in zip(obj["scenes"], ans["scenes"])]
    _validate(obj)
    obj["reviewModel"] = model
    return obj


# how a video is told: one is drawn per video so the channel does not read as one template filled with new nouns
ANGLES = (
    "a myth many people believe, then what is actually true",
    "a small everyday scene that raises the question, then the explanation",
    "a chain of questions, each answer raising the next",
    "a comparison between two things the viewer knows, used to explain the subject",
    "the story of how people came to find this out",
    "three surprising points, from the simplest to the most surprising, and how they connect",
    "start from the result, then go back to the cause step by step",
)


def write_script(topic: dict[str, Any], fmt: str = "short") -> dict[str, Any]:
    use_format(fmt)
    ref = wikipedia_context(topic.get("wiki", ""), topic["topic"])
    user = (
        f"Tell it as: {random.choice(ANGLES)}.\n"
        f"Topic: {topic['topic']}\nWhy people search it: {topic.get('why', '')}\nPillar: {topic.get('categoryAr', '')}\n\n"
        f"Reference text ({ref['lang'] or 'none found'}: {ref['title']}):\n{ref['text'] or '(no reference found: stay with well-known general knowledge and avoid exact numbers)'}\n\n"
        'Return JSON: {"subject_footage": "...", "title": "...", "thumb": "...", "description": "...", "tags": ["..."], "hashtags": ["#..."], '
        '"scenes": [{"say": "...", "headline": "...", "footage": "...", "footage_alt": ["...", "..."], "visual": "...", "query": "..."}]}'
    )
    obj, model = chat_json(system_prompt(), user, temperature=0.55, max_tokens=5000 if fmt == "short" else 9000, validate=_validate)
    obj = review_script(obj, ref["text"])
    obj["reference"] = {k: ref[k] for k in ("lang", "title", "url")}
    obj["scriptModel"] = model
    return obj
