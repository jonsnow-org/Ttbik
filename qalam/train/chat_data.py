"""Chat examples for Qalam's direct training (owner 2026-12-27: every path trains). Human-written only: CohereLabs/aya_dataset (Apache-2.0), Arabic and English,
read through the Hugging Face datasets server. Rows [0, FROZEN) of each language are the frozen held-out set; round r trains on the next window."""
from __future__ import annotations

import json
import urllib.parse
from pathlib import Path

DATASET, LICENSE = "CohereLabs/aya_dataset", "Apache-2.0"
LANGS = ("arb", "eng")
FROZEN = 60
MAX_CHARS = 1500


def _page(lang: str, offset: int, n: int, cache: Path | None) -> list[dict]:
    from _common import _get  # noqa: PLC0415
    f = cache / f"chat_{lang}_{offset}_{n}.json" if cache else None
    if f is not None and f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    q = urllib.parse.urlencode({"dataset": DATASET, "config": "default", "split": "train", "where": f"\"language_code\"='{lang}'", "offset": offset, "length": n})
    rows = [r["row"] for r in _get("https://datasets-server.huggingface.co/filter?" + q).get("rows", [])]
    if f is not None:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    return rows


def _pairs(rows: list[dict]) -> list[tuple[str, str]]:
    out = []
    for r in rows:
        u, a = str(r.get("inputs", "")).strip(), str(r.get("targets", "")).strip()
        if u and a and len(u) + len(a) <= MAX_CHARS:
            out.append((u, a))
    return out


def pairs(cache: Path | None, round_index: int, per_lang: int, say=print) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """(training pairs, frozen held-out pairs). A language that cannot be read is reported and skipped."""
    train: list[tuple[str, str]] = []
    held: list[tuple[str, str]] = []
    for lang in LANGS:
        try:
            held += _pairs(_page(lang, 0, FROZEN, cache))
            got = 0
            while got < per_lang:
                k = min(100, per_lang - got)
                # the windows rotate inside the first 3000 rows of each language after the frozen ones
                rows = _page(lang, FROZEN + (round_index * per_lang + got) % 3000, k, cache)
                train += _pairs(rows)
                got += k
                if len(rows) < k:
                    break
        except Exception as exc:  # noqa: BLE001
            say(f"chat: {lang} not read ({type(exc).__name__}: {str(exc)[:100]})")
    frozen = set(held)
    return [p for p in train if p not in frozen], held
