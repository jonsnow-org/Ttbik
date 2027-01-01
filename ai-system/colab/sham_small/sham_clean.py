"""Sham's own filter for the text it trains on (owner's order 2027-01-01: clean, broad data, less noise).

Sham's code, not shared with any other model. It judges characters, not words, so it works for every language of the mixture (Chinese and
Japanese have no spaces). Only clear junk is dropped: broken encoding, symbol soup, link lists, the same text over and over, minified code.
It never looks at the subject of a document, and it is NOT applied to the fixed samples the gate and the audits measure with.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
import zlib

_URL = re.compile(r"https?://\S+|www\.\S+")
_RUN = re.compile(r"([^\s=\-_*#.~─═])\1{39,}")
MIN_RATIO = 0.12      # compressed size / size: ordinary prose of any script stays above 0.2


def _alnum_share(text: str) -> float:
    seen = good = 0
    for ch in text[:4000]:
        if ch.isspace():
            continue
        seen += 1
        good += unicodedata.category(ch)[0] in "LMN"     # letters, marks (Arabic diacritics, Hindi and Thai vowels), numbers
    return good / seen if seen else 0.0


def reason(text: str, kind: str = "prose") -> str | None:
    """Why this document must not be trained on, or None to keep it. kind: "prose", "code", or "math" (symbols are normal in both; web mathematics has very long lines)."""
    if text.count("�") > len(text) * 0.005:
        return "broken"
    if _RUN.search(text):
        return "run"
    if len(text) >= 600:
        raw = text[:8000].encode("utf-8", "ignore")
        if len(zlib.compress(raw, 6)) < len(raw) * MIN_RATIO:
            return "repeating"
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if kind == "math":
        return None
    if kind == "code":
        if lines and (max(map(len, lines)) > 4000 or sum(map(len, lines)) / len(lines) > 400):
            return "minified"
        return None
    if len(text) >= 200:
        if _alnum_share(text) < 0.6:
            return "symbols"
        if sum(len(u) for u in _URL.findall(text)) > len(text) * 0.3:
            return "links"
        if len(lines) >= 10 and len(set(lines)) < len(lines) * 0.5:
            return "repeated-lines"
    return None


def clean(text: str, kind: str = "prose") -> str | None:
    """The text to train on (menu lines with no letter or digit removed from prose), or None for junk."""
    if kind == "prose":
        text = "\n".join(ln for ln in text.split("\n") if not ln.strip() or any(c.isalnum() for c in ln))
    return None if not text.strip() or reason(text, kind) else text


_CODE_MARKS = re.compile(r"^\s*(def |class |import |from \S+ import |function |const |let |#include|public |SELECT )|[{};]\s*$", re.M)


def kind_of(label: str, text: str = "") -> str:
    if label.startswith("math") or label == "school-math":
        return "math"
    if label.startswith("code"):
        return "code"
    return "code" if _CODE_MARKS.search(text[:2000]) else "prose"


def clean_documents(docs: list[str]) -> tuple[list[str], dict]:
    """The crawlers' paragraphs: junk dropped, and a passage collected twice is trained on once (short code lines may repeat)."""
    out, seen, dropped = [], set(), {}
    for d in docs:
        text = clean(d, kind_of("crawl", d))
        if text is None:
            why = reason(d, kind_of("crawl", d)) or "empty"
        elif len(text) >= 80 and (key := hashlib.sha1(" ".join(text.split()).encode("utf-8")).digest()) in seen:
            why = "duplicate"
        else:
            if len(text) >= 80:
                seen.add(key)
            out.append(text)
            continue
        dropped[why] = dropped.get(why, 0) + 1
    return out, dropped


_FILE_NAME = re.compile(r"^\s*(\S+\.(jpe?g|png|gif|webp)|(img|dsc|image|photo)[_\- ]?\d+)\s*$", re.I)


def good_caption(text: str) -> bool:
    """An image description worth learning: words, not a file name or a web address (web alt-text holds both)."""
    return any(c.isalpha() for c in text) and not _FILE_NAME.match(text) and not _URL.search(text) and "\ufffd" not in text
