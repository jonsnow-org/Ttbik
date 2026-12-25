"""Real video footage for each scene, free sources only, best first:

1. Pexels videos (free API key in PEXELS_API_KEY; free to use, no attribution needed),
2. Pixabay videos (free API key in PIXABAY_API_KEY; free to use),
3. NASA Image and Video Library (public domain, no key) for space, Earth and weather,
4. Wikimedia Commons video (free licences, no key; author and licence go into the description).

Every clip is downloaded, checked (real video, at least 720 px on its short side, long enough), and cut to the scene's length,
cropped to the frame (1080x1920 for Shorts, 1920x1080 for long videos) and encoded at 30 fps with no audio.
"""
from __future__ import annotations

import json
import os
import random
import re
import subprocess
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

UA = {"User-Agent": "ShamAI-content/1.0 (+https://github.com/jonsnow-org/Ttbik)"}
MIN_SIDE = 720
# talking heads, events and screen recordings say nothing about the idea and often carry English text
NOT_FOOTAGE = re.compile(r"interview|conference|briefing|press|talk|webinar|podcast|panel|lecture|meeting|ceremony|speech|q ?& ?a|"
                         r"live|broadcast|update|news|award|outreach|students|teacher|classroom|screen ?record|tutorial|slides|chat with|"
                         r"what'?s up|interviews|hangout|social|event|launch day|countdown|celebrat", re.I)


NOT_STOCK = re.compile(r"green ?screen|chroma|subscribe|youtube|like button|intro|outro|logo|animation|animated|render|cgi|3d|fantasy|"
                       r"ai[- ]generated|generated|abstract|motion graphics|particles|tunnel|fractal|wallpaper|template|overlay|countdown|\btext\b|"
                       r"\bhud\b|infographic|hologram|\bicons?\b|check ?mark|\btick\b|\bui\b|interface|futuristic|digital art|illustration|cartoon|"
                       r"\bgraph|\bchart|loop(?:able)?\b|transition|glitch|neon lines", re.I)


GRIM = re.compile(r"fire|flame|burn|explo|smoke|crash|accident|blood|war\b|weapon|gun|disaster|broken|crack", re.I)


def _grim(tags: str, q: str) -> bool:
    """Fire, crashes or damage illustrate a scene only when the scene itself is about them (a burning phone is no battery tip)."""
    return bool(GRIM.search(tags)) and not GRIM.search(q)


def _fits(text: str, q: str) -> bool:
    """A clip whose title/description mentions none of the search words, or describes an event, is not used."""
    if NOT_FOOTAGE.search(text):
        return False
    words = [w for w in re.findall(r"[a-z]{3,}", q.lower()) if w not in {"the", "and", "from", "with", "view", "footage", "aerial", "close"}]
    t = text.lower()
    return not words or sum(1 for w in words if w in t) >= max(1, len(words) // 2)


def _get(url: str, headers: dict | None = None, timeout: int = 60) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={**UA, **(headers or {})}), timeout=timeout) as r:
        return r.read()


def _json(url: str, headers: dict | None = None) -> Any:
    return json.loads(_get(url, headers, 30).decode("utf-8"))


def probe(path: Path) -> dict[str, float]:
    try:
        out = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height:format=duration",
                                       "-of", "json", str(path)], timeout=60).decode()
        j = json.loads(out)
        s = (j.get("streams") or [{}])[0]
        return {"w": float(s.get("width") or 0), "h": float(s.get("height") or 0), "d": float((j.get("format") or {}).get("duration") or 0)}
    except Exception:  # noqa: BLE001
        return {"w": 0, "h": 0, "d": 0}


# ------------------------------------------------------------------ sources: each returns candidates [{url, w, h, d, credit}]
def pexels(q: str, vertical: bool) -> list[dict[str, Any]]:
    key = os.environ.get("PEXELS_API_KEY", "").strip()
    if not key:
        return []
    url = "https://api.pexels.com/videos/search?" + urllib.parse.urlencode(
        {"query": q, "per_page": 12, "orientation": "portrait" if vertical else "landscape", "size": "medium"})
    try:
        rows = _json(url, {"Authorization": key}).get("videos") or []
    except Exception as e:  # noqa: BLE001
        print(f"pexels: {str(e)[:100]}")
        return []
    out = []
    for v in rows:
        if NOT_STOCK.search(str(v.get("url", ""))) or _grim(str(v.get("url", "")), q):
            continue
        files = [f for f in v.get("video_files") or [] if f.get("file_type") == "video/mp4" and min(f.get("width") or 0, f.get("height") or 0) >= MIN_SIDE]
        if not files:
            continue
        # the smallest file that still fills the frame sharply (1080 on the short side), else the largest
        files.sort(key=lambda f: min(f["width"], f["height"]))
        best = next((f for f in files if min(f["width"], f["height"]) >= 1080), files[-1])
        out.append({"url": best["link"], "w": best["width"], "h": best["height"], "d": v.get("duration") or 0, "src": "pexels",
                    "page": v.get("url", ""), "credit": None, "thumb": v.get("image", "")})
    return out


