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
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from PIL import Image, ImageStat

UA = {"User-Agent": "ShamAI-content/1.0 (+https://github.com/jonsnow-org/Ttbik)"}
STYLE = ("no people, no humans, no faces. Cinematic editorial still life or landscape, rich natural colours, soft volumetric light, "
         "ultra detailed, sharp focus, 8k, clean composition with the subject centred, no text, no letters, no screens with writing, no watermark, no logo")
# pillars whose pictures should be real photos first (factual subjects with good free photos on Wikimedia Commons)
# never a brand's mark or a screenshot as an illustration (it can be someone else's trademark and says nothing about the idea)
NOT_A_PICTURE = re.compile(r"logo|icon|emblem|wordmark|trademark|seal of|coat of arms|screenshot|signature|banner|poster|album cover", re.I)
REAL_FIRST = {"space", "history", "geography", "science", "body", "language"}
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


def _save(im: Image.Image, out: Path) -> tuple[int, int]:
    """Saves at 1440 px on the long side; a small picture is enlarged with Lanczos and a light sharpening pass."""
    from PIL import ImageFilter
    w, h = im.size
    k = 1440 / max(w, h)
    if abs(k - 1) > 0.01:
        im = im.resize((round(w * k), round(h * k)), Image.LANCZOS)
        if k > 1.15:
            im = im.filter(ImageFilter.UnsharpMask(radius=2.2, percent=70, threshold=2))
    im.save(out, "JPEG", quality=93, optimize=True, progressive=True)
    return w, h


_cf_off = False
_last_poll = 0.0


def cloudflare(prompt: str, seed: int) -> Image.Image | None:
    global _cf_used, _cf_off
    acc, tok = os.environ.get("CLOUDFLARE_ACCOUNT_ID"), os.environ.get("CLOUDFLARE_API_TOKEN")
    if not acc or not tok or _cf_off or _cf_used >= MAX_CF_PER_RUN:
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
        if "401" in str(e) or "403" in str(e):
            _cf_off = True  # this token has no Workers AI right: do not ask again in this run
        return None


_poll_off = False


def pollinations(prompt: str, seed: int) -> Image.Image | None:
    """Anonymous Pollinations: flux first, then its other free models; stops for the run after repeated refusals (402/429)."""
    global _last_poll, _poll_off
    if _poll_off:
        return None
    q = urllib.parse.quote(f"{prompt}. {STYLE}")
    refused = 0
    for model in ("flux", "turbo", ""):
        url = f"https://image.pollinations.ai/prompt/{q}?width=1080&height=1350&nologo=true&private=true&seed={seed}" + (f"&model={model}" if model else "")
        # the anonymous tier allows about one picture every 15 seconds
        time.sleep(max(0.0, 16 - (time.time() - _last_poll)))
        _last_poll = time.time()
        try:
            im = _usable(_get(url, timeout=150))
            if im:
                return im
        except Exception as e:  # noqa: BLE001
            print(f"pollinations {model or 'default'}: {str(e)[:100]}")
            if "402" in str(e) or "429" in str(e):
                refused += 1
    if refused >= 3:
        _poll_off = True
        print("pollinations refuses anonymous pictures now: using free photos and motion scenes for the rest of this video")
    return None


def openverse(query: str, used: set[str] | None = None) -> tuple[Image.Image, dict[str, str]] | None:
    """Openverse (free catalogue of openly licensed photos, no key): large photos that allow commercial use and changes."""
    api = "https://api.openverse.org/v1/images/?" + urllib.parse.urlencode(
        {"q": query, "license_type": "commercial,modification", "size": "large", "page_size": 8, "mature": "false"})
    try:
        rows = json.loads(_get(api, timeout=30)).get("results") or []
    except Exception as e:  # noqa: BLE001
        print(f"openverse: {str(e)[:100]}")
        return None
    print(f"openverse '{query}': {len(rows)} results")
    for r in rows:
        page = r.get("foreign_landing_url") or r.get("url") or ""
        if used and page in used or min(r.get("width") or 0, r.get("height") or 0) < 900 or NOT_A_PICTURE.search(str(r.get("title") or "")):
            continue
        try:
            im = _usable(_get(r["url"], timeout=60))
        except Exception:  # noqa: BLE001
            continue
        if im:
            lic = f"CC {str(r.get('license', '')).upper()} {r.get('license_version', '')}".strip()
            return im, {"title": str(r.get("title") or query)[:60], "author": str(r.get("creator") or "Openverse")[:60], "license": lic, "url": page}
    return None


def wiki_lead(ref: dict[str, str]) -> tuple[Image.Image, dict[str, str]] | None:
    """The reference article's own lead picture (relevant by construction), when its licence is free."""
    if not ref.get("title") or not ref.get("lang"):
        return None
    api = f"https://{ref['lang']}.wikipedia.org/w/api.php?" + urllib.parse.urlencode(
        {"action": "query", "format": "json", "prop": "pageimages", "piprop": "name", "redirects": 1, "titles": ref["title"]})
    try:
        page = next(iter(json.loads(_get(api, timeout=30))["query"]["pages"].values()))
        name = page.get("pageimage")
    except Exception:  # noqa: BLE001
        return None
    return commons_file(name) if name and re.search(r"\.jpe?g$", name, re.I) else None  # photos, not diagrams


