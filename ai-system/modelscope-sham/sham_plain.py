"""A caller that writes AS someone else (the Telegram Business secretary) marks its first turn [[no-identity]]: the host then adds no Sham Pro identity (sham_studio_chat) and no live web facts.
Live 2026-12-26: the greeting "مرحبا كيف شو اخبارك" matched a news question («أخبار»), was searched, and the contact received a YouTube/TikTok explainer of the phrase instead of a reply."""

MARKER = "[[no-identity]]"


def plain_turns(clean: list) -> bool:
    try:
        return bool(clean) and str(clean[0].get("content") or "").startswith(MARKER)
    except Exception:  # noqa: BLE001
        return False
