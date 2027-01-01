"""Answering from a source, for training (grounding.frame): the answer is copied out of the passage, and when the passage does not hold it Qalam says so. Questions
come from real sentences with a number or a word hidden (the text is the round's own reading), and from small facts made on the spot."""
from __future__ import annotations

import random
import re

from qalam.grounding import frame

NONE = {"ar": "المصدر لا يذكر ذلك.", "en": "The source does not say."}
_SENT = re.compile(r"(?<=[.!؟?])\s+|\n+")
NAMES = (("ليلى", "Lina"), ("سامر", "Omar"), ("هدى", "Nora"), ("يزن", "Adam"))
CITIES = (("حمص", "Leeds"), ("إربد", "Lyon"), ("سوسة", "Porto"), ("عدن", "Bonn"))


def made_fact(rng: random.Random, ar: bool) -> tuple[str, str, str]:
    """(source, question, answer) about something no model could know."""
    name, city, n = rng.choice(NAMES)[0 if ar else 1], rng.choice(CITIES)[0 if ar else 1], rng.randint(1950, 2099)
    if ar:
        source = f"افتتح {name} ورشته في مدينة {city} عام {n}. الورشة تصلح الدراجات والساعات."
        asked = rng.choice(((f"في أي عام افتتح {name} ورشته؟", str(n)), (f"في أي مدينة ورشة {name}؟", city)))
    else:
        source = f"{name} opened a workshop in {city} in {n}. It repairs bicycles and clocks."
        asked = rng.choice(((f"In what year did {name} open the workshop?", str(n)), (f"In which city is {name}'s workshop?", city)))
    return source, asked[0], asked[1]


def hidden_word(rng: random.Random, text: str) -> tuple[str, str, str] | None:
    sentences = [s.strip() for s in _SENT.split(text) if 40 <= len(s.strip()) <= 200]
    if not sentences:
        return None
    s = rng.choice(sentences)
    found = re.findall(r"\d{2,4}", s) or [w for w in re.findall(r"[^\W\d_]{5,}", s)]
    if not found:
        return None
    word = rng.choice(found)
    ar = bool(re.search(r"[\u0600-\u06ff]", s))
    at = text.find(s)
    return text[max(0, at - 150):at + len(s) + 150], ("أكمل من المصدر: " if ar else "Fill in from the source: ") + s.replace(word, "____", 1), word


def pairs(rng: random.Random, texts: list[str], n: int) -> list[tuple[str, str]]:
    """(framed question, answer); about one in seven has no answer in its source."""
    out: list[tuple[str, str]] = []
    tries = 0
    while len(out) < n and tries < n * 4:
        tries += 1
        got = hidden_word(rng, rng.choice(texts)) if texts and rng.random() < 0.6 else made_fact(rng, rng.random() < 0.6)
        if got is None:
            continue
        source, question, answer = got
        if rng.random() < 0.14:
            source, answer = made_fact(rng, True)[0] if re.search(r"[\u0600-\u06ff]", question) else made_fact(rng, False)[0], None
            answer = NONE["ar" if re.search(r"[\u0600-\u06ff]", question) else "en"]
        out.append((frame(source, question), answer))
    return out