def pixabay(q: str, vertical: bool) -> list[dict[str, Any]]:
    key = os.environ.get("PIXABAY_API_KEY", "").strip()
    if not key:
        return []
    try:
        rows = _json("https://pixabay.com/api/videos/?" + urllib.parse.urlencode({"key": key, "q": q, "per_page": 12, "safesearch": "true"})).get("hits") or []
    except Exception as e:  # noqa: BLE001
        print(f"pixabay: {str(e)[:100]}")
        return []
    out = []
    for v in rows:
        tags = str(v.get("tags", ""))
        if NOT_STOCK.search(tags) or _grim(tags, q) or not _fits(tags, q):
            continue
        vids = v.get("videos") or {}
        f = next((vids[k] for k in ("large", "medium") if vids.get(k, {}).get("url") and min(vids[k].get("width", 0), vids[k].get("height", 0)) >= MIN_SIDE), None)
        if f:
            thumb = f.get("thumbnail") or (vids.get("small") or {}).get("thumbnail") or ""
            out.append({"url": f["url"], "w": f["width"], "h": f["height"], "d": v.get("duration") or 0, "src": "pixabay", "page": v.get("pageURL", ""), "credit": None,
                        "thumb": thumb})
    return out


NASA_GEAR = re.compile(r"rocket|launch|orion|artemis|capsule|spacecraft|shuttle|\bsls\b|booster|astronaut|crew|mission|test|spacex|module", re.I)


def nasa(q: str, vertical: bool) -> list[dict[str, Any]]:
    try:
        items = _json("https://images-api.nasa.gov/search?" + urllib.parse.urlencode({"q": q, "media_type": "video"}))["collection"]["items"][:25]
    except Exception as e:  # noqa: BLE001
        print(f"nasa: {str(e)[:100]}")
        return []
    out = []
    for it in items:
        d0 = (it.get("data") or [{}])[0]
        nid, title = d0.get("nasa_id", ""), d0.get("title", "")
        nthumb = next((l.get("href", "") for l in it.get("links") or [] if l.get("render") == "image" or str(l.get("href", "")).endswith(".jpg")), "")
        if not _fits(f"{title} {d0.get('description', '')[:400]} {' '.join(d0.get('keywords') or [])}", q):
            continue
        # NASA's own gear (rockets, capsules, logos) fits a scene only when the scene is about it
        if NASA_GEAR.search(title) and not NASA_GEAR.search(q):
            continue
        try:
            files = [x["href"] for x in _json(f"https://images-api.nasa.gov/asset/{urllib.parse.quote(nid)}")["collection"]["items"]]
        except Exception:  # noqa: BLE001
            continue
        mp4 = [f for f in files if f.endswith(".mp4")]
        pick = next((f for k in ("~large.mp4", "~orig.mp4", "~medium.mp4") for f in mp4 if f.endswith(k)), None)
        if pick:
            out.append({"url": pick.replace("http://", "https://"), "w": 0, "h": 0, "d": 0, "src": "nasa", "page": f"https://images.nasa.gov/details/{nid}",
                        "thumb": nthumb.replace("http://", "https://"),
                        "credit": {"title": title[:60], "author": "NASA", "license": "Public domain", "url": f"https://images.nasa.gov/details/{nid}"}})
    return out


def commons_video(q: str, vertical: bool) -> list[dict[str, Any]]:
    try:
        api = "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode({
            "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6, "gsrlimit": 10, "gsrsearch": f"filetype:video {q}",
            "prop": "videoinfo", "viprop": "url|size|derivatives|extmetadata", "viurlwidth": 640})
        pages = (_json(api).get("query") or {}).get("pages") or {}
    except Exception as e:  # noqa: BLE001
        print(f"commons video: {str(e)[:100]}")
        return []
    out = []
    for p in sorted(pages.values(), key=lambda x: x.get("index", 99)):
        vi = (p.get("videoinfo") or [{}])[0]
        meta = vi.get("extmetadata") or {}
        desc = re.sub(r"<[^>]+>", "", (meta.get("ImageDescription") or {}).get("value", ""))[:400]
        if not _fits(f"{p.get('title', '')} {desc}", q) or _grim(f"{p.get('title', '')} {desc}", q):
            continue
        lic = (meta.get("LicenseShortName") or {}).get("value", "")
        if not any(k in lic for k in ("CC BY", "CC0", "Public domain", "PD")) or "NC" in lic or "ND" in lic:
            continue
        ders = [d for d in vi.get("derivatives") or [] if d.get("src") and min(int(d.get("width") or 0), int(d.get("height") or 0)) >= MIN_SIDE]
        ders.sort(key=lambda d: int(d.get("height") or 0))
        d = next((x for x in ders if min(int(x["width"]), int(x["height"])) >= 1080), ders[-1] if ders else None)
        if not d and min(vi.get("width", 0), vi.get("height", 0)) >= MIN_SIDE:
            d = {"src": vi.get("url"), "width": vi.get("width"), "height": vi.get("height")}
        if not d:
            continue
        artist = re.sub(r"<[^>]+>", "", (meta.get("Artist") or {}).get("value", "")).strip()[:60] or "Wikimedia Commons"
        out.append({"url": d["src"], "w": int(d.get("width") or 0), "h": int(d.get("height") or 0), "d": float(vi.get("duration") or 0), "src": "wikimedia",
                    "thumb": vi.get("thumburl", ""),
                    "page": vi.get("descriptionurl", ""), "credit": {"title": p.get("title", "").replace("File:", "")[:60], "author": artist, "license": lic,
                                                                    "url": vi.get("descriptionurl", "")}})
    return out


