"""Voice lab (temporary): the same Arabic text through every free voice option, scored by Whisper large-v3 (Groq).
Also probes free real-footage sources (NASA Images, Wikimedia Commons video). Outputs go to lab/out for review."""
import asyncio
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import edge_tts  # noqa: E402
from voice import _groq_transcribe, plain  # noqa: E402

OUT = Path(__file__).resolve().parent / "out"
OUT.mkdir(exist_ok=True)
PLAIN = ("هل تعلم أن ضوء الشمس يحتاج إلى ثماني دقائق تقريبا ليصل إلى الأرض؟ "
         "تقطع أشعة الشمس مسافة مئة وخمسين مليون كيلومتر في الفضاء، "
         "وعندما تصل إلى الغلاف الجوي تتبعثر الألوان الزرقاء أكثر من غيرها، ولهذا نرى السماء زرقاء في النهار. "
         "تابع شام إيه آي ليصلك جديد كل يوم.")
VOWEL = ("هَلْ تَعْلَمُ أَنَّ ضَوْءَ الشَّمْسِ يَحْتَاجُ إِلَى ثَمَانِي دَقَائِقَ تَقْرِيبًا لِيَصِلَ إِلَى الأَرْضِ؟ "
         "تَقْطَعُ أَشِعَّةُ الشَّمْسِ مَسَافَةَ مِئَةٍ وَخَمْسِينَ مِلْيُونَ كِيلُومِتْرٍ فِي الفَضَاءِ، "
         "وَعِنْدَمَا تَصِلُ إِلَى الغِلَافِ الجَوِّيِّ تَتَبَعْثَرُ الأَلْوَانُ الزَّرْقَاءُ أَكْثَرَ مِنْ غَيْرِهَا، وَلِهَذَا نَرَى السَّمَاءَ زَرْقَاءَ فِي النَّهَارِ. "
         "تَابِعْ شَامْ إِيهْ آيْ لِيَصِلَكَ جَدِيدٌ كُلَّ يَوْمٍ.")


def norm(x):
    x = plain(x)
    x = re.sub(r"[إأآا]", "ا", x).replace("ة", "ه").replace("ى", "ي")
    return re.sub(r"[^\u0621-\u064A ]", " ", x).split()


def wer(ref, hyp):
    r, h = norm(ref), norm(hyp)
    d = [[0] * (len(h) + 1) for _ in range(len(r) + 1)]
    for i in range(len(r) + 1):
        d[i][0] = i
    for j in range(len(h) + 1):
        d[0][j] = j
    for i in range(1, len(r) + 1):
        for j in range(1, len(h) + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (r[i - 1] != h[j - 1]))
    return d[-1][-1] / max(1, len(r))


async def edge(text, voice, path, rate="+0%"):
    c = edge_tts.Communicate(text, voice, rate=rate)
    await c.save(str(path))


def groq_tts(text, voice, path):
    key = os.environ["GROQ_API_KEY"]
    body = json.dumps({"model": "canopylabs/orpheus-arabic-saudi", "voice": voice, "input": text, "response_format": "wav"}).encode()
    req = urllib.request.Request("https://api.groq.com/openai/v1/audio/speech", data=body, method="POST",
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": "sham-ai-lab"})
    with urllib.request.urlopen(req, timeout=120) as r:
        path.write_bytes(r.read())


results = []
cases = []
for v in ["ar-SA-HamedNeural", "ar-SA-ZariyahNeural", "ar-EG-ShakirNeural", "ar-EG-SalmaNeural", "ar-AE-HamdanNeural", "ar-SY-LaithNeural",
          "ar-JO-TaimNeural", "ar-QA-MoazNeural"]:
    cases += [(f"edge_{v}_plain", lambda p, v=v: asyncio.run(edge(PLAIN, v, p))), (f"edge_{v}_vowel", lambda p, v=v: asyncio.run(edge(VOWEL, v, p)))]
for gv in ["fahad", "sultan", "noura", "lulwa", "abdullah", "aisha"]:
    cases.append((f"groq_orpheus_{gv}", lambda p, gv=gv: groq_tts(PLAIN, gv, p)))

for name, fn in cases:
    p = OUT / f"{name}.mp3" if name.startswith("edge") else OUT / f"{name}.wav"
    try:
        fn(p)
        heard = _groq_transcribe(str(p)) or ""
        dur = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)]).decode())
        results.append({"case": name, "wer": round(wer(PLAIN, heard), 3), "seconds": round(dur, 1), "heard": heard})
    except Exception as e:  # noqa: BLE001
        msg = str(e)
        if hasattr(e, "read"):
            try:
                msg += " " + e.read().decode()[:200]
            except Exception:  # noqa: BLE001
                pass
        results.append({"case": name, "error": msg[:300]})
    print(json.dumps(results[-1], ensure_ascii=False), flush=True)

(OUT / "voices.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")

# real-footage probes (keyless sources)
def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "ShamAI-content/1.0"}), timeout=30) as r:
        return json.loads(r.read().decode())

probe = {}
for q in ["sunset sky", "ocean waves", "volcano", "honey bees", "rain forest", "city traffic night"]:
    try:
        n = get("https://images-api.nasa.gov/search?" + urllib.parse.urlencode({"q": q, "media_type": "video"}))
        nasa = n["collection"]["metadata"]["total_hits"]
    except Exception as e:  # noqa: BLE001
        nasa = str(e)[:80]
    try:
        c = get("https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode({"action": "query", "format": "json", "list": "search", "srnamespace": 6, "srlimit": 20, "srsearch": f"filetype:video {q}"}))
        com = c["query"]["searchinfo"]["totalhits"]
    except Exception as e:  # noqa: BLE001
        com = str(e)[:80]
    probe[q] = {"nasa_videos": nasa, "commons_videos": com}
    print(q, probe[q], flush=True)
for url in ["https://api.pexels.com/videos/search?query=ocean", "https://pixabay.com/api/videos/?q=ocean", "https://archive.org/advancedsearch.php?q=ocean+AND+mediatype%3Amovies+AND+licenseurl%3A*creativecommons*&fl%5B%5D=identifier&rows=5&output=json"]:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "ShamAI-content/1.0"}), timeout=20) as r:
            print("probe", url[:40], r.status, r.read()[:150], flush=True)
    except Exception as e:  # noqa: BLE001
        print("probe", url[:40], str(e)[:120], flush=True)
(OUT / "footage.json").write_text(json.dumps(probe, ensure_ascii=False, indent=1))
