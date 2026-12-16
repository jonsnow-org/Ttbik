#!/usr/bin/env python3
"""Fail-closed validation and copy for a rendered Remotion episode before any public upload.

Usage: remotion_publish.py episode.json [telegram|telegram-link|youtube|button|link]
  telegram       caption for the Telegram video post; the link goes in a button under the video (default)
  telegram-link  the same caption with the link printed at the end (for a site that cannot add the button yet)
  youtube        the YouTube description (the link is written out there: it is the only place a viewer can find it)
  button         the label of the Telegram button
  link           the page the video shows

Copy shape (2026-12-16, after the owner called the posts poor): one specific English line first (the public channel is
English-first), then the hook, two to four benefit lines, one short note where the tool needs it, a call to action and tags.
No generic "Sham AI update" header, no full English translation pasted under the Arabic, no long raw address in Telegram.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

ARABIC_EARNINGS = re.compile(
    r"(?:اربح|اكسب)\s+(?:المال|أموال|اموال|دخل|مبلغ)"
    r"|(?:اربح|اكسب)\s+(?:من|عن طريق|بسبب)\s+(?:(?:مشاهدة|المشاهدة)\s+)?(?:الإعلانات|الاعلانات|النقرات|الضغطات|الفيديوهات|المقاطع)"
    r"|(?:توزيع|يوزّع|يوزع|توزّع|توزع)\s+(?:الأرباح|الارباح|أرباح|ارباح|ربح)"
    r"|(?:أرباح|ارباح|عوائد?|دخل)\s*(?:مضمونة|مضمون|ثابتة|ثابت|يومية|يومي|أسبوعية|اسبوعية|أسبوعي|اسبوعي|شهرية|شهري)"
    r"|(?:ضاعف|مضاعفة)\s+(?:أموالك|اموالك|مالك|رأس المال|راس المال|الأرباح|الارباح)",
    re.IGNORECASE,
)
ENGLISH_EARNINGS = re.compile(
    r"\b(?:guaranteed|guarantee)\s+(?:profit|profits|earnings?|income|returns?|yield)\b"
    r"|\b(?:make|earn)\s+(?:easy\s+)?money\b"
    r"|\bpassive\s+income\b"
    r"|\b(?:daily|weekly|monthly)\s+(?:profit|profits|returns?|income)\b"
    r"|\b(?:profits?|earnings?)\s+(?:are|will\s+be|is)\s+(?:paid|distributed|credited|guaranteed)\b"
    r"|\b(?:distribute|distributes|pay|pays)\s+(?:the\s+)?(?:viewing\s+)?(?:profits?|earnings?)\b"
    r"|\b(?:earn|earnings?)\s+(?:from|by|through)\s+(?:watching|viewing|videos?|ads?|clicks?|referrals?)\b"
    r"|\bget\s+paid\s+to\s+(?:watch|view|click)\b"
    r"|\bpaid\s+per\s+(?:view|click|watch)\b"
    r"|\bprofit[\s-]sharing\b"
    r"|\bdouble\s+(?:your\s+)?(?:money|investment|profits?)\b",
    re.IGNORECASE,
)
URL = re.compile(r"https?://\S+")
GENERAL_TAGS = "#شام_AI #أدوات_مجانية"
GENERAL_KICKER = "Free tool · Sham AI"
FALLBACK_LINE = "Sham AI ✦"
TELEGRAM_CHANNEL = "https://t.me/ttbik5"  # the public channel (TELEGRAM_CHANNEL_ID default)


def has_arabic(text: Any) -> bool:
    return any(
        0x0600 <= ord(ch) <= 0x06FF
        or 0x0750 <= ord(ch) <= 0x077F
        or 0x08A0 <= ord(ch) <= 0x08FF
        for ch in str(text or "")
    )


def has_earnings_claim(text: Any) -> bool:
    value = str(text or "")
    return bool(ARABIC_EARNINGS.search(value) or ENGLISH_EARNINGS.search(value))


def english_first(text: str) -> bool:
    """True when the first Latin letter comes before the first Arabic letter (a brand token such as "AI" inside Arabic copy is not English-first)."""
    latin = re.search(r"[A-Za-z]", text)
    arabic = re.search(r"[؀-ۿ]", text)
    return bool(latin) and (not arabic or latin.start() < arabic.start())


def topic_link(episode: dict[str, Any]) -> str:
    site = str(episode.get("site") or "").rstrip("/")
    path = str(episode.get("path") or "")
    return (site + path) if site and path else ""


def _validate(episode: dict[str, Any]) -> str:
    channel = episode.get("channel", "general")
    if channel not in {"general", "coins"}:
        raise ValueError("Only the existing general and coins channels are allowed.")
    fields = [
        episode.get("caption", ""), episode.get("title", ""), episode.get("hook", ""), episode.get("script", ""),
        episode.get("kicker", ""), episode.get("note", ""), " ".join(episode.get("bullets") or []),
    ]
    if any(has_earnings_claim(value) for value in fields):
        raise ValueError("Public promo copy contains a profit or returns promise.")
    if channel == "coins":
        if str(episode.get("lang") or "").lower() != "en":
            raise ValueError("Coins-channel episodes must declare lang=en.")
        if any(has_arabic(value) for value in fields):
            raise ValueError("Coins-channel episode must be English-only, including narration.")
    return channel


def _arabic_body(episode: dict[str, Any]) -> str:
    """The Arabic paragraph of an older episode caption: without the English translation line and without raw links."""
    lines = [line.strip() for line in str(episode.get("caption") or "").splitlines()]
    kept = [URL.sub("", line).strip() for line in lines if line and has_arabic(line)]
    return "\n".join(line for line in kept if line)


def _bullets(episode: dict[str, Any]) -> list[str]:
    return [str(b).strip() for b in (episode.get("bullets") or []) if str(b).strip()][:4]


def button_label(episode: dict[str, Any]) -> str:
    if episode.get("button"):
        return str(episode["button"]).strip()[:40]
    if str(episode.get("lang") or "ar") == "en":
        return "Open it"
    return "🚀 جرّبها الآن مجاناً"


def public_caption(episode: dict[str, Any], with_link: bool = False) -> str:
    """Telegram caption. The general channel gets the clean shape; the coins channel keeps its English caption and link."""
    channel = _validate(episode)
    link = topic_link(episode)

    if channel == "coins":
        caption = str(episode.get("caption") or (str(episode.get("hook") or "") + "\n" + str(episode.get("title") or ""))).strip()
        if link and link not in caption:
            caption = caption.rstrip() + "\n\n" + link
        return caption.strip()

    kicker = str(episode.get("kicker") or GENERAL_KICKER).strip()
    hook = str(episode.get("hook") or episode.get("title") or "").strip()
    title = str(episode.get("title") or "").strip()
    parts = [kicker, "", f"⚡ {hook}" + (f" | {title}" if title and title not in hook else "")]
    bullets = _bullets(episode)
    if bullets:
        parts += [""] + [f"✔️ {b}" for b in bullets]
    else:
        body = _arabic_body(episode)
        if body:
            parts += ["", body]
    note = str(episode.get("note") or "").strip()
    if note:
        parts += ["", f"ℹ️ {note}"]
    if with_link and link:
        parts += ["", f"👉 {link}"]
    else:
        parts += ["", "👇 افتح الأداة من الزر تحت الفيديو، وشاركها مع من يحتاجها"]
    parts += [str(episode.get("tags") or GENERAL_TAGS)]
    caption = "\n".join(parts).strip()
    first = next((line.strip() for line in caption.splitlines() if line.strip()), "")
    if not english_first(first):
        caption = FALLBACK_LINE + "\n\n" + caption
    return caption[:1000]


def youtube_description(episode: dict[str, Any]) -> str:
    channel = _validate(episode)
    link = topic_link(episode)
    if channel == "coins":
        return public_caption(episode)
    hook = str(episode.get("hook") or episode.get("title") or "").strip()
    parts = [hook]
    bullets = _bullets(episode)
    if bullets:
        parts += [""] + [f"✔️ {b}" for b in bullets]
    else:
        body = _arabic_body(episode)
        if body:
            parts += ["", body]
    if link:
        parts += ["", f"👉 جرّبها مجاناً: {link}"]
    note = str(episode.get("note") or "").strip()
    if note:
        parts += ["", f"ℹ️ {note}"]
    parts += [
        "",
        "🔔 اشترك في القناة ليصلك فيديو لأداة مجانية جديدة كل أسبوع.",
        f"📢 قناتنا على تيليجرام: {TELEGRAM_CHANNEL}",
        "",
        str(episode.get("kicker") or "Sham AI · Free Arabic tools, no sign-up"),
        str(episode.get("tags") or GENERAL_TAGS),
    ]
    return "\n".join(parts).strip()[:4800]


def main() -> int:
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "episode.json")
    mode = sys.argv[2] if len(sys.argv) > 2 else "telegram"
    try:
        episode = json.loads(path.read_text(encoding="utf-8"))
        if mode == "telegram":
            print(public_caption(episode))
        elif mode == "telegram-link":
            print(public_caption(episode, with_link=True))
        elif mode == "youtube":
            print(youtube_description(episode))
        elif mode == "button":
            _validate(episode)
            print(button_label(episode))
        elif mode == "link":
            print(topic_link(episode))
        else:
            raise ValueError(f"unknown mode {mode!r}")
        return 0
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"promo publish blocked: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