def _credit_ok(meta: dict[str, Any]) -> str:
    lic = (meta.get("LicenseShortName") or {}).get("value", "")
    if not any(k in lic for k in ("CC BY", "CC0", "Public domain", "PD")) or "NC" in lic or "ND" in lic:
        return ""
    return lic


def commons_file(name: str) -> tuple[Image.Image, dict[str, str]] | None:
    import re
    api = "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode({
        "action": "query", "format": "json", "titles": f"File:{name}", "prop": "imageinfo", "iiprop": "url|size|extmetadata", "iiurlwidth": 1440})
    try:
        p = next(iter(json.loads(_get(api, timeout=30))["query"]["pages"].values()))
        ii = (p.get("imageinfo") or [{}])[0]
        meta = ii.get("extmetadata") or {}
        lic = _credit_ok(meta)
        if not lic or min(ii.get("width", 0), ii.get("height", 0)) < 600:
            return None
        im = _usable(_get(ii.get("thumburl") or ii["url"], timeout=60))
    except Exception as e:  # noqa: BLE001
        print(f"wiki image: {str(e)[:100]}")
        return None
    if not im:
        return None
    artist = re.sub(r"<[^>]+>", "", (meta.get("Artist") or {}).get("value", "")).strip()[:60] or "Wikimedia Commons"
    return im, {"title": name, "author": artist, "license": lic, "url": ii.get("descriptionurl", "")}


def commons(query: str, used: set[str] | None = None) -> tuple[Image.Image, dict[str, str]] | None:
    api = "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode({
        "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6, "gsrlimit": 8,
        "gsrsearch": f"filetype:bitmap {query}", "prop": "imageinfo", "iiprop": "url|size|extmetadata", "iiurlwidth": 1440})
    try:
        pages = (json.loads(_get(api, timeout=30)).get("query") or {}).get("pages") or {}
    except Exception as e:  # noqa: BLE001
        print(f"commons: {str(e)[:120]}")
        return None
    print(f"commons '{query}': {len(pages)} results")
    for p in sorted(pages.values(), key=lambda x: x.get("index", 99)):
        ii = (p.get("imageinfo") or [{}])[0]
        meta = ii.get("extmetadata") or {}
        lic = (meta.get("LicenseShortName") or {}).get("value", "")
        if not any(k in lic for k in ("CC BY", "CC0", "Public domain", "PD")) or "NC" in lic or "ND" in lic:
            continue
        if min(ii.get("width", 0), ii.get("height", 0)) < 900 or (used and ii.get("descriptionurl") in used) or NOT_A_PICTURE.search(p.get("title", "")):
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


def _queries(q: str) -> list[str]:
    """The search phrase, then shorter forms of it (Commons search matches every word, so long phrases find nothing)."""
    w = q.split()
    out = [q] + [" ".join(w[:n]) for n in (3, 2) if len(w) > n]
    return list(dict.fromkeys(x for x in out if x))


def scene_images(scenes: list[dict[str, Any]], out_dir: Path, seed: int, ref: dict[str, str] | None = None, category: str = "") -> list[dict[str, Any]]:
    """Returns per scene {"file": name|None, "source": ..., "credit": {...}|None, "size": [w, h]}."""
    out_dir.mkdir(parents=True, exist_ok=True)
    rnd = random.Random(seed)
    real_first = category in REAL_FIRST
    used: set[str] = set()
    res = []
    for k, sc in enumerate(scenes):
        prompt, s = sc.get("visual", ""), rnd.randint(1, 10**6)
        item: dict[str, Any] = {"file": None, "source": "motion", "credit": None, "size": None}
        # the closing «follow us» scene shows the video's own first picture again (no search for an unrelated one)
        if k == len(scenes) - 1 and k > 0 and "تابع" in re.sub(r"[\u064B-\u0652]", "", str(sc.get("say", ""))) and res and res[0]["file"]:
            res.append({**res[0], "credit": None, "source": res[0]["source"] + " (again)"})
            print(f"scene {k}: first picture again")
            continue
        im = None

        def real() -> Image.Image | None:
            if k == 0 and ref:
                got = wiki_lead(ref)
                if got and got[1]["url"] not in used:
                    used.add(got[1]["url"])
                    item.update(credit=got[1], source="wikipedia")
                    return got[0]
            for q in _queries(sc.get("query") or ""):
                for name, fn in (("wikimedia", commons), ("openverse", openverse)):
                    got = fn(q, used)
                    if got:
                        used.add(got[1]["url"])
                        item.update(credit=got[1], source=name)
                        return got[0]
            return None

        def ai() -> Image.Image | None:
            got = cloudflare(prompt, s)
            if got:
                item["source"] = "cloudflare-flux"
                return got
            got = pollinations(prompt, s)
            if got:
                item["source"] = "pollinations-flux"
            return got

        for source in ((real, ai) if real_first else (ai, real)):
            im = source()
            if im is not None:
                break
        if im is not None:
            name = f"scene{k}.jpg"
            item["size"] = list(_save(im, out_dir / name))
            item["file"] = name
        print(f"scene {k}: {item['source']} {item['size']}")
        res.append(item)
    return res
