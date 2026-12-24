"""One picture per scene, free sources only, best first:

1. Cloudflare Workers AI (flux-1-schnell) on the account's free daily allowance (CLOUDFLARE_ACCOUNT_ID / CLOUDFLARE_API_TOKEN).
   A hard cap per run keeps it far below the free 10,000 daily units (one picture costs about 70).
2. Pollinations (flux, anonymous, free).
3. Wikimedia Commons (freely licensed photo; its author and licence go into the video description).
4. Nothing: the video draws an animated colour scene for that idea instead (never a broken frame).

Every picture is checked (real JPEG/PNG, at least 512 px, not a flat image) and saved as a 1440 px JPEG.
"""
from __future__ import annotations

import base64
import io
import json
import os
import random
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from PIL import Image, ImageStat

UA = {"User-Agent": "ShamAI-content/1.0 (+https://github.com/jonsnow-org/Ttbik)"}
STYLE = ("cinematic editorial illustration, rich natural colours, soft volumetric light, high detail, sharp focus, "
         "clean composition with the subject centred, no text, no letters, no watermark, no logo, no people's faces")
MAX_CF_PER_RUN = int(os.environ.get("CONTENT_CF_MAX", "10"))
_cf_used = 0


def _get(url: str, data: bytes | None = None, headers: dict | None = None, timeout: int = 120) -> bytes:
    req = urllib.request.Request(url, data=data, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _usable(raw: bytes) -> Image.Image | None:
    try:
        im = Image.open(io.BytesIO(raw))
        im.load()
    except Exception:  # noqa: BLE001
        return None
    if min(im.size) < 512:
        return None
    im = im.convert("RGB")
    if max(ImageStat.Stat(im.resize((64, 64))).stddev) < 12:  # blank or near-flat picture
        return None
    return im


def _save(im: Image.Image, out: Path) -> None:
    w, h = im.size
    k = 1440 / max(w, h)
    if k < 1:
        im = im.resize((round(w * k), round(h * k)), Image.LANCZOS)
    im.save(out, "JPEG", quality=92, optimize=True, progressive=True)


def cloudflare(prompt: str, seed: int) -> Image.Image | None:
    global _cf_used
    acc, tok = os.environ.get("CLOUDFLARE_ACCOUNT_ID"), os.environ.get("CLOUDFLARE_API_TOKEN")
    if not acc or not tok or _cf_used >= MAX_CF_PER_RUN:
        return None
    _cf_used += 1
    url = f"https://api.cloudflare.com/client/v4/accounts/{acc}/ai/run/@cf/black-forest-labs/flux-1-schnell"
    body = json.dumps({"prompt": f"{prompt}. {STYLE}", "steps": 6, "seed": seed}).encode()
    try:
        res = json.loads(_get(url, body, {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}, 90))
        img = (res.get("result") or {}).get("image")
        return _usable(base64.b64decode(img)) if img else None
    except Exception as e:  # noqa: BLE001
        print(f"cloudflare image: {str(e)[:120]}")
        return None


def pollinations(prompt: str, seed: int) -> Image.Image | None:
    q = urllib.parse.quote(f"{prompt}. {STYLE}")
    url = f"https://image.pollinations.ai/prompt/{q}?width=1080&height=1350&model=flux&nologo=true&private=true&seed={seed}"
    for wait in (0, 20):
        time.sleep(wait)
        try:
            im = _usable(_get(url, timeout=150))
            if im:
                return im
        except Exception as e:  # noqa: BLE001
            print(f"pollinations: {str(e)[:120]}")
    return None


def commons(query: str) -> tuple[Image.Image, dict[str, str]] | None:
    api = "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode({
        "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6, "gsrlimit": 8,
        "gsrsearch": f"filetype:bitmap {query}", "prop": "imageinfo", "iiprop": "url|size|extmetadata", "iiurlwidth": 1440})
    try:
        pages = (json.loads(_get(api, timeout=30)).get("query") or {}).get("pages") or {}
    except Exception as e:  # noqa: BLE001
        print(f"commons: {str(e)[:120]}")
        return None
    for p in sorted(pages.values(), key=lambda x: x.get("index", 99)):
        ii = (p.get("imageinfo") or [{}])[0]
        meta = ii.get("extmetadata") or {}
        lic = (meta.get("LicenseShortName") or {}).get("value", "")
        if not any(k in lic for k in ("CC BY", "CC0", "Public domain", "PD")) or "NC" in lic or "ND" in lic:
            continue
        if min(ii.get("width", 0), ii.get("height", 0)) < 700:
            continue
        try:
            im = _usable(_get(ii.get("thumburl") or ii["url"], timeout=60))
        except Exception:  # noqa: BLE001
            continue
        if im:
            import re
            artist = re.sub(r"<[^>]+>", "", (meta.get("Artist") or {}).get("value", "")).strip()[:60] or "Wikimedia Commons"
            return im, {"title": p.get("title", "").replace("File:", ""), "author": artist, "license": lic,
                        "url": ii.get("descriptionurl", "")}
    return None


def scene_images(scenes: list[dict[str, Any]], out_dir: Path, seed: int) -> list[dict[str, Any]]:
    """Returns per scene {"file": name|None, "source": ..., "credit": {...}|None}."""
    out_dir.mkdir(parents=True, exist_ok=True)
    rnd = random.Random(seed)
    res = []
    for k, sc in enumerate(scenes):
        prompt, s = sc.get("visual", ""), rnd.randint(1, 10**6)
        item: dict[str, Any] = {"file": None, "source": "motion", "credit": None}
        im = cloudflare(prompt, s)
        if im:
            item["source"] = "cloudflare-flux"
        else:
            im = pollinations(prompt, s)
            if im:
                item["source"] = "pollinations-flux"
        if im is None and sc.get("query"):
            got = commons(sc["query"])
            if got:
                im, item["credit"] = got
                item["source"] = "wikimedia"
        if im is not None:
            name = f"scene{k}.jpg"
            _save(im, out_dir / name)
            item["file"] = name
        print(f"scene {k}: {item['source']}")
        res.append(item)
    return res
