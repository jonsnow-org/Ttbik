"""Downloader: TikWM (TikTok) → yt-dlp → Cobalt."""

from __future__ import annotations

import asyncio
import gc
import logging
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

logger = logging.getLogger(__name__)

EXTRACT_TIMEOUT = 45
DOWNLOAD_TIMEOUT = 180
# Render free ~512MB RAM — keep files small and avoid parallel fragment buffers
MAX_FILE_BYTES = int(os.environ.get("MAX_FILE_BYTES", str(48 * 1024 * 1024)))

_YT_CLIENT_GROUPS = [
    ["android_vr"],
    ["tv_downgraded"],
    ["android"],
    ["tv"],
    ["web_safari"],
    ["mweb"],
    ["web_embedded"],
]
_TIKTOK_API_HOSTS = [
    "api16-normal-c-useast1a.tiktokv.com",
    "api22-normal-c-useast2a.tiktokv.com",
]

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
_UA_MOBILE = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)


@dataclass
class MediaInfo:
    title: str
    duration: int | None
    thumbnail: str | None
    webpage_url: str
    extractor: str


@dataclass
class DownloadResult:
    path: Path
    title: str
    media_type: str
    filesize: int
    thumbnail: str | None = None


def is_youtube(url: str) -> bool:
    return bool(re.search(r"(youtube\.com|youtu\.be)", url or "", re.I))


def is_tiktok(url: str) -> bool:
    return bool(re.search(r"(tiktok\.com|vm\.tiktok|vt\.tiktok)", url or "", re.I))


def is_facebook(url: str) -> bool:
    """Recognize Facebook video, reel, watch, and short-link URLs."""
    return bool(re.search(r"(facebook\.com|fb\.watch|fb\.com)", url or "", re.I))


# A link inside a share text: printable ASCII only, so Arabic words glued to the end of the link stay out of it.
_URL_IN_TEXT = re.compile(r"https?://[!-~]+", re.I)
_TRAILING_PUNCT = ".,;:!?'\"»«،؛…>]}"


def extract_first_url(text: str) -> str | None:
    """The first http(s) link in a message, without punctuation that only closes the sentence around it.
    Share texts ("شاهد هذا https://… رائع!") put words before and after the link."""
    m = _URL_IN_TEXT.search(text or "")
    if not m:
        return None
    u = m.group(0)
    while u:
        last = u[-1]
        if last in _TRAILING_PUNCT:
            u = u[:-1]
        elif last == ")" and u.count("(") < u.count(")"):
            u = u[:-1]
        else:
            break
    return u if re.match(r"https?://[^/\s]+\.[^/\s]+", u, re.I) else None


def normalize_url(url: str) -> str:
    u = (url or "").strip()
    u = re.sub(r"([?&])(fbclid|si|feature|utm_[^=]+|pp)=[^&]*", r"\1", u, flags=re.I)
    u = u.replace("?&", "?").rstrip("?&")
    u = u.rstrip("/")
    m = re.search(r"(?:youtube\.com/shorts/|youtube\.com/embed/|youtu\.be/)([\w-]{6,})", u, re.I)
    if m:
        return f"https://www.youtube.com/watch?v={m.group(1)}"
    m = re.search(r"[?&]v=([\w-]{6,})", u, re.I)
    if m and "youtu" in u.lower():
        return f"https://www.youtube.com/watch?v={m.group(1)}"
    u = re.sub(r"https?://(www\.)?x\.com/", "https://twitter.com/", u, flags=re.I)
    u = re.sub(r"https?://(mobile\.)?twitter\.com/", "https://twitter.com/", u, flags=re.I)
    m = re.search(r"twitter\.com/[^/]+/status/(\d+)", u, re.I)
    if m:
        return f"https://twitter.com/i/status/{m.group(1)}"
    return u


async def resolve_redirects(url: str) -> str:
    try:
        import httpx
        headers = {"User-Agent": _UA_MOBILE}
        async with httpx.AsyncClient(follow_redirects=True, timeout=15.0, headers=headers) as client:
            try:
                r = await client.head(url)
                if str(r.url) != url and "tiktok.com" in str(r.url):
                    return str(r.url)
            except Exception:
                pass
            r = await client.get(url)
            return str(r.url) or url
    except Exception as e:
        logger.warning("resolve_redirects: %s", e)
    return url


