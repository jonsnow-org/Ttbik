"""Reading a source before answering: what Qalam was not born knowing, or what has changed since, is looked up when it is asked (owner 2027-01-01: information that
stays current however far the years go). The source is put in front of the question in the layout Qalam's training shows, and it does this only once the loaded weights
pass their own exam at answering from a source (self_exam.grounded). Wikipedia (CC BY-SA), Arabic or English by the question's own letters."""
from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request

LIMIT = 600                     # characters of source: the window is small
_WORD = re.compile(r"[^\W\d_]{3,}|\d+")
_COMMON = set("the and for are was what who when where how why which does did can you this that with from about هذا هذه ذلك التي الذي كيف لماذا متى أين ماذا كانت يكون عند على إلى حول هل".split())


def frame(source: str, question: str) -> str:
    return f"المصدر: {source.strip()[:LIMIT]}\nالسؤال: {question.strip()}"

# greetings and thanks are not something to look up: «مرحبا كيف حالك» was two words, enough to answer a greeting from a web page (found 2027-01-01)
_SMALL_TALK = set("مرحبا مرحباً أهلا أهلاً وسهلا السلام عليكم وعليكم صباح مساء الخير النور حالك حالكم الحال كيفك شلونك ازيك شكرا شكراً جزيلا تمام الحمد لله hello hey thanks thank good morning evening night fine please ورحمة رحمة وبركاته بركاته له".split())

def _words(text: str) -> set[str]:
    return {w.lower().removeprefix("ال") for w in _WORD.findall(text) if w.lower() not in _COMMON and w.lower() not in _SMALL_TALK}


def relevant(question: str, source: str) -> bool:
    """The source shares most of what the question is about: a greeting or small talk finds nothing worth reading."""
    want = _words(question)
    return bool(want) and len(want & _words(source)) * 2 >= len(want) and (len(want) >= 2 or len(max(want, key=len)) >= 4)


def _fetch(url: str) -> dict:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "qalam-serve"}), timeout=8) as r:
        return json.loads(r.read().decode("utf-8"))


def look_up(question: str, fetch=_fetch) -> tuple[str, str] | None:
    """(source text, its address) for the question, or None when nothing relevant is found or the network is not there."""
    question = question.strip()[:300]
    if not _words(question):
        return None
    lang = "ar" if re.search(r"[\u0600-\u06ff]", question) else "en"
    query = urllib.parse.urlencode({"action": "query", "format": "json", "generator": "search", "gsrsearch": question, "gsrlimit": 3, "prop": "extracts|info",
                                    "exintro": 1, "explaintext": 1, "inprop": "url"})
    try:
        pages = sorted(fetch(f"https://{lang}.wikipedia.org/w/api.php?{query}")["query"]["pages"].values(), key=lambda p: p.get("index", 9))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    for page in pages:
        text = f"{page.get('title', '')}: {page.get('extract', '')}".strip()
        if page.get("extract") and relevant(question, text):
            return text[:LIMIT], str(page.get("fullurl", ""))
    return None
