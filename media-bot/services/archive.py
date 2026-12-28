"""Telegram Channel archive + send helpers."""

from __future__ import annotations

import asyncio
import hashlib
import logging
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from telegram import Bot

logger = logging.getLogger(__name__)

_cache: dict[str, str] = {}


def make_key(url: str, media_type: str, quality: str) -> str:
    raw = f"{url.strip()}|{media_type}|{quality}"
    return hashlib.sha256(raw.encode()).hexdigest()


def get_cached_file_id(url: str, media_type: str, quality: str) -> str | None:
    return _cache.get(make_key(url, media_type, quality))


def store_cache_key(url: str, media_type: str, quality: str) -> str:
    """Key of the persisted cache (store.file_cache), the one main.py reads after a restart."""
    return f"{url}|{media_type}|{quality}"


def set_cached_file_id(url: str, media_type: str, quality: str, file_id: str) -> None:
    _cache[make_key(url, media_type, quality)] = file_id
    # _cache dies with the process; store.file_cache is saved with the settings (last 500 entries),
    # so "⚡ من الأرشيف" still works after a restart or on the other engine.
    try:
        from services.store import store

        key = store_cache_key(url, media_type, quality)
        store.file_cache.pop(key, None)   # re-insert so the newest entries survive the 500 cut
        store.file_cache[key] = file_id
    except Exception as e:
        logger.warning("file_id not kept in the saved cache: %s", e)


async def archive_and_get_file_id(
    bot: "Bot",
    archive_channel_id: str | None,
    file_path: str,
    url: str,
    media_type: str,
    quality: str,
    title: str,
    downloader_name: str | None = None,
    downloader_id: int | None = None,
) -> str | None:
    if not archive_channel_id:
        logger.warning("No ARCHIVE_CHANNEL_ID — skipping permanent archive")
        return None

    who = downloader_name or "مستخدم"
    uid = f" ({downloader_id})" if downloader_id else ""
    caption = (
        f"🔗 {url}\n"
        f"📁 {media_type}:{quality}\n"
        f"📌 {title[:180]}\n"
        f"👤 بواسطة: {who}{uid}"
    )

    # Real bug (fixed): passing an open file handle here made
    # python-telegram-bot read the WHOLE file synchronously (a plain
    # .read() call) before building the upload request -- that read runs
    # on this same coroutine, so for a real video file it blocks the
    # entire event loop for however long that disk read takes, during
    # which every OTHER user's message sits unprocessed. Reading the
    # bytes via a thread first keeps the actual disk I/O off the event
    # loop; only the (already-async) network upload happens inline.
    try:
        data = await asyncio.to_thread(Path(file_path).read_bytes)
        if media_type == "voice":
            msg = await bot.send_voice(
                chat_id=archive_channel_id,
                voice=data,
                caption=caption,
                disable_notification=True,
            )
            file_id = msg.voice.file_id if msg.voice else None
        elif media_type == "audio":
            msg = await bot.send_audio(
                chat_id=archive_channel_id,
                audio=data,
                caption=caption,
                title=title[:64],
                disable_notification=True,
            )
            file_id = msg.audio.file_id if msg.audio else None
        else:
            msg = await bot.send_video(
                chat_id=archive_channel_id,
                video=data,
                caption=caption,
                supports_streaming=True,
                disable_notification=True,
            )
            file_id = msg.video.file_id if msg.video else None

        if file_id:
            set_cached_file_id(url, media_type, quality, file_id)
            logger.info("Archived %s → file_id cached", url[:60])
            return file_id
    except Exception as e:
        logger.exception("Failed to archive to channel: %s", e)

    return None


async def send_from_cache_or_file(
    bot: "Bot",
    chat_id: int,
    file_id: str | None,
    file_path: str | None,
    media_type: str,
    title: str,
) -> tuple[bool, str | None]:
    """Send media; return (ok, file_id)."""
    try:
        if file_id:
            if media_type == "voice":
                msg = await bot.send_voice(chat_id=chat_id, voice=file_id)
                return True, msg.voice.file_id if msg.voice else file_id
            if media_type == "audio":
                msg = await bot.send_audio(chat_id=chat_id, audio=file_id, title=title[:64])
                return True, msg.audio.file_id if msg.audio else file_id
            msg = await bot.send_video(chat_id=chat_id, video=file_id, supports_streaming=True)
            return True, msg.video.file_id if msg.video else file_id

        if file_path:
            data = await asyncio.to_thread(Path(file_path).read_bytes)
            if media_type == "voice":
                msg = await bot.send_voice(chat_id=chat_id, voice=data)
                fid = msg.voice.file_id if msg.voice else None
                return True, fid
            if media_type == "audio":
                msg = await bot.send_audio(chat_id=chat_id, audio=data, title=title[:64])
                fid = msg.audio.file_id if msg.audio else None
                return True, fid
            msg = await bot.send_video(chat_id=chat_id, video=data, supports_streaming=True)
            fid = msg.video.file_id if msg.video else None
            return True, fid
    except Exception as e:
        logger.exception("send_from_cache_or_file failed: %s", e)

    return False, None
