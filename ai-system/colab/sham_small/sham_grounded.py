"""Sham 1 reads a source before it answers (owner 2027-01-01: information that stays current). Its own knowledge bank (rebuilt daily from what the crawlers collect)
first, the live web when the bank has nothing about the question; put in front of the model in EXACTLY the layout its reading rows train (sham_rag_data.py). Used only
once the loaded weights pass their own exam at answering from a source (sham_one_exam.grounded)."""
from __future__ import annotations

import re

_WORD = re.compile(r"[^\W\d_]{3,}|\d+")
_COMMON = set("the and for are was what who when where how why which does did can you this that with from about هذا هذه ذلك التي الذي كيف لماذا متى أين ماذا كانت يكون عند على إلى حول هل".split())
EVIDENCE_TOKENS, RESULTS = 110, 3

# greetings and thanks are not something to look up: «مرحبا كيف حالك» was two words, enough to answer a greeting from a web page (found 2027-01-01)
_SMALL_TALK = set("مرحبا مرحباً أهلا أهلاً وسهلا السلام عليكم وعليكم صباح مساء الخير النور حالك حالكم الحال كيفك شلونك ازيك شكرا شكراً جزيلا تمام الحمد لله hello hey thanks thank good morning evening night fine please ورحمة رحمة وبركاته بركاته له".split())

def _words(text: str) -> set[str]:
    return {w.lower().removeprefix("ال") for w in _WORD.findall(text or "") if w.lower() not in _COMMON and w.lower() not in _SMALL_TALK}


def relevant(question: str, passage: str) -> bool:
    """The passage shares most of what the question is about: small talk finds nothing worth reading."""
    want = _words(question)
    return bool(want) and len(want & _words(passage)) * 2 >= len(want) and (len(want) >= 2 or len(max(want, key=len)) >= 4)


def useless(answer: str, passages: list[str]) -> bool:
    """An answer read off a source that helps nobody: «the references do not say», or the page copied from its first words. The model then answers on its
    own instead (live 2027-01-02: «3 زائد 4» came back as the opening of an encyclopaedia page about exponentiation)."""
    from sham_rag_data import NO_ANSWER
    said = " ".join(str(answer or "").split())
    if not said or any(said.startswith(n[:16]) for n in NO_ANSWER):
        return True
    return len(said) >= 40 and any(" ".join(p.split()).startswith(said[:40]) for p in passages)


def find(question: str, bank=None, search=None, links: list | None = None) -> list[str]:
    """Up to three passages about the question: from the bank, else from `search(question)` -> hits with .title, .body and .href. The addresses of the
    pages used are added to `links`."""
    got: list[str] = []
    if bank is not None:
        try:
            got = [r["text"] for r in bank.search(question[:600], 8) if relevant(question, r["text"])][:RESULTS]
        except Exception:  # noqa: BLE001 - a bank that cannot be read is no source, never a failed answer
            got = []
    if not got and search is not None and len(_words(question)) >= 2:
        try:
            used = [h for h in search(question) if relevant(question, f"{h.title} {h.body}")][:RESULTS]
            got = [f"{h.title}: {h.body}" for h in used]
            if links is not None:
                links += [h.href for h in used if str(getattr(h, "href", "")).startswith("http")]
        except Exception:  # noqa: BLE001
            got = []
    return got


def cite(answer: str, links: list[str] | None) -> str:
    """The answer with where it was read (a page the person can open), said by the model itself so every place that shows its words shows it."""
    return f"{answer}\n\nالمصدر: {links[0]}" if answer and links else answer


def prompt_ids(encode, question: str, passages: list[str]) -> list[int]:
    """BOS USER question SHAM SEARCH(question) RESULT(passages) -> the model writes the answer next."""
    from model import SpecialTokens
    from sham_decoding import SHAM_TURN, USER_TURN

    asked = encode(question)[-160:]
    evidence: list[int] = []
    for p in passages:
        evidence += encode(p)[:EVIDENCE_TOKENS]
    return ([SpecialTokens.BOS, USER_TURN] + asked + [SHAM_TURN] + [SpecialTokens.SEARCH_START] + encode(question[:140]) + [SpecialTokens.SEARCH_END]
            + [SpecialTokens.RESULT_START] + evidence + [SpecialTokens.RESULT_END])