SOURCES = [pexels, pixabay, nasa, commons_video]


def available() -> list[str]:
    s = []
    if os.environ.get("PEXELS_API_KEY"):
        s.append("pexels")
    if os.environ.get("PIXABAY_API_KEY"):
        s.append("pixabay")
    return s + ["nasa", "wikimedia"]


def clip_ok(path: Path, dur: float) -> tuple[bool, str]:
    """Looks at three frames of a clip: no talking head (a large face) and no burned-in captions or slides (much Latin text).
    Uses OpenCV's face detector and Tesseract OCR when they are installed; without them every clip passes."""
    try:
        import cv2  # type: ignore
        casc = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    except Exception as e:  # noqa: BLE001
        print(f"  clip check unavailable: {str(e)[:80]}")
        return True, "no checker"
    import shutil
    faces = texty = keyed = 0
    for i, t in enumerate((dur * 0.2, dur * 0.5, dur * 0.8)):
        img = path.with_suffix(f".chk{i}.jpg")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(path), "-frames:v", "1", "-vf", "scale=960:-2", str(img)], timeout=60)
        frame = cv2.imread(str(img))
        if frame is None:
            continue
        b, g, r = frame[..., 0].astype(int), frame[..., 1].astype(int), frame[..., 2].astype(int)
        # a chroma-key background (pure green or blue screen) means an overlay, not real footage
        if float(((g > 140) & (g > r + 60) & (g > b + 60)).mean()) > 0.3 or float(((b > 140) & (b > r + 80) & (b > g + 50)).mean()) > 0.45:
            keyed += 1
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        h, w = gray.shape
        found = casc.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=6, minSize=(int(w * 0.07), int(w * 0.07)))
        if any(fw * fh > 0.02 * w * h for (_x, _y, fw, fh) in found):
            faces += 1
        if shutil.which("tesseract"):
            txt = subprocess.run(["tesseract", str(img), "-", "--psm", "11", "-l", "eng"], capture_output=True, text=True, timeout=60).stdout
            if len(re.findall(r"\b[A-Za-z]{4,}\b", txt)) >= 4:
                texty += 1
    if keyed >= 1:
        return False, "a green or blue screen overlay"
    if faces >= 2:
        return False, "a person talking to the camera"
    if texty >= 2:
        return False, "text burned into the picture"
    return True, "ok"


def _bars(src: Path, start: float) -> str:
    """Black bars baked into a clip (letterbox): returns an ffmpeg crop that removes them, or ''."""
    try:
        r = subprocess.run(["ffmpeg", "-ss", f"{start + 0.5:.2f}", "-i", str(src), "-t", "2", "-vf", "cropdetect=24:2:0", "-f", "null", "-"],
                           capture_output=True, text=True, timeout=120)
        found = re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)", r.stderr)
        if not found:
            return ""
        w, h, x, y = map(int, found[-1])
        info = probe(src)
        if info["w"] and info["h"] and w * h < 0.9 * info["w"] * info["h"] and w * h > 0.3 * info["w"] * info["h"]:
            return f"crop={w}:{h}:{x}:{y}"
    except Exception:  # noqa: BLE001
        pass
    return ""


def _cut(src: Path, out: Path, start: float, dur: float, vertical: bool, loop: bool = False) -> bool:
    W, H = (1080, 1920) if vertical else (1920, 1080)
    crop = _bars(src, start)
    vf = (f"{crop + ',' if crop else ''}scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H},fps=30,"
          f"eq=contrast=1.04:saturation=1.08,setsar=1,format=yuv420p")
    r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *(["-stream_loop", "-1"] if loop else []), "-ss", f"{start:.2f}", "-i", str(src), "-t", f"{dur:.2f}", "-an", "-vf", vf,
                        "-c:v", "libx264", "-preset", "medium", "-crf", "17", "-movflags", "+faststart", str(out)], timeout=600)
    return r.returncode == 0 and probe(out)["d"] >= dur - 0.3


