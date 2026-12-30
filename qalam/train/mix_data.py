"""Qalam self-improve: a rotating mix of open datasets instead of Wikipedia only (owner 2026-12-11).

The mix and its weights live in qalam/data/mix.json (license per source). Every source is read through the Hugging Face datasets server.
- training text of round r: rows [frozen_rows + r * stride, + share) of each source, share = weight x ARTICLES rows (the frozen rows are never trained on);
- frozen held-out: rows [0, frozen_rows) of each source, fetched once and kept in the state (frozen_held.json), the same every round;
- rotating held-out: the usual hash split of the round's own rows (selfimprove._admit_and_split).
A source that fails to answer is skipped and reported; Wikipedia stays the fallback when nothing could be read."""
from __future__ import annotations

import ast
import json
import urllib.parse
from pathlib import Path

HERE = Path(__file__).resolve().parent
MIX_FILE = HERE.parent / "data" / "mix.json"


def load_mix() -> dict:
    return json.loads(MIX_FILE.read_text(encoding="utf-8"))


def _text_of(row: dict, src: dict) -> str:
    parts = []
    for f in src.get("fields", ["text"]):
        v = row.get(f)
        if isinstance(v, str) and v.strip() and v.strip() != "None":
            parts.append(v.strip())
    if src.get("messages"):
        m = row.get(src["messages"])
        if isinstance(m, str):
            try:
                m = json.loads(m)
            except Exception:  # noqa: BLE001
                try:
                    m = ast.literal_eval(m)
                except Exception:  # noqa: BLE001
                    m = None
        if isinstance(m, list):
            parts = [str(x.get("content", "")).strip() for x in m if isinstance(x, dict) and str(x.get("content", "")).strip()]
    return "\n\n".join(parts)


def fetch_rows(src: dict, offset: int, n: int, cache: Path | None = None) -> list[dict]:
    from _common import _get  # noqa: PLC0415
    out: list[dict] = []
    got = 0
    while got < n:
        k = min(100, n - got)
        f = cache / f"mix_{src['dataset'].replace('/', '__')}_{src['config']}_{src['split']}_{offset + got}_{k}.json" if cache else None
        if f is not None and f.exists():
            rows = json.loads(f.read_text(encoding="utf-8"))
        else:
            q = urllib.parse.urlencode({"dataset": src["dataset"], "config": src["config"], "split": src["split"], "offset": offset + got, "length": k})
            rows = [r["row"] for r in _get("https://datasets-server.huggingface.co/rows?" + q).get("rows", [])]
            if f is not None:
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        out += rows
        got += k
        if len(rows) < k:
            break
    return out


def recent_articles(lang: str, n: int, get=None) -> list[dict]:
    """The introductions of pages changed just now: training keeps meeting what is new, in whatever year the round runs (no key, CC BY-SA)."""
    if get is None:
        from _common import _get as get  # noqa: PLC0415
    out: list[dict] = []
    cont: dict = {}
    for _ in range(max(1, min(40, n // 10 + 1))):
        q = urllib.parse.urlencode({"action": "query", "format": "json", "generator": "recentchanges", "grcnamespace": 0, "grctype": "new|edit", "grclimit": 20,
                                    "prop": "extracts", "exintro": 1, "explaintext": 1, "exlimit": 20, **cont})
        reply = get(f"https://{lang}.wikipedia.org/w/api.php?{q}")
        out += [{"text": f"{p.get('title', '')}\n{p.get('extract', '')}"} for p in (reply.get("query", {}).get("pages", {}) or {}).values() if p.get("extract")]
        cont = reply.get("continue") or {}
        if len(out) >= n or not cont:
            break
    return out[:n]


def _records(src: dict, rows: list[dict], offset: int, Record) -> list:
    out = []
    for i, row in enumerate(rows):
        t = _text_of(row, src)
        if len(t) < int(src.get("min_chars", 80)) and src.get("context"):
            c = row.get(src["context"])
            if isinstance(c, str) and c.strip():
                t = c.strip() + "\n" + t
        if len(t) >= int(src.get("min_chars", 80)):
            out.append(Record(t, f"{src['dataset']}:{src['config']}:{src['split']}#{offset + i}", "external_reviewed", src["license"], src["domain"]))
    return out


def round_index(state: Path) -> int:
    led = state / "selfimprove_ledger.jsonl"
    return sum(1 for ln in led.read_text(encoding="utf-8").splitlines() if ln.strip()) if led.exists() else 0


def rotating(state: Path, articles: int, Record, say=print) -> tuple[dict, list]:
    """({domain: records}, report lines). Round r reads a new window of every source."""
    mix = load_mix()
    r = round_index(state)
    base = int(mix.get("frozen_rows", 60))
    out: dict = {"ar": [], "en": [], "code": []}
    rep = []
    for src in mix["sources"]:
        n = max(20, int(round(float(src["weight"]) * articles)))
        off = base + (r * int(mix.get("stride", 400))) % 200_000
        try:
            rows = recent_articles(src["config"], n) if src.get("api") == "wikipedia_recent" else fetch_rows(src, off, n, state / "raw")
        except Exception as exc:  # noqa: BLE001
            rep.append(f"{src['category']}/{src['dataset']}: not read ({type(exc).__name__})")
            continue
        recs = _records(src, rows, off, Record)
        out.setdefault(src["domain"], []).extend(recs)
        rep.append(f"{src['category']}/{src['dataset']}:{src['config']} rows #{off}-{off + len(rows)} -> {len(recs)} docs (w={src['weight']}, {src['license']})")
    for line in rep:
        say("mix: " + line)
    return out, rep


def frozen(state: Path, Record, say=print) -> dict:
    """{domain: records} of the frozen held-out set: the first frozen_rows rows of each source, fetched once, kept in state/frozen_held.json."""
    f = state / "frozen_held.json"
    mix = load_mix()
    if f.exists():
        data = json.loads(f.read_text(encoding="utf-8"))
    else:
        data = []
        for src in mix["sources"]:
            if src.get("api"):
                continue                      # a live source has no fixed rows to freeze
            try:
                rows = fetch_rows(src, 0, int(mix.get("frozen_rows", 60)), state / "raw")
            except Exception as exc:  # noqa: BLE001
                say(f"frozen: {src['dataset']} not read ({type(exc).__name__})")
                continue
            for rec in _records(src, rows, 0, Record):
                data.append(dataclasses_dict(rec))
        if data:
            f.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    out: dict = {"ar": [], "en": [], "code": []}
    for d in data:
        out.setdefault(d["lang"], []).append(Record(**d))
    say(f"frozen held-out: {', '.join(f'{k} {len(v)}' for k, v in out.items())} documents (rows 0-{mix.get('frozen_rows', 60)} of each source)")
    return out


def dataclasses_dict(rec) -> dict:
    import dataclasses  # noqa: PLC0415
    return dataclasses.asdict(rec)