def _write_cookies_file() -> str | None:
    raw = (os.getenv("YTDLP_COOKIES") or "").strip()
    if not raw:
        return None
    if os.path.isfile(raw):
        return raw
    normalized = raw.replace("\\r\\n", "\n").replace("\\n", "\n").replace("\\t", "\t")
    if "# Netscape" in normalized or "youtube.com" in normalized or "\t" in normalized:
        path = "/tmp/ytdlp_cookies.txt"
        with open(path, "w", encoding="utf-8") as f:
            if not normalized.startswith("#"):
                f.write("# Netscape HTTP Cookie File\n")
            f.write(normalized if normalized.endswith("\n") else normalized + "\n")
        return path
    return None


def _proxy() -> str | None:
    p = (os.getenv("PROXY_URL") or os.getenv("HTTPS_PROXY") or "").strip()
    if not p:
        return None
    low = p.lower()
    if any(x in low for x in ("user:pass", "host:port", "username:password", "example.com", "127.0.0.1:0", "proxy.example")):
        return None
    if not re.match(r"^https?://", p, re.I) and not re.match(r"^socks5?://", p, re.I):
        return None
    return p


async def _resolve_tiktok_via_site(url: str) -> tuple[dict | None, str]:
    """Resolve a TikTok link through the site's /api/media-bot/tiktok-resolve."""
    import hashlib

    try:
        import httpx
    except Exception as e:
        return None, f"httpx missing ({e})"
    token = (os.getenv("BOT_TOKEN") or "").strip()
    if not token:
        return None, "no BOT_TOKEN"
    key = hashlib.sha256(token.encode()).hexdigest()[:48]
    from services.feed import _api_url
    from urllib.parse import urlsplit

    u = urlsplit(_api_url())
    base = f"{u.scheme}://{u.netloc}"
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.get(f"{base}/api/media-bot/tiktok-resolve", params={"url": url}, headers={"x-media-bot-key": key})
        if r.status_code != 200:
            return None, f"HTTP {r.status_code}"
        d = r.json()
        if not d.get("media"):
            return None, "no media"
        return {"media": d["media"], "music": d.get("music"), "title": d.get("title") or "TikTok", "thumbnail": d.get("thumbnail")}, ""
    except Exception as e:
        return None, str(e)[:120]


def _tikwm_candidates(d: dict) -> list[str]:
    """tikwm file links to try, best first: HD, standard, watermarked.
    Variants whose declared size is already over the limit go last (sizes are not always sent)."""
    fits: list[str] = []
    big: list[str] = []
    for url_key, size_key in (("hdplay", "hd_size"), ("play", "size"), ("wmplay", "wm_size")):
        link = d.get(url_key)
        if not link or link in fits or link in big:
            continue
        size = int(d.get(size_key) or 0)
        (big if size and size > MAX_FILE_BYTES else fits).append(link)
    return fits + big


def friendly_reason(err: str) -> str:
    """Short Arabic reason for users; the raw error stays in the logs / owner view."""
    e = (err or "").lower()
    if "too large" in e or "max_filesize" in e or "larger than" in e:
        return "حجم الملف أكبر من حدّ تليجرام (50MB). جرّب جودة أقل أو الصوت فقط."
    if "private" in e or "login" in e or "sign in" in e:
        return "هذا المحتوى خاص أو يحتاج تسجيل دخول."
    if "unavailable" in e or "not found" in e or "404" in e or "removed" in e:
        return "المحتوى غير متاح أو حُذف."
    return "تعذّر جلب هذا الرابط الآن. جرّب رابطاً آخر أو أعد المحاولة بعد قليل."