def scene_clips(scenes: list[dict[str, Any]], durations: list[float], work: Path, vertical: bool, seed: int, subject: str = "") -> list[dict[str, Any]]:
    """For every scene: {"file": name|None, "source", "credit", "page"}. Never the same clip twice in one video."""
    work.mkdir(parents=True, exist_ok=True)
    raw = work / "raw"
    raw.mkdir(exist_ok=True)
    rnd = random.Random(seed)
    used: set[str] = set()
    res = []
    for k, (sc, need) in enumerate(zip(scenes, durations)):
        item: dict[str, Any] = {"file": None, "source": "none", "credit": None, "page": ""}
        closing = k == len(scenes) - 1 and "تابع" in str(sc.get("say", "")) and subject
        # the closing «follow us» scene shows the video's own subject again, never a stock «subscribe» animation
        queries = [subject] if closing else [q for q in [sc.get("footage", ""), *(sc.get("footage_alt") or []), subject, sc.get("query", "")] if q]
        done = False
        for q in dict.fromkeys(queries):
            if NOT_STOCK.search(q):  # a search for an animation or a graphic finds no real footage
                continue
            pool: list[dict[str, Any]] = []
            for src in SOURCES:
                cands = [c for c in src(q, vertical) if c["url"] not in used]
                print(f"scene {k} '{q}' {src.__name__}: {len(cands)}")
                pool += cands[:10]
                if len(pool) >= 10:
                    break
            # rank by what the pictures show (CLIP), not by the search engine's order; unrelated clips are dropped
            from vision import THRESHOLD, scores
            sc_text = f"{q}"
            got = scores([c.get("thumb", "") for c in pool], sc_text)
            if any(g is not None for g in got):
                ranked = sorted(zip(got, range(len(pool))), key=lambda t: -(t[0] or 0))
                print(f"  vision: {[g for g, _ in ranked[:5]]}")
                pool = [pool[i] for g, i in ranked if g is not None and g >= THRESHOLD]
            for src in (None,):
                for c in pool[:4]:
                    f = raw / f"s{k}_{len(used)}.mp4"
                    try:
                        f.write_bytes(_get(c["url"], timeout=240))
                    except Exception as e:  # noqa: BLE001
                        print(f"  download: {str(e)[:80]}")
                        continue
                    info = probe(f)
                    if min(info["w"], info["h"]) < MIN_SIDE or info["d"] < 3:
                        continue
                    ok, why = clip_ok(f, info["d"])
                    if not ok:
                        print(f"  skipped: {why}")
                        used.add(c["url"])
                        continue
                    used.add(c["url"])
                    start = rnd.uniform(0, max(0.0, info["d"] - need - 0.5)) if info["d"] > need + 1 else 0
                    clip_dur = need
                    name = f"clip{k}.mp4"
                    # a clip shorter than its scene plays again from the start (never a frozen frame)
                    if _cut(f, work / name, start, clip_dur, vertical, loop=info["d"] - start < need):
                        item.update(file=name, source=c["src"], credit=c["credit"], page=c["page"], seconds=round(clip_dur, 2),
                                    original=[int(info["w"]), int(info["h"])], raw=str(f), raw_d=info["d"], raw_start=start)
                        done = True
                        break
                if done:
                    break
            if done:
                break
        print(f"scene {k}: {item['source']} {item.get('original')}")
        res.append(item)
    # a scene with no fitting clip shows another part of a clip already in the video (the closing scene: the opening one),
    # never a still picture in the middle of real footage
    found = [r for r in res if r["file"]]
    for k, item in enumerate(res):
        if item["file"] or not found:
            continue
        closing = k == len(res) - 1
        donors = ([found[0]] if closing else []) + sorted(found, key=lambda r: -float(r.get("raw_d") or 0))
        for d in donors:
            raw_d, need = float(d.get("raw_d") or 0), durations[k]
            other = float(d.get("raw_start") or 0) + float(d.get("seconds") or 0)
            start = other if raw_d - other >= need + 0.3 else 0.0
            name = f"clip{k}.mp4"
            if _cut(Path(d["raw"]), work / name, start, need, vertical, loop=raw_d - start < need):
                item.update(file=name, source=d["source"], credit=d["credit"], page=d["page"], seconds=round(need, 2), original=d.get("original"), reused=True)
                print(f"scene {k}: reuses the clip of an earlier scene")
                break
    for r in res:
        for key in ("raw", "raw_d", "raw_start"):
            r.pop(key, None)
    return res
