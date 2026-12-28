"""Our own tools and bots, so a general video can carry a link to one of them (the owner, 2026-12-25: every video serves two goals,
growing the channel and bringing people to our projects). Read straight from the site's sources of truth: src/lib/freeTools.ts
(the free browser tools) and src/lib/botLanding.ts (the public Telegram bots), with the site's public address from
deploy/hosting/site.json. A video gets the offer its topic is really about; with none, the free tools page."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
# never promoted in the public channel (src/lib/publicChannelPolicy.ts EXCLUDED_PUBLIC_BOT_SLUGS, and «Bashar» is people answering)
EXCLUDED = {"ads-and-earn", "medical", "/bashar"}
EMOJI = re.compile(r"[\U0001F000-\U0001FAFF\u2300-\u23FF\u2600-\u27BF\uFE0F\u200d]")


def site_url() -> str:
    try:
        s = json.loads((ROOT / "deploy" / "hosting" / "site.json").read_text(encoding="utf-8"))
        return str(s.get("canonicalUrl") or s.get("gateUrl")).rstrip("/")
    except Exception:  # noqa: BLE001
        return ""


def _clean(t: str) -> str:
    return re.sub(r"\s+", " ", EMOJI.sub("", t)).strip(" —-·")


def _field(block: str, name: str) -> str:
    m = re.search(rf'\b{name}:\s*"((?:[^"\\]|\\.)*)"', block)
    return m.group(1).replace('\\"', '"') if m else ""


def catalog() -> list[dict[str, str]]:
    base = site_url()
    out: list[dict[str, str]] = []
    try:
        src = (ROOT / "src" / "lib" / "freeTools.ts").read_text(encoding="utf-8")
        body = src[src.index("FREE_TOOLS"):]
        for block in re.findall(r"\{[^{}]*?href:[^{}]*?\}", body):
            href, title, desc = _field(block, "href"), _field(block, "title"), _field(block, "desc")
            if href and title and href not in EXCLUDED and base:
                out.append({"id": f"tool:{href}", "kind": "tool", "title": _clean(title), "about": _clean(desc)[:160], "url": f"{base}{href}"})
    except Exception as e:  # noqa: BLE001
        print(f"offers: tools unreadable ({str(e)[:60]})")
    try:
        src = (ROOT / "src" / "lib" / "botLanding.ts").read_text(encoding="utf-8")
        for block in re.split(r"\n  \{\n", src[src.index("BOT_LANDINGS"):])[1:]:
            slug, href, name, summary = _field(block, "slug"), _field(block, "href"), _field(block, "name"), _field(block, "summary")
            if slug and href.startswith("https://t.me/") and slug not in EXCLUDED:
                out.append({"id": f"bot:{slug}", "kind": "bot", "title": _clean(name), "about": _clean(summary)[:160], "url": href})
    except Exception as e:  # noqa: BLE001
        print(f"offers: bots unreadable ({str(e)[:60]})")
    return out


def general() -> dict[str, str] | None:
    base = site_url()
    return {"id": "site:free-tools", "kind": "site", "title": "أدوات شام AI المجانية", "about": "", "url": f"{base}/free-tools"} if base else None


PICK_T = """You link an Arabic educational video to ONE of our own free tools or Telegram bots, but only when a viewer of this video
would naturally want that tool right after watching (same subject or the very task the video talks about). A loose or forced link
is worse than none. Answer JSON only: {"id": "<an id from the list>"} or {"id": "none"}."""


def pick(script: dict[str, Any], topic: dict[str, Any], offers: list[dict[str, str]]) -> dict[str, str] | None:
    """The offer this video is about, or None. A model reads the list; only an id from the list is accepted."""
    if not offers:
        return None
    from llm import chat_json
    ids = {o["id"]: o for o in offers}
    listing = "\n".join(f"- {o['id']}: {o['title']} — {o['about']}" for o in offers)
    user = (f"Video title: {script.get('title', '')}\nTopic: {topic.get('topic', '')}\nSummary: {script.get('description', '')}\n\n"
            f"Our tools and bots:\n{listing}")

    def ok(ans: Any) -> None:
        if not isinstance(ans, dict) or (ans.get("id") != "none" and ans.get("id") not in ids):
            raise ValueError("answer with an id from the list, or none")

    try:
        ans, _model = chat_json(PICK_T, user, temperature=0.1, max_tokens=400, validate=ok)
    except Exception as e:  # noqa: BLE001 - a missing link never stops a video
        print(f"offer pick skipped: {str(e)[:80]}")
        return None
    return ids.get(ans["id"])


def topic_hint(offers: list[dict[str, str]], n: int = 14) -> str:
    """A short list for the topic writer: tasks our tools help with, so some topics lead naturally to one of them."""
    return "; ".join(o["title"] for o in offers[:n])