async def _tikwm_download(url: str, audio_only: bool = False) -> tuple[DownloadResult | None, str]:
    try:
        import httpx
    except Exception as e:
        return None, f"tikwm: httpx missing ({e})"
    try:
        url = await resolve_redirects(url)
    except Exception:
        pass
    endpoints = [
        f"https://www.tikwm.com/api/?url={quote(url, safe='')}&hd=1",
        f"https://tikwm.com/api/?url={quote(url, safe='')}&hd=1",
    ]
    meta = None
    last_status = ""
    headers_list = [
        {"User-Agent": _UA_MOBILE, "Accept": "application/json"},
        {"User-Agent": _UA, "Accept": "application/json", "Referer": "https://www.tikwm.com/"},
    ]
    for headers in headers_list:
        async with httpx.AsyncClient(timeout=40.0, follow_redirects=True, headers=headers) as client:
            for ep in endpoints:
                for attempt in range(2):
                    try:
                        if attempt:
                            await asyncio.sleep(1.2)
                        r = await client.get(ep)
                        last_status = f"HTTP {r.status_code}"
                        if r.status_code >= 400:
                            continue
                        js = r.json()
                        if js.get("code") != 0:
                            last_status = f"code={js.get('code')} msg={js.get('msg')}"
                            continue
                        d = js.get("data") or {}
                        cands = _tikwm_candidates(d)
                        music = d.get("music")
                        media = music if audio_only and music else (cands[0] if cands else None)
                        if not media:
                            last_status = "no media url"
                            continue
                        alts = [] if (audio_only and music) else cands[1:]
                        meta = {"media": media, "alts": alts, "title": (d.get("title") or "TikTok")[:120], "thumbnail": d.get("cover") or d.get("origin_cover")}
                        break
                    except Exception as e:
                        last_status = str(e)
                if meta:
                    break
        if meta:
            break
    if not meta:
        # tikwm often refuses Render's datacenter IP (HTTP 403). Ask the site
        # (Vercel, different IP) to resolve the link, then download the CDN
        # file ourselves.
        meta, via_err = await _resolve_tiktok_via_site(url)
        if not meta:
            return None, f"tikwm: resolve failed ({last_status}) | site: {via_err}"
        if audio_only and meta.get("music"):
            meta["media"] = meta["music"]
    suffix = ".mp3" if audio_only else ".mp4"
    tmp = tempfile.mkdtemp(prefix="tikwm_")
    path = Path(tmp) / f"media{suffix}"
    links = [meta["media"]] + [a for a in (meta.get("alts") or []) if a != meta["media"]]
    too_large = ""
    try:
        async with httpx.AsyncClient(timeout=180.0, follow_redirects=True) as client:
            for link in links:
                async with client.stream("GET", link, headers={"User-Agent": _UA_MOBILE, "Referer": "https://www.tiktok.com/"}) as r:
                    if r.status_code >= 400:
                        too_large = too_large or f"tikwm: download HTTP {r.status_code}"
                        continue
                    declared = int(r.headers.get("content-length") or 0)
                    if declared > MAX_FILE_BYTES:
                        too_large = f"tikwm: file too large ({declared // (1024*1024)}MB)"
                        continue  # try the next, usually smaller, variant
                    written = 0
                    with open(path, "wb") as f:
                        async for chunk in r.aiter_bytes(64 * 1024):
                            written += len(chunk)
                            if written > MAX_FILE_BYTES:
                                break
                            f.write(chunk)
                    if written > MAX_FILE_BYTES:
                        too_large = f"tikwm: file too large (>{MAX_FILE_BYTES // (1024*1024)}MB)"
                        path.unlink(missing_ok=True)
                        continue
                size = path.stat().st_size
                if size < 1000:
                    too_large = f"tikwm: file too small ({size})"
                    continue
                return DownloadResult(path=path, title=meta["title"], media_type="audio" if audio_only else "video", filesize=size, thumbnail=meta.get("thumbnail")), ""
        shutil.rmtree(tmp, ignore_errors=True)
        return None, too_large or "tikwm: download failed"
    except Exception as e:
        shutil.rmtree(tmp, ignore_errors=True)
        return None, f"tikwm: {e}"


