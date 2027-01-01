"""«شام AI» general-content engine: one useful, original Arabic Short per run, published at once.

    python3 engine.py produce --state state.json --out out [--category science] [--seed N]
    python3 engine.py publish --state state.json --out out --tag content-YYYYMMDD-HHMM   (needs SITE_BASE + CRON_SECRET)

produce:  topic people search for (YouTube suggestions + Google Trends, a free LLM picks, no repeats, safe subjects only)
          -> grounded script (Wikipedia reference, fully vowelized narration) -> natural voice (edge-tts neural, per scene,
          mastered, Whisper listening check) -> one picture per scene (free sources) -> Remotion «Explainer» 1080x1920
          -> out/video.mp4, out/cover.jpg, out/meta.json
publish:  YouTube first (through the site's /api/cron/promo-publish, the channel's own OAuth), then Telegram with a
          «watch on YouTube» button, then the state: history (no repeated topics) and feed.json, the list every promo
          supervisor takes the new videos from.
Nothing paid is used. The state lives in the `content-state` release (no commits, so no site rebuilds).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import random
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
REMOTION = HERE.parent / "remotion"
REPO = "jonsnow-org/Ttbik"
END_SEC = 3.2  # the follow card at the end (promo/remotion/src/Explainer.tsx)
TELEGRAM_CHANNEL = "https://t.me/ttbik5"
FEED_KEEP = 40

# The general channel's posts are Arabic only, with no English opening line (the owner, 2026-12-25: «Science in 60 seconds» is
# an unneeded word in the post). The route keeps the English-first rule for every other post.



WEAK_FOOTAGE_EXIT = 3  # the quality gate refused this topic: too few scenes found real footage

def load_state(path: Path) -> dict[str, Any]:
    if path.exists():
        try:
            s = json.loads(path.read_text(encoding="utf-8"))
            s.setdefault("history", [])
            s.setdefault("feed", [])
            return s
        except json.JSONDecodeError:
            pass
    return {"history": [], "feed": []}


def save_state(path: Path, state: dict[str, Any]) -> None:
    state["history"] = state["history"][-400:]
    state["feed"] = state["feed"][:FEED_KEEP]
    path.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    # the public feed for promo supervisors (videos newest first, everything they need to repost)
    (path.parent / "feed.json").write_text(json.dumps({"updated": now_iso(), "rule": SUPERVISOR_RULE, "videos": state["feed"]},
                                                      ensure_ascii=False, indent=1), encoding="utf-8")


SUPERVISOR_RULE = ("إلزامي لكل مشرف ترويج: كل فيديو جديد في هذه القائمة يُنشر في كل منصة تروّج فيها (فيسبوك، إنستغرام، تيك توك، X، "
                   "المجموعات والقنوات) خلال 24 ساعة من صدوره، بالملف نفسه (video) ونصه الجاهز (post)، مع رابط يوتيوب (youtube). "
                   "لا تعدّل الفيديو ولا تحذف الشعار.")


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def scene_timing(narr: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    words: list[dict[str, Any]] = []
    for sc in narr["scenes"]:
        words += sc["words"]
    return narr["scenes"], words


def render(work: Path, props: dict[str, Any], out: Path, wide: bool = False) -> None:
    pub = work / "public"
    (work / "props.json").write_text(json.dumps(props, ensure_ascii=False), encoding="utf-8")
    common = ["--props", str(work / "props.json"), "--public-dir", str(pub)]
    raw = work / "raw.mp4"
    comp, cover = ("ExplainerWide", "ExplainerWideCover") if wide else ("Explainer", "ExplainerCover")
    subprocess.run(["npx", "remotion", "render", "src/index.ts", comp, str(raw), *common, "--crf", "16",
                    "--image-format", "jpeg", "--jpeg-quality", "95", "--audio-bitrate", "320k"], cwd=REMOTION, check=True)
    subprocess.run(["npx", "remotion", "still", "src/index.ts", cover, str(out / "cover.jpg"), *common, "--frame", "0",
                    "--jpeg-quality", "92"], cwd=REMOTION, check=True)
    # final encode: as good as fits under the publisher's 48 MB limit (a Short peaks at 5 Mb/s; a long video gets the bitrate that fits)
    secs = float(props["voiceSec"]) + END_SEC
    rate = min(5.0, 44 * 8 / secs - 0.25) if not wide else max(1.0, min(6.0, 44 * 8 / secs - 0.25))   # 48 MB is the publisher's limit
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw), "-c:v", "libx264", "-preset", "slow", "-crf", "19",
                    "-maxrate", f"{rate:.2f}M", "-bufsize", f"{rate * 2:.2f}M", "-pix_fmt", "yuv420p", "-profile:v", "high", "-r", "30",
                    "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-movflags", "+faststart", str(out / "video.mp4")], check=True)


def offer_line(offer: dict[str, str] | None, with_url: bool = True) -> str:
    """One line that brings the viewer to our tool or bot (the owner, 2026-12-25: every video carries a link to our projects)."""
    if not offer:
        return ""
    url = f" {offer['url']}" if with_url else ""
    if offer["kind"] == "bot":
        return f"🤖 جرّب {offer['title']} على تيليجرام مجاناً:{url}".rstrip(":")
    if offer["kind"] == "tool":
        return f"🧰 جرّب أداة «{offer['title']}» مجاناً على موقع شام AI:{url}".rstrip(":")
    return f"🧰 أكثر من 30 أداة مجانية بلا تسجيل على موقع شام AI:{url}".rstrip(":")


def descriptions(script: dict[str, Any], topic: dict[str, Any], credits: list[dict[str, str]], offer: dict[str, str] | None = None,
                 tg_url: bool = True) -> tuple[str, str]:
    tags = " ".join(h if h.startswith("#") else f"#{h}" for h in script.get("hashtags", [])[:3])
    ref = script.get("reference") or {}
    yt = [script["description"].strip(), ""]
    if offer:
        yt += [offer_line(offer), ""]
    if ref.get("url"):
        yt.append(f"📚 المصدر: {ref['title']} (ويكيبيديا) {ref['url']}")
    for c in credits[:4]:
        yt.append(f"🎞️ {c['title']} — {c['author']}، {c['license']} {c['url']}")
    yt += ["", "🔔 اشترك في شام AI ليصلك فيديو مفيد كل يوم.", f"📣 قناة تيليجرام: {TELEGRAM_CHANNEL}", "",
           "ℹ️ التعليق الصوتي مولّد بالذكاء الاصطناعي، والمقاطع حقيقية من مكتبات فيديو حرة، والمعلومات مراجَعة على المصدر المذكور.", "", tags]
    tg = [f"⚡ {script['title'].strip()}", "", script["description"].strip(), ""]
    if offer:
        tg += [offer_line(offer, with_url=tg_url), ""]
    tg += ["🔔 تابع شام AI ليصلك جديد كل يوم", tags]
    return "\n".join(yt).strip(), "\n".join(tg).strip()[:1000]


def produce(args: argparse.Namespace) -> int:
    from images import scene_images
    from script import write_script
    from topics import CATEGORIES, choose_topic
    from voice import best_narration, plain

    state_path, out = Path(args.state).resolve(), Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    work = out / "work"
    shutil.rmtree(work, ignore_errors=True)
    (work / "public").mkdir(parents=True)
    state = load_state(state_path)
    seed = args.seed or random.randint(1, 10**9)

    topic = choose_topic(state["history"], seed=seed, forced_category=args.category or "")
    print(f"topic [{topic['category']}] {topic['topic']}  ({topic['topicModel']})")
    wide = args.format == "long"
    script = write_script(topic, args.format)
    for k in ("title", "thumb", "description"):  # diacritics are for the voice only; titles read better without them
        script[k] = plain(str(script.get(k, ""))).strip()
    print(f"script: {script['title']}  ({script['scriptModel']}, ref: {script['reference'].get('url') or 'none'})")
    from offers import catalog, general, pick
    matched = pick(script, topic, catalog())
    offer = matched or general()
    print(f"offer: {offer['id'] if offer else 'none'} ({'matched' if matched else 'general'})")

    from vowelize import prepare_narration
    tashkeel = prepare_narration(script["scenes"])
    print(f"diacritics: {tashkeel}")
    narr = best_narration(script["scenes"], work / "voice", prefer=args.voice or "")
    shutil.copy(narr["file"], work / "public" / "voice.wav")
    timeline, words = scene_timing(narr)
    voice_sec = narr["seconds"]
    if voice_sec > (90 if not wide else 270):
        raise SystemExit(f"narration too long for a Short: {voice_sec:.1f}s")

    # real video footage for every scene; a photo only fills a scene no footage source can show
    from footage import scene_clips
    durs = [round(t["end"] - t["start"] + (END_SEC if k == len(timeline) - 1 else 0) + 0.5, 2) for k, t in enumerate(timeline)]
    clips = scene_clips(script["scenes"], durs, work / "public", vertical=not wide, seed=seed, subject=str(script.get("subject_footage", "")))
    n_video = sum(1 for c in clips if c["file"] and not c.get("reused"))
    share = float(os.environ.get("CONTENT_MIN_VIDEO_SHARE", "0.75"))  # review runs may lower it to check the layout
    if n_video < max(2, int(len(clips) * share + 0.999)):
        # exit code 3 = refused by the quality gate (not an error): the workflow tries a new topic, and a day where no topic finds enough real footage ends
        # as a skipped day instead of a broken run (content-engine #20, 2026-12-25, was red only because the gate did its job)
        print(f"only {n_video} of {len(clips)} scenes found real footage; not publishing a weak video", file=sys.stderr)
        raise SystemExit(WEAK_FOOTAGE_EXIT)
    missing = [k for k, c in enumerate(clips) if not c["file"]]
    pics: list[dict[str, Any]] = [{"file": None, "source": "", "credit": None, "size": None} for _ in clips]
    if missing:
        got = scene_images([script["scenes"][k] for k in missing], work / "public", seed, script.get("reference"), topic["category"])
        for k, g in zip(missing, got):
            pics[k] = g
    shutil.copy(REMOTION / "public" / "Cairo.ttf", work / "public" / "Cairo.ttf")
    subprocess.run([sys.executable, str(REMOTION / "scripts" / "music.py"), str(work / "public" / "music.mp3"), str(voice_sec + 5)], check=True)

    rnd = random.Random(seed)
    scenes = []
    for k, (sc, t, clip, pic) in enumerate(zip(script["scenes"], timeline, clips, pics)):
        scenes.append({"start": round(t["start"], 3), "end": round(t["end"], 3), "headline": plain(sc["headline"]).strip(),
                       "video": clip["file"], "image": pic["file"], "hue": rnd.randint(0, 359)})
    cat_ar = next(c["ar"] for c in CATEGORIES if c["id"] == topic["category"])
    # the cover: a frame of the first clip (sharp, real), taken a second in
    cover_src = next((c["file"] for c in clips if c["file"]), None)
    if cover_src:
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "1.0", "-i", str(work / "public" / cover_src), "-frames:v", "1", "-q:v", "2",
                        str(work / "public" / "coverframe.jpg")], check=True)
    props = {"title": script["title"].strip(), "thumb": plain(script["thumb"]).strip(), "category": cat_ar, "scenes": scenes, "words": words,
             "voiceSec": round(voice_sec, 3), "brand": "شام AI", "music": True, "coverImage": "coverframe.jpg" if cover_src else None,
             "offer": f"{'🤖' if matched['kind'] == 'bot' else '🧰'} جرّب {matched['title']} مجاناً · الرابط في الوصف" if matched else ""}
    pics = [{"source": c["source"] if c["file"] else (p["source"] or "motion"), "credit": c["credit"] or p.get("credit"),
             "size": c.get("original") or p.get("size")} for c, p in zip(clips, pics)]
    render(work, props, out, wide)

    credits = [p["credit"] for p in pics if p.get("credit")]
    yt_desc, tg_caption = descriptions(script, topic, credits, offer)
    _yt2, tg_caption_button = descriptions(script, topic, credits, offer, tg_url=False)  # the link rides a button where the site can
    meta = {
        "created": now_iso(), "topic": topic, "title": script["title"].strip(), "thumb": script["thumb"].strip(),
        "ytTitle": script["title"].strip()[:90], "ytDescription": yt_desc, "telegram": tg_caption, "telegramButtoned": tg_caption_button,
        "offer": offer, "offerMatched": bool(matched),
        "tags": [str(t)[:40] for t in script.get("tags", [])][:12], "ytCategory": topic["ytCategory"],
        "reference": script.get("reference"), "voice": narr["voice"], "listen": narr["listen"], "seconds": round(voice_sec + 3.2, 1), "format": args.format,
        "images": [p["source"] for p in pics], "imageSizes": [p["size"] for p in pics], "diacritics": tashkeel, "models": {"topic": topic["topicModel"], "script": script["scriptModel"], "review": script.get("reviewModel", "")},
        "scenes": [{k: s.get(k, "") for k in ("say", "caption", "headline", "visual")} for s in script["scenes"]],
    }
    (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    size = (out / "video.mp4").stat().st_size / 1e6
    print(f"done: {meta['seconds']}s, {size:.1f} MB, voice {narr['voice']} heard {narr['listen']:.0%}, images {meta['images']}")
    return 0


def _call(params: dict[str, str]) -> dict[str, Any]:
    base, secret = os.environ["SITE_BASE"].rstrip("/"), os.environ["CRON_SECRET"]
    url = f"{base}/api/cron/promo-publish?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {secret}", "User-Agent": "sham-ai-content-engine"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:  # type: ignore[attr-defined]
        try:
            return {"ok": False, "reason": f"http-{e.code}", **json.loads(e.read().decode("utf-8"))}
        except Exception:  # noqa: BLE001
            return {"ok": False, "reason": f"http-{e.code}"}
    except Exception as e:  # noqa: BLE001 - an unknown result is never retried (it may already be posted)
        return {"ok": False, "reason": f"unknown: {str(e)[:80]}"}


def publish(args: argparse.Namespace) -> int:
    import urllib.error  # noqa: F401
    out, tag = Path(args.out), args.tag
    meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
    state_path = Path(args.state)
    state = load_state(state_path)
    asset, cover = f"{tag}.mp4", f"{tag}.jpg"

    caps = _call({"to": "caps"}).get("caps") or []
    yt: dict[str, Any] = {"ok": False, "reason": "skipped"}
    params = {"tag": tag, "asset": asset, "to": "youtube", "title": meta["ytTitle"], "lang": "ar", "caption": meta["telegram"],
              "description": meta["ytDescription"]}
    if meta.get("format") == "long":
        params["shorts"] = "0"
    if "content-tags" in caps:
        params.update({"tags": ",".join(meta["tags"]), "category": str(meta["ytCategory"]), "synthetic": "1"})
    offer = meta.get("offer") or None
    if offer:
        params["link"] = offer["url"]  # in the description already; the site also pins it as the first comment
    yt = _call(params)
    print("youtube:", json.dumps({k: yt.get(k) for k in ("ok", "id", "reason")}, ensure_ascii=False))
    long = meta.get("format") == "long"
    yt_url = (f"https://youtu.be/{yt['id']}" if long else f"https://youtube.com/shorts/{yt['id']}") if yt.get("ok") and yt.get("id") else ""

    tg_params = {"tag": tag, "asset": asset, "cover": cover, "to": "general", "caption": meta["telegram"]}
    if long and "wide" in caps:
        tg_params["wide"] = "1"
    if yt_url and "button" in caps:
        tg_params.update({"link": yt_url, "button": "▶️ شاهده واشترك على يوتيوب"})
        if offer and "link2" in caps and meta.get("telegramButtoned"):
            label = ("🤖 افتح " if offer["kind"] == "bot" else "🧰 جرّب ") + offer["title"]
            tg_params.update({"caption": meta["telegramButtoned"], "link2": offer["url"], "button2": label[:40]})
    tg = _call(tg_params)
    print("telegram:", json.dumps({k: tg.get(k) for k in ("ok", "button", "cover", "reason")}, ensure_ascii=False))

    dl = f"https://github.com/{REPO}/releases/download/{tag}"
    entry = {"tag": tag, "date": meta["created"], "title": meta["title"], "category": meta["topic"]["categoryAr"],
             "youtube": yt_url, "video": f"{dl}/{asset}", "cover": f"{dl}/{cover}",
             "post": meta["telegram"] + (f"\n\n▶️ {yt_url}" if yt_url else ""), "seconds": meta["seconds"],
             "offer": (offer or {}).get("url", "")}
    state["history"].append({"topic": meta["topic"]["topic"], "category": meta["topic"]["category"], "title": meta["title"],
                             "date": meta["created"], "tag": tag, "youtube": yt.get("id", ""), "telegram": bool(tg.get("ok"))})
    if yt.get("ok") or tg.get("ok"):
        state["feed"].insert(0, entry)
    save_state(state_path, state)
    return 0 if (yt.get("ok") or tg.get("ok")) else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["produce", "publish"])
    ap.add_argument("--state", default="state.json")
    ap.add_argument("--out", default="out")
    ap.add_argument("--category", default="")
    ap.add_argument("--voice", default="")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--format", choices=["short", "long"], default="short")
    ap.add_argument("--tag", default="")
    a = ap.parse_args()
    return produce(a) if a.cmd == "produce" else publish(a)


if __name__ == "__main__":
    sys.exit(main())