async def extract_info(url: str) -> tuple[MediaInfo | None, str]:
    url = normalize_url(url)
    # Facebook share links and fb.watch links are redirectors, not stable
    # extractor URLs. Resolve only these short forms; avoid a second page
    # fetch for normal /reel/ and /watch/ URLs.
    if is_facebook(url) and re.search(r"(fb\.watch|fb\.com/|facebook\.com/share/)", url, re.I):
        url = normalize_url(await resolve_redirects(url))
    last_err = ""
    if is_tiktok(url) or re.search(r"(vm\.|vt\.)", url, re.I):
        url = normalize_url(await resolve_redirects(url))
        try:
            import httpx
            async with httpx.AsyncClient(timeout=25.0, headers={"User-Agent": _UA_MOBILE}) as client:
                r = await client.get(f"https://www.tikwm.com/api/?url={quote(url, safe='')}&hd=1")
                if r.status_code < 400:
                    js = r.json()
                    if js.get("code") == 0 and js.get("data"):
                        d = js["data"]
                        return MediaInfo(title=(d.get("title") or "TikTok")[:120], duration=int(d.get("duration") or 0) or None, thumbnail=d.get("cover") or d.get("origin_cover"), webpage_url=url, extractor="tikwm"), ""
        except Exception as e:
            last_err = str(e)
        return MediaInfo("فيديو تيك توك", None, None, url, "tikwm"), ""
    try:
        import yt_dlp
    except Exception as e:
        return None, f"yt-dlp missing: {e}"
    if is_youtube(url):
        for clients in [*_YT_CLIENT_GROUPS, None]:
            try:
                def _run() -> dict | None:
                    opts: dict[str, Any] = {"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True, "socket_timeout": 25, "force_ipv4": True}
                    if clients:
                        opts["extractor_args"] = {"youtube": {"player_client": clients}}
                    ck = _write_cookies_file()
                    if ck:
                        opts["cookiefile"] = ck
                    px = _proxy()
                    if px:
                        opts["proxy"] = px
                    with yt_dlp.YoutubeDL(opts) as ydl:
                        return ydl.extract_info(url, download=False)
                info = await asyncio.wait_for(asyncio.to_thread(_run), timeout=EXTRACT_TIMEOUT)
                if info:
                    return MediaInfo(title=info.get("title") or "YouTube", duration=int(info["duration"]) if info.get("duration") is not None else None, thumbnail=info.get("thumbnail"), webpage_url=info.get("webpage_url") or url, extractor="youtube"), ""
            except Exception as e:
                last_err = f"{type(e).__name__}: {e}"
                continue
        return None, last_err or "YouTube extraction failed"
    try:
        def _run_g() -> dict | None:
            opts: dict[str, Any] = {"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True, "socket_timeout": 25, "retries": 2, "extractor_retries": 2}
            if is_facebook(url):
                opts["http_headers"] = {
                    "User-Agent": _UA,
                    "Referer": "https://www.facebook.com/",
                    "Accept-Language": "en-US,en;q=0.9",
                }
            ck = _write_cookies_file()
            if ck:
                opts["cookiefile"] = ck
            px = _proxy()
            if px:
                opts["proxy"] = px
            with yt_dlp.YoutubeDL(opts) as ydl:
                return ydl.extract_info(url, download=False)
        info = await asyncio.wait_for(asyncio.to_thread(_run_g), timeout=EXTRACT_TIMEOUT)
        if info:
            return MediaInfo(title=info.get("title") or "media", duration=int(info["duration"]) if info.get("duration") is not None else None, thumbnail=info.get("thumbnail"), webpage_url=info.get("webpage_url") or url, extractor=info.get("extractor") or "generic"), ""
    except Exception as e:
        last_err = f"{type(e).__name__}: {e}"
    # Do not let Facebook's frequently changing metadata page block the
    # download workflow entirely. Present quality choices and let the actual
    # downloader perform its bounded format fallbacks; private/login-gated
    # posts will still fail with the real extraction error at download time.
    if is_facebook(url):
        logger.warning("Facebook metadata extraction failed; deferring to download fallbacks: %s", last_err[:240])
        return MediaInfo("فيديو من Facebook", None, None, url, "facebook-fallback"), ""
    return None, last_err or "extract failed"


def _expected_size(info: dict) -> int:
    """Size yt-dlp expects for the chosen format(s), 0 when it does not know."""
    size = int(info.get("filesize") or info.get("filesize_approx") or 0)
    if not size and info.get("requested_formats"):
        size = sum(int(f.get("filesize") or f.get("filesize_approx") or 0) for f in info["requested_formats"])
    return size


def _too_large_error(size: int) -> str:
    # "too large" is what friendly_reason() turns into the Arabic "choose a lower quality" message.
    return f"file too large ({size // (1024*1024)}MB > limit {MAX_FILE_BYTES // (1024*1024)}MB) — جرّب جودة أقل"


async def download_media(url: str, quality: str = "720", media_type: str = "video") -> tuple[DownloadResult | None, str]:
    url = normalize_url(url)
    if is_facebook(url) and re.search(r"(fb\.watch|fb\.com/|facebook\.com/share/)", url, re.I):
        url = normalize_url(await resolve_redirects(url))
    audio_only = media_type in ("audio", "voice")
    errors: list[str] = []
    if is_tiktok(url) or re.search(r"(vm\.|vt\.)", url, re.I):
        result, err = await _tikwm_download(url, audio_only=audio_only)
        if result:
            return result, ""
        errors.append(err or "tikwm failed")
    tmp = tempfile.mkdtemp(prefix="mediabot_")
    try:
        import yt_dlp
    except Exception as e:
        errors.append(f"yt-dlp missing: {e}")
        yt_dlp = None  # type: ignore
    if yt_dlp is not None:
        def _opts(outdir: str) -> dict[str, Any]:
            o: dict[str, Any] = {
                "quiet": True,
                "no_warnings": True,
                "noprogress": True,
                "restrictfilenames": True,
                "noplaylist": True,
                "socket_timeout": 30,
                "retries": 2,
                "force_ipv4": True,
                "outtmpl": os.path.join(outdir, "%(id)s.%(ext)s"),
                "concurrent_fragment_downloads": 1,
                "buffersize": 16 * 1024,
                "http_chunk_size": 1_048_576,
                "max_filesize": MAX_FILE_BYTES,
            }
            ck = _write_cookies_file()
            if ck:
                o["cookiefile"] = ck
            px = _proxy()
            if px:
                o["proxy"] = px
            if audio_only:
                o["format"] = "bestaudio/best"
                o["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3" if media_type == "audio" else "opus", "preferredquality": "192"}]
            else:
                # Separate video+audio merged by ffmpeg first: on YouTube the only single file is
                # usually format 18 (360p), so putting best[height<=h] first sent 720/480 as 360p.
                # H.264/AAC first (plays everywhere in Telegram), then any codec, then single files.
                # The [filesize<?…] copies pick a smaller variant when the size is known to be over
                # the limit (unknown sizes pass); the unguarded fallbacks after them keep old behaviour.
                h = {"360": 360, "480": 480, "720": 720}.get(quality, 720)
                fit = f"[filesize<?{MAX_FILE_BYTES}]"
                fmt = "/".join((
                    f"bv*[height<={h}][ext=mp4]{fit}+ba[ext=m4a]",
                    f"bv*[height<={h}]{fit}+ba",
                    f"b[height<={h}]{fit}",
                    f"bv*[height<={h}]+ba",
                    f"b[height<={h}]",
                    "bv*+ba",
                    "best",
                ))
                o["format"] = fmt
                o["merge_output_format"] = "mp4"
                o.setdefault("postprocessors", []).append(
                    {"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"}
                )
            return o
        attempts: list[dict[str, Any]] = []
        if is_facebook(url):
            # Facebook often serves different formats depending on request
            # headers and format selection. Retry a small bounded set.
            for fmt in (
                "best[ext=mp4]/best",
                "bestvideo[ext=mp4]+bestaudio/best[ext=mp4]/best",
                "best",
            ):
                o = _opts(tmp)
                o["format"] = fmt if not audio_only else "bestaudio/best"
                o["http_headers"] = {
                    "User-Agent": _UA,
                    "Referer": "https://www.facebook.com/",
                    "Accept-Language": "en-US,en;q=0.9",
                }
                o["extractor_retries"] = 2
                o["fragment_retries"] = 2
                attempts.append(o)
        elif is_youtube(url):
            for clients in _YT_CLIENT_GROUPS:
                o = _opts(tmp)
                o["extractor_args"] = {"youtube": {"player_client": clients}}
                attempts.append(o)
            attempts.append(_opts(tmp))
        elif is_tiktok(url):
            for host in _TIKTOK_API_HOSTS:
                o = _opts(tmp)
                o["extractor_args"] = {"tiktok": {"api_hostname": [host]}}
                o["http_headers"] = {"User-Agent": _UA, "Referer": "https://www.tiktok.com/"}
                attempts.append(o)
        else:
            attempts.append(_opts(tmp))
        for opts in attempts:
            try:
                def _run_dl(o=opts) -> tuple[str | None, str, str | None, int]:
                    with yt_dlp.YoutubeDL(o) as ydl:
                        info = ydl.extract_info(url, download=True)
                        if not info:
                            return None, "", None, 0
                        if info.get("_type") == "playlist" and info.get("entries"):
                            entry = next((e for e in info["entries"] if e), None)
                            if entry:
                                info = entry
                        expected = _expected_size(info)
                        title = (info.get("title") or info.get("fulltitle") or "")[:120]
                        thumb = info.get("thumbnail") or (
                            (info.get("thumbnails") or [{}])[-1].get("url") if info.get("thumbnails") else None
                        )
                        if "requested_downloads" in info and info["requested_downloads"]:
                            path = info["requested_downloads"][0].get("filepath")
                        else:
                            path = ydl.prepare_filename(info)
                        return path, title, thumb, expected
                path_s, dl_title, dl_thumb, expected_size = await asyncio.wait_for(asyncio.to_thread(_run_dl), timeout=DOWNLOAD_TIMEOUT)
                # FFmpeg post-processors may change the extension after
                # yt-dlp reports filepath. Resolve the actual output first.
                p = Path(path_s) if path_s else None
                if p is None or not p.exists():
                    candidates = [x for x in Path(tmp).glob("*") if x.is_file() and x.stat().st_size > 1000]
                    p = max(candidates, key=lambda x: x.stat().st_mtime, default=None)
                if (p is None or not p.exists()) and expected_size > MAX_FILE_BYTES:
                    # yt-dlp's max_filesize skips the file without an error: the info came back, no
                    # file did. Other clients would only fetch the same too-large file, so stop here.
                    shutil.rmtree(tmp, ignore_errors=True)
                    return None, _too_large_error(expected_size)
                if p is not None and p.exists() and p.stat().st_size > 1000:
                        size = p.stat().st_size
                        if size > MAX_FILE_BYTES:
                            try:
                                shutil_rm = __import__("shutil")
                                shutil_rm.rmtree(tmp, ignore_errors=True)
                            except Exception:
                                pass
                            return None, _too_large_error(size)
                        nice_title = (dl_title or "").strip() or p.stem[:120]
                        return DownloadResult(
                            path=p,
                            title=nice_title[:120],
                            media_type=media_type if media_type in ("audio", "voice") else "video",
                            filesize=size,
                            thumbnail=dl_thumb,
                        ), ""
            except Exception as e:
                low = str(e).lower()
                if "max-filesize" in low or "max_filesize" in low or "larger than max" in low:
                    shutil.rmtree(tmp, ignore_errors=True)
                    return None, f"yt-dlp: file too large ({e})"[:300]
                errors.append(f"yt-dlp: {type(e).__name__}: {e}")
                continue
    # Cobalt's public API rejects every request without an API key (confirmed
    # in Render logs: error.api.auth.jwt.missing), so without COBALT_API_KEY it
    # only burns time and adds noise to the error. Try it only when keyed.
    if (os.environ.get("COBALT_API_KEY") or "").strip():
        try:
            from services.cobalt import cobalt_download_to_file
            cobalt_path, cobalt_title, cobalt_err = await cobalt_download_to_file(url, quality=quality, audio_only=audio_only)
            if cobalt_path:
                return DownloadResult(path=cobalt_path, title=cobalt_title or "media", media_type="audio" if audio_only else "video", filesize=cobalt_path.stat().st_size), ""
            errors.append(cobalt_err or "cobalt failed")
        except Exception as e:
            errors.append(f"cobalt: {e}")
    try:
        shutil.rmtree(tmp, ignore_errors=True)
    except Exception:
        pass
    gc.collect()
    joined = " | ".join(errors[-4:]) if errors else "download failed"
    return None, joined


def cleanup_download_directory(path: Path | None) -> bool:
    """Remove only downloader-owned temporary directories, never arbitrary paths."""
    if path is None:
        return False

    parent = Path(path).parent
    temp_root = Path(tempfile.gettempdir()).resolve()
    try:
        resolved_parent = parent.resolve()
        resolved_parent.relative_to(temp_root)
    except (OSError, ValueError):
        return False

    if not resolved_parent.name.startswith(("mediabot_", "tikwm_", "cobalt_")):
        return False

    if not resolved_parent.is_dir():
        return False

    shutil.rmtree(resolved_parent, ignore_errors=True)
    return not resolved_parent.exists()
