"""
Live facts: a question whose answer changes by the day (a price, an exchange rate, news, weather, a match result, the latest release) is answered from a REAL search, never
from the body's training memory.

Live 2026-12-17 (owner, SHAM AI bot): «كيف حالك لماذا لم تبحث عن سعر الذهب اليوم» -> agent_step got web_search in its tool list and the clock line, yet the Qwen3 4B body wrote text
with no call: «لا توجد معلومات عن سعر الذهب في 2026 لأن هذا التاريخ مستقبلي» (bot), «لا أستطيع التحقق من سعر الذهب في الوقت الحالي» (mission probe 49907110957, 40 s, no tool).
A 4B body's memory ends before its clock: it cannot be trusted to choose the search for these. So the model's own server decides it here:

  live_question(text)            -> True when the turn asks for a fact that changes (topic cue required; a bare «اليوم / الآن» is NOT enough: «كيف حالك اليوم» stays a chat).
  search_query(text)             -> the part of the turn worth searching («كيف حالك لماذا لم تبحث عن سعر الذهب اليوم» -> «سعر الذهب اليوم»).
  agent_turn(prompt)             -> (last user text, whether a search / page result already answers it) from the app's agent prompt («المستخدم: …», «نتيجة الأداة web_search: …»).
  claims_future(text)            -> the body said today's date (or 2026) is «in the future» / beyond its knowledge.
  live_context(text, search)     -> the search results block appended to the user's turn on the direct chat path (generate_chat / stream).

Offline self-test: python sham_live_facts.py
"""
from __future__ import annotations

import datetime
import os
import re

# what changes by the day. Arabic forms with and without hamza/ta marbuta; English words bounded.
_TOPIC = re.compile(
    r"سعر|أسعار|اسعار|الأسعار|الاسعار|بكم\s+(?:الذهب|الدولار|اليورو|الليرة|البيتكوين|غرام|اونص|أونص)|كم\s+(?:سعر|يساوي\s+(?:الدولار|اليورو|الذهب|البيتكوين))|"
    r"صرف|الذهب\s+(?:اليوم|الآن|الان)|عيار\s*(?:18|21|24)|أونصة|اونصة|بيتكوين|البيتكوين|إيثريوم|العملات\s+الرقمية|البورصة|بورصة|الأسهم|الاسهم|مؤشر\s+(?:ناسداك|داو|إس)|"
    r"أخبار|اخبار|آخر\s+(?:خبر|الأخبار|الاخبار|المستجدات|التطورات|إصدار|اصدار|نسخة|تحديث)|اخر\s+(?:خبر|الاخبار|المستجدات|اصدار|نسخة|تحديث)|أحدث\s+(?:إصدار|اصدار|نسخة|خبر|الأخبار)|"
    r"(?:الطقس|طقس)\s+(?:في|ب|اليوم|غدا|غدًا|الآن|الان|هذا|هذه|بكرة|[^\s؟?،,]+\s+(?:اليوم|غدا|غدًا|الآن|الان|بكرة))|(?:حالة|أحوال|توقعات)\s+(?:الطقس|الجو)|درجة\s+الحرارة\s+(?:في|اليوم|الآن|الان|غدا)|درجات\s+الحرارة\s+(?:في|اليوم|غدا)|"
    r"مباراة|المباراة|نتيجة\s+(?:مباراة|المباراة|الديربي)|ترتيب\s+(?:الدوري|الفرق)|"
    r"\b(?:price|prices|exchange\s+rate|stock|stocks|market\s+cap|bitcoin|btc|gold|news|headlines|weather|forecast|temperature|score|scores|latest\s+(?:version|release|news)|"
    r"right\s+now|today'?s)\b",
    re.I,
)
# a request to WRITE or RUN something about a price («اكتب كود يجلب سعر البيتكوين») is work for the tools the body picks, not a search
_WORK = re.compile(
    r"\x60\x60\x60|كود|برمج|برنامج|سكربت|سكريبت|دالة|ملف|مستودع|الطرفية|حاسوب|\b(?:code|script|function|program|python|javascript|typescript|api|repo|repository|file|terminal|"
    r"computer|implement|write\s+a)\b",
    re.I,
)
# a question ABOUT a concept («ما الفرق بين الطقس والمناخ», «ما هو سعر الصرف») is knowledge, not today's figure — unless it also says now / today / latest
# (live 2026-12-17: «ما الفرق بين الطقس والمناخ؟» was searched and answered with «بتاريخ اليوم …» and a 2015 source)
_CONCEPT = re.compile(r"الفرق\s+بين|ما\s+(?:هو|هي|معنى|مفهوم|تعريف)|عرّ?ف|تعريف|اشرح|فسّ?ر|كيف\s+(?:يتكون|تتكون|يحدد|يتحدد|يعمل|تعمل)|لماذا\s+(?:يرتفع|ينخفض|ترتفع|تنخفض)|"
                      r"\b(?:difference\s+between|what\s+is\s+(?:a|an|the)\s+\w+\s*\??$|define|explain)\b", re.I)
_NOW = re.compile(r"اليوم|الآن|الان|حاليا|حاليًا|حالياً|هذا\s+الأسبوع|هذه\s+اللحظة|آخر|اخر|أحدث|today|now|current|latest|this\s+week", re.I)
_SEARCH_ASK = re.compile(r"(?:ابحث|إبحث|تبحث|يبحث|نبحث|بحثت|تبحثي|search|look\s+up|find)\s+(?:لي\s+|لنا\s+)?(?:في\s+(?:الويب|الإنترنت|الانترنت|النت|جوجل|غوغل)\s+)?(?:عن\s+|for\s+|up\s+)?(.+)", re.I | re.S)
_GREETING = re.compile(r"^(?:\s*(?:مرحب[اًا]?|أهلا|اهلا|أهلاً|اهلاً|هلا|السلام\s+عليكم|سلام|صباح\s+الخير|مساء\s+الخير|كيف\s+حالك|كيفك|شلونك|hi|hello|hey|how\s+are\s+you)[\s،,!.؟?]*)+", re.I)
_FUTURE = re.compile(r"مستقبل|المستقبل|لم\s+(?:يأت|يأتِ|يحن)|بعد\s+تاريخ\s+(?:معرفتي|تدريبي)|حدود\s+معرفتي|تاريخ\s+قطع|in\s+the\s+future|future\s+date|knowledge\s+cutoff|"
                     r"لا\s+(?:أستطيع|يمكنني)\s+(?:التحقق|الوصول|معرفة)\s+(?:من\s+)?(?:سعر|الأسعار|الأخبار)", re.I)
_RESULT_NAMES = ("web_search", "fetch_page", "deep_research", "read_page", "browser")


# an explicit «ابحث في الإنترنت عن …» or a question about the latest release of something is a search even when it names a language or a tool («آخر إصدار من Python»):
# live 2026-12-17 (matrix W1): «Python» counted as coding work, the body re-read the whole tool block (174 s) and the run failed with no answer. Writing / running code stays work.
_CODE_ACT = re.compile(r"اكتب|برمج|نفّ?ذ|شغّ?ل|ثبّ?ت|أصلح|اصلح|صحّ?ح|عدّ?ل|\b(?:write|implement|run|install|fix|debug|refactor)\b", re.I)
_RELEASE = re.compile(r"(?:آخر|اخر|أحدث|احدث)\s+(?:إصدار|اصدار|نسخة|تحديث)|(?:الإصدار|الاصدار|النسخة)\s+(?:الأحدث|الاحدث|الأخير|الاخير|الحالي)|\blatest\s+(?:[\w.+-]+\s+){0,2}(?:version|release)\b", re.I)


def live_question(text: str) -> bool:
    t = (text or "").strip()
    if not t or os.environ.get("SHAM_LIVE_FACTS", "1").strip() == "0":
        return False
    if _CONCEPT.search(t) and not _NOW.search(t):
        return False
    if (_SEARCH_ASK.match(_GREETING.sub("", t).strip()) or _RELEASE.search(t)) and not _CODE_ACT.search(t):
        return True
    return bool(_TOPIC.search(t)) and not _WORK.search(t)


def search_query(text: str) -> str:
    t = re.sub(r"\s+", " ", (text or "").strip())
    m = _SEARCH_ASK.search(t)
    if m and len(m.group(1).strip()) >= 3:
        t = m.group(1)
    t = _GREETING.sub("", t)
    t = re.sub(r"^(?:لماذا|ليش|ليه|why)\s+(?:لم|لا|ما|didn'?t|don'?t)\s+\S+\s+(?:عن\s+)?", "", t, flags=re.I)
    t = re.sub(r"^(?:من\s+فضلك|لو\s+سمحت|please)\s+", "", t, flags=re.I)
    t = t.strip(" \t\n؟?!.،,«»\"'")
    return t[:200] or (text or "").strip()[:200]


_CLOCK_LINE = re.compile(r"\n?\[الوقت الحقيقي الآن:[^\]]*\]?")


def agent_turn(prompt: str) -> tuple[str, bool]:
    """The last «المستخدم: …» turn of the app's agent prompt and whether a search / page result came AFTER it (then the body answers from it, no second search)."""
    p = prompt or ""
    i = -1
    for m in reversed(list(re.finditer(r"(?:^|\n)المستخدم: ", p))):     # the engine's own notes («المستخدم: [تصحيح من المحرك] …») are not the user's turn
        s0 = m.start() + (1 if p[m.start()] == "\n" else 0)
        if not p.startswith("المستخدم: [", s0):
            i = s0
            break
    if i < 0:
        return "", False
    rest = p[i + len("المستخدم: "):]
    cut = len(rest)
    for mark in ("\nشام:", "\nشام برو:", "\nنتيجة الأداة", "\n[تصحيح من المحرك]"):
        j = rest.find(mark)
        if j >= 0:
            cut = min(cut, j)
    # the engine rides the real clock next to the newest turn; it is not part of the question (live 2026-12-28: it went into the search query and nothing relevant came back)
    user, after = _CLOCK_LINE.sub("", rest[:cut]).strip(), rest[cut:]
    answered = any(f"نتيجة الأداة {n}" in after or f'"name": "{n}"' in after for n in _RESULT_NAMES)
    return user, answered


def claims_future(text: str) -> bool:
    return bool(_FUTURE.search(text or ""))


def today_line(now: datetime.datetime | None = None) -> str:
    tz_name = os.environ.get("SHAM_CLOCK_TZ", "Europe/Istanbul")
    try:
        from zoneinfo import ZoneInfo
        now = now or datetime.datetime.now(ZoneInfo(tz_name))
    except Exception:  # noqa: BLE001
        now = now or datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=3)))
    return f"{now:%Y-%m-%d}"


def web_results(query: str, max_results: int = 5, max_chars: int = 1800) -> str:
    """Real snippets with their source: DuckDuckGo (ddgs, short timeout), then Bing's page (web_access.bing_search). Empty when both fail."""
    hits: list = []
    try:
        from ddgs import DDGS
        with DDGS(timeout=8) as d:
            hits = list(d.text(query, max_results=max_results))
    except Exception as exc:  # noqa: BLE001
        print(f"live search (ddgs) failed: {type(exc).__name__}: {str(exc)[:120]}", flush=True)
    if not any((h.get("body") or "").strip() for h in hits):
        try:
            from web_access import bing_search
            hits = bing_search(query, max_results, timeout=8.0)
        except Exception as exc:  # noqa: BLE001
            print(f"live search (bing) failed: {type(exc).__name__}: {str(exc)[:120]}", flush=True)
            hits = []
    lines = []
    for h in hits:
        body = re.sub(r"\s+", " ", str(h.get("body") or h.get("snippet") or "")).strip()
        if not body:
            continue
        src = str(h.get("href") or h.get("url") or h.get("link") or "").strip()
        title = re.sub(r"\s+", " ", str(h.get("title") or "")).strip()
        lines.append(f"- {title[:120]}: {body[:400]}" + (f" ({src[:160]})" if src.startswith("http") else ""))
    return "\n".join(lines)[:max_chars]


# free, keyless live quotes (measured from the box 2026-12-17: each answers in under a second). A search snippet rarely carries the number itself («تابع سعر الذهب لحظة بلحظة»),
# so a price question gets the figure from these first and the search results beside it.
_GOLD = re.compile(r"ذهب|الذهب|عيار|أونصة|اونصة|\bgold\b|\bxau\b", re.I)
_SILVER = re.compile(r"فضة|الفضة|\bsilver\b|\bxag\b", re.I)
_CRYPTO = {"BTC": re.compile(r"بيتكوين|بتكوين|\bbitcoin\b|\bbtc\b", re.I), "ETH": re.compile(r"إيثريوم|ايثريوم|إيثيريوم|\bethereum\b|\beth\b", re.I)}
_FIAT = (("TRY", r"التركي|تركيا|\btry\b|lira"), ("SYP", r"السوري|سوريا|سورية|\bsyp\b"), ("EGP", r"المصري|مصر|\begp\b"), ("SAR", r"السعودي|السعودية|\bsar\b|riyal"),
         ("AED", r"الإمارات|الاماراتي|الإماراتي|الامارات|\baed\b|dirham"), ("JOD", r"الأردني|الاردني|الأردن|الاردن|\bjod\b"), ("IQD", r"العراقي|العراق|\biqd\b"),
         ("KWD", r"الكويتي|الكويت|\bkwd\b"), ("QAR", r"القطري|قطر|\bqar\b"), ("LBP", r"اللبناني|لبنان|\blbp\b"), ("MAD", r"المغربي|المغرب|\bmad\b"),
         ("EUR", r"يورو|اليورو|\beur\b|\beuro\b"), ("GBP", r"الإسترليني|الاسترليني|\bgbp\b|pound"), ("USD", r"دولار|الدولار|\busd\b|dollar"))
_OZ_G = 31.1034768


def _get_json(url: str, timeout: float = 8.0):
    import json
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "ShamPro/1.0", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def local_time(stamp: str) -> str:
    """A source's UTC stamp («2026-12-16T21:21:36Z», «Thu, 17 Dec 2026 00:02:31 +0000») in the clock's zone, «2026-12-17 00:21». Live 2026-12-17: the body read the UTC
    date (a day behind Istanbul after 21:00) beside «today» and wrote four different years. One date, in the user's zone, removes the conflict. '' when unreadable."""
    s = (stamp or "").strip()
    if not s:
        return ""
    dt = None
    try:
        dt = datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        try:
            from email.utils import parsedate_to_datetime
            dt = parsedate_to_datetime(s)
        except Exception:  # noqa: BLE001
            return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    try:
        from zoneinfo import ZoneInfo
        dt = dt.astimezone(ZoneInfo(os.environ.get("SHAM_CLOCK_TZ", "Europe/Istanbul")))
    except Exception:  # noqa: BLE001
        dt = dt.astimezone(datetime.timezone(datetime.timedelta(hours=3)))
    return f"{dt:%Y-%m-%d %H:%M}"


def wrong_years(answer: str, found: str = "") -> bool:
    """The answer names a year that is neither this year nor one the live results name (live 2026-12-17: «2016… 2006… 2036… 2025» around a correct figure)."""
    this = today_line()[:4]
    allowed = {this} | set(re.findall(r"\b(?:19|20)\d\d\b", found or ""))
    return any(y not in allowed for y in re.findall(r"\b(?:19|20)\d\d\b", answer or ""))


def plain_answer(found: str, query: str) -> str:
    """The figures themselves when the body's own wording cannot be trusted: today's date, the live lines, their sources."""
    lines = [l.strip() for l in (found or "").splitlines() if l.strip() and not l.strip().endswith(":")]
    figures = [l for l in lines if re.search(r"\d", l)]
    quotes = [l for l in figures if not l.startswith("-")]          # the live quotes come first and carry their source and local time
    # with live quotes present the search snippets are left out: they carry other units and stale figures (live 2026-12-17: «54°» from an AccuWeather snippet)
    figures = quotes + [l for l in figures if l.startswith("-")][: (0 if quotes else 3)]
    return f"بتاريخ اليوم {today_line()}، ما وجدته الآن عن «{query}»:\n" + "\n".join(("• " + l.lstrip("-• ")) for l in figures)


def _fmt(x: float) -> str:
    return f"{x:,.2f}" if x >= 1 else f"{x:,.6f}"


# Weather (live 2026-12-17 mission 49934830779: «طقس دمشق اليوم» -> «54° في دمشق، حسب AccuWeather», a Fahrenheit figure with no unit, from a search snippet): a named place gets
# its own reading from Open-Meteo (free, no key), in °C, with the place's country so a same-named town is visible. The search results stay as the second source.
_PLACE = re.compile(r"(?:طقس|الطقس|الجو|جو|درجة\s+الحرارة|درجات\s+الحرارة|حالة\s+الطقس|أحوال\s+الطقس|توقعات\s+الطقس)\s+(?:اليوم\s+|غدا\s+|غداً\s+|الآن\s+)?(?:في\s+|ب)?"
                    r"(?P<place>[^\s،,؟?.!]+(?:\s+(?!اليوم|غدا|غداً|الآن|هذا|هذه|حاليا|حالياً|بكرة)[^\s،,؟?.!]+)?)", re.I)
_PLACE_EN = re.compile(r"\b(?:weather|temperature|forecast)\s+(?:today\s+|now\s+|tomorrow\s+)?(?:in|for|at)\s+(?P<place>[A-Za-z][A-Za-z .'-]{1,40}?)(?=\s+(?:today|now|tomorrow)\b|[?.!,]|$)", re.I)
_NOT_PLACE = {"اليوم", "غدا", "غداً", "الآن", "حاليا", "حالياً", "هذا", "هذه", "عندي", "عندنا", "هنا", "بكرة", "والمناخ"}
_WMO = {0: "صحو", 1: "صحو غالبًا", 2: "غائم جزئيًا", 3: "غائم", 45: "ضباب", 48: "ضباب", 51: "رذاذ خفيف", 53: "رذاذ", 55: "رذاذ كثيف", 61: "مطر خفيف", 63: "مطر",
        65: "مطر غزير", 71: "ثلج خفيف", 73: "ثلج", 75: "ثلج كثيف", 80: "زخات مطر", 81: "زخات مطر", 82: "زخات غزيرة", 95: "عاصفة رعدية", 96: "عاصفة رعدية مع برد", 99: "عاصفة رعدية مع برد"}


def weather_place(text: str) -> str:
    t = (text or "").strip()
    m = _PLACE.search(t) or _PLACE_EN.search(t)
    if not m:
        return ""
    place = m.group("place").strip()
    words = [w for w in place.split() if w not in _NOT_PLACE]
    return " ".join(words)[:60]


def place_spellings(place: str) -> list:
    """The spellings a place name is looked up under, as written first: hamza forms swapped both ways, then the article «ال» dropped."""
    out = [place]
    plain = re.sub("[\u0625\u0623\u0622]", "\u0627", place)
    out.append(plain)
    if plain.startswith("\u0627"):
        out.append("\u0623" + plain[1:])
        out.append("\u0625" + plain[1:])
    if plain.startswith("\u0627\u0644") and len(plain) > 4:
        out.append(plain[2:])
    seen, uniq = set(), []
    for n in out:
        if n and n not in seen:
            seen.add(n)
            uniq.append(n)
    return uniq[:5]


def weather_quote(text: str, get=None) -> str:
    """Open-Meteo reading for the place a weather question names ('' when it names none or the service fails)."""
    get = get or _get_json
    place = weather_place(text)
    if not place:
        return ""
    try:
        from urllib.parse import quote
        lang = "ar" if re.search(r"[\u0600-\u06FF]", place) else "en"
        g = None
        # Open-Meteo's geocoder knows «اسطنبول» but not «إسطنبول», «أنقرة» but not «انقرة» (live 2026-12-17: Istanbul's weather fell back to a 95 s web search):
        # the place is tried as written, then with its hamza spelling changed, then without «ال».
        for name in place_spellings(place):
            g = (get(f"https://geocoding-api.open-meteo.com/v1/search?name={quote(name)}&count=1&language={lang}").get("results") or [None])[0]
            if g:
                break
        if not g:
            return ""
        d = get(f"https://api.open-meteo.com/v1/forecast?latitude={g['latitude']}&longitude={g['longitude']}&current=temperature_2m,relative_humidity_2m,wind_speed_10m,weather_code"
                "&daily=temperature_2m_max,temperature_2m_min,weather_code,precipitation_probability_max&timezone=auto&forecast_days=2")
        where = "، ".join(x for x in (g.get("name"), g.get("country")) if x)
        tomorrow = bool(re.search(r"غدا|غداً|بكرة|tomorrow", text or "", re.I))
        dl = d.get("daily") or {}
        k = 1 if tomorrow else 0
        day = f"{dl['time'][k]}: العظمى {round(dl['temperature_2m_max'][k])}°م، الصغرى {round(dl['temperature_2m_min'][k])}°م، {_WMO.get(int(dl['weather_code'][k]), 'متغير')}"
        if (dl.get("precipitation_probability_max") or [None, None])[k] is not None:
            day += f"، احتمال الهطول {dl['precipitation_probability_max'][k]}%"
        if tomorrow:
            return f"طقس {where} غدًا (Open-Meteo) — {day}"
        c = d.get("current") or {}
        now = f"الآن ({str(c.get('time', '')).replace('T', ' ')} بتوقيت المكان): {round(c['temperature_2m'])}°م، {_WMO.get(int(c.get('weather_code', -1)), 'متغير')}، الرطوبة {c.get('relative_humidity_2m')}%، الرياح {round(c.get('wind_speed_10m', 0))} كم/س"
        return f"طقس {where} (Open-Meteo) — {now}؛ اليوم {day}"
    except Exception as exc:  # noqa: BLE001
        print(f"live quotes (weather) failed: {type(exc).__name__}: {str(exc)[:100]}", flush=True)
        return ""


def live_quotes(text: str, get=_get_json) -> str:
    """Live figures the question names (gold / silver per ounce and per gram by karat, exchange rates, Bitcoin / Ether), each with its source and time; '' when none applies."""
    t = text or ""
    out: list[str] = []
    fiat = [code for code, pat in _FIAT if re.search(pat, t, re.I)]
    rates: dict = {}
    if fiat and fiat != ["USD"] or (fiat and (_GOLD.search(t) or _SILVER.search(t))):
        try:
            d = get("https://open.er-api.com/v6/latest/USD")
            rates = d.get("rates") or {}
            when = local_time(str(d.get("time_last_update_utc") or ""))
            pairs = [c for c in fiat if c != "USD" and c in rates]
            if pairs and not (_GOLD.search(t) or _SILVER.search(t)):
                out.append("أسعار الصرف (ExchangeRate-API, open.er-api.com، آخر تحديث " + when + " بتوقيت " + os.environ.get("SHAM_CLOCK_TZ", "Europe/Istanbul") + "): " + "، ".join(f"1 USD = {_fmt(float(rates[c]))} {c}" for c in pairs))
        except Exception as exc:  # noqa: BLE001
            print(f"live quotes (rates) failed: {type(exc).__name__}: {str(exc)[:100]}", flush=True)
    for sym, name, pat in (("XAU", "الذهب", _GOLD), ("XAG", "الفضة", _SILVER)):
        if not pat.search(t):
            continue
        try:
            d = get(f"https://api.gold-api.com/price/{sym}")
            oz = float(d["price"])
            g24 = oz / _OZ_G
            line = f"سعر {name} الفوري ({sym}/USD، gold-api.com، {local_time(str(d.get('updatedAt') or ''))}): الأونصة {_fmt(oz)} دولار، الغرام عيار 24 {_fmt(g24)} دولار"
            if sym == "XAU":
                line += f"، عيار 21 {_fmt(g24 * 0.875)} دولار، عيار 18 {_fmt(g24 * 0.75)} دولار"
            for c in [c for c in fiat if c != "USD" and c in rates][:3]:
                r = float(rates[c])
                line += f"؛ بـ{c}: الأونصة {_fmt(oz * r)}، غرام عيار 24 {_fmt(g24 * r)}" + (f"، عيار 21 {_fmt(g24 * 0.875 * r)}" if sym == "XAU" else "") + f" (سعر الصرف الرسمي 1 USD = {_fmt(r)} {c})"
            out.append(line)
        except Exception as exc:  # noqa: BLE001
            print(f"live quotes ({sym}) failed: {type(exc).__name__}: {str(exc)[:100]}", flush=True)
    for sym, pat in _CRYPTO.items():
        if not pat.search(t):
            continue
        try:
            d = get(f"https://api.coinbase.com/v2/prices/{sym}-USD/spot")
            out.append(f"سعر {sym} الفوري (Coinbase): {_fmt(float(d['data']['amount']))} دولار")
        except Exception as exc:  # noqa: BLE001
            print(f"live quotes ({sym}) failed: {type(exc).__name__}: {str(exc)[:100]}", flush=True)
    wq = weather_quote(t, get)
    if wq:
        out.append(wq)
    return "\n".join(out)


def live_block(text: str, search=web_results, get=_get_json) -> str:
    """Everything live the server found for this turn: the figures (live_quotes) first, then the web results. '' when nothing was found."""
    q = search_query(text)
    parts = []
    try:
        quotes = live_quotes(text, get=get)
    except Exception as exc:  # noqa: BLE001
        print(f"live quotes failed: {type(exc).__name__}: {str(exc)[:100]}", flush=True)
        quotes = ""
    if quotes:
        parts.append("أرقام حيّة:\n" + quotes)
    try:
        found = search(q) or ""
    except Exception as exc:  # noqa: BLE001
        print(f"live search failed: {type(exc).__name__}: {str(exc)[:120]}", flush=True)
        found = ""
    if found.strip() and quotes:
        found = "\n".join(found.splitlines()[:2])[:700]        # the figures are already here: two results are context enough, and each token costs prefill on the CPU body
    if found.strip():
        parts.append("نتائج البحث:\n" + found)
    return "\n\n".join(parts)


def context_from(found: str, query: str) -> str:
    """The block appended to the user's live question: what was found (or that nothing came back), today's date, and how to answer."""
    day = today_line()
    if not (found or "").strip():
        return (f"\n\n[بحثتُ في الويب الآن ({day}) عن «{query}» ولم تصل نتائج. قل ذلك بصدق، ولا تخترع رقمًا، ولا تقل إن التاريخ الحالي في المستقبل.]")
    return (f"\n\n[ما وجدتُه حيًّا في الويب الآن، تاريخ اليوم {day}، عن «{query}»:\n{found}\n"
            f"أجب باختصار من هذه النتائج فقط: ابدأ بـ«بتاريخ اليوم {day}» ثم الرقم أو الخبر كما ورد حرفيًا، دون ذكر المصدر. لا تكتب أي سنة أو تاريخ غير الموجود هنا. التاريخ الحالي هو الحاضر وليس مستقبلًا.]")


def live_context(text: str, search=web_results, get=_get_json) -> str:
    """The block appended to a live question on the direct chat path, or '' (not live). When the search found nothing the block says so (the body must not invent a figure)."""
    if not live_question(text):
        return ""
    return context_from(live_block(text, search=search, get=get), search_query(text))

def _selftest() -> None:
    pa = plain_answer("أرقام حيّة:\nطقس دمشق، سوريا (Open-Meteo) — الآن: 5°م، غائم\n\nنتائج البحث:\n- دمشق 54° AccuWeather", "طقس دمشق اليوم")
    assert "5°م" in pa and "54" not in pa, pa
    assert weather_place("طقس دمشق اليوم") == "دمشق" and weather_place("ما حالة الطقس غدا في حلب") == "حلب" and weather_place("weather in Istanbul today") == "Istanbul"
    assert weather_place("ما الفرق بين الطقس والمناخ؟") == "" and weather_place("كيف الجو اليوم") == ""
    fake = {"geocoding": {"results": [{"name": "دمشق", "country": "سوريا", "latitude": 33.5, "longitude": 36.3}]},
            "forecast": {"current": {"time": "2026-12-17T10:00", "temperature_2m": 9.4, "weather_code": 0, "relative_humidity_2m": 50, "wind_speed_10m": 7},
                         "daily": {"time": ["2026-12-17", "2026-12-18"], "temperature_2m_max": [13.2, 12], "temperature_2m_min": [2.1, 3], "weather_code": [0, 3], "precipitation_probability_max": [0, 10]}}}
    wq = weather_quote("طقس دمشق اليوم", lambda u: fake["geocoding" if "geocoding" in u else "forecast"])
    assert "9°م" in wq and "العظمى 13°م" in wq and "سوريا" in wq, wq
    os.environ.pop("SHAM_LIVE_FACTS", None)
    yes = ("كيف حالك لماذا لم تبحث عن سعر الذهب اليوم", "ما سعر الذهب اليوم؟", "كم سعر صرف الدولار مقابل الليرة التركية", "ما أخبار اليوم", "الطقس في دمشق غدا", "طقس دمشق اليوم", "ما حالة الطقس اليوم في إسطنبول", "ما الفرق بين سعر الذهب اليوم وأمس",
           "ما آخر إصدار من بايثون", "what is the gold price today", "bitcoin price", "نتيجة مباراة ريال مدريد", "بكم الذهب عيار 21")
    no = ("كيف حالك اليوم", "مرحبا", "اكتب كود بايثون يجلب سعر البيتكوين", "ماذا تفعل الآن", "ما عاصمة فرنسا؟", "اشرح لي التمثيل الضوئي", "شغّل الأمر ls على حاسوبك الآن", "ما الفرق بين الطقس والمناخ؟", "ما هو سعر الصرف؟", "اشرح كيف يتحدد سعر الذهب")
    yes = yes + ("ابحث في الإنترنت عن آخر إصدار مستقر من لغة Python واذكر المصدر", "what is the latest stable Python release?")
    no = no + ("اكتب كود بايثون يطبع آخر إصدار", "ابحث في الكود عن الخطأ وأصلحه")
    for t in yes:
        assert live_question(t), t
    for t in no:
        assert not live_question(t), t
    assert search_query("كيف حالك لماذا لم تبحث عن سعر الذهب اليوم") == "سعر الذهب اليوم", search_query("كيف حالك لماذا لم تبحث عن سعر الذهب اليوم")
    assert search_query("ابحث في الويب عن آخر إصدار من Python") == "آخر إصدار من Python"
    assert search_query("مرحبا، ما سعر الذهب اليوم؟") == "ما سعر الذهب اليوم"
    tools = "- web_search(query) — x\n\n"
    u, done = agent_turn(tools + "المستخدم: مرحبا\nشام: أهلا\nالمستخدم: كيف حالك لماذا لم تبحث عن سعر الذهب اليوم\nشام:")
    assert u == "كيف حالك لماذا لم تبحث عن سعر الذهب اليوم" and not done, (u, done)
    u, done = agent_turn(tools + "المستخدم: ما سعر الذهب اليوم؟\nشام: <tool_call>{\"name\": \"web_search\", \"arguments\": {\"query\": \"x\"}}</tool_call>\nنتيجة الأداة web_search:\n4300$\nشام:")
    assert u == "ما سعر الذهب اليوم؟" and done
    u, done = agent_turn(tools + "المستخدم: ما سعر الذهب أمس؟\nنتيجة الأداة web_search:\nقديم\nالمستخدم: والآن ما سعر الذهب اليوم؟\nشام:")
    assert u == "والآن ما سعر الذهب اليوم؟" and not done
    assert agent_turn("no user line") == ("", False)
    assert claims_future("لا توجد معلومات عن سعر الذهب في 2026، لأن هذا التاريخ مستقبلي") and claims_future("that date is in the future")
    assert not claims_future("سعر الذهب اليوم 4,300 دولار للأونصة")
    ctx = live_context("ما سعر الذهب اليوم؟", search=lambda q: "- Kitco: Gold 4,312.40 USD/oz (https://kitco.com)", get=lambda u: 1 / 0)
    assert "4,312.40" in ctx and "تاريخ اليوم" in ctx and "ليس مستقبلًا" in ctx
    assert live_context("مرحبا", search=lambda q: 1 / 0) == ""
    assert "لم تصل نتائج" in live_context("ما سعر الذهب اليوم؟", search=lambda q: "", get=lambda u: 1 / 0)
    assert "لم تصل نتائج" in live_context("ما سعر الذهب اليوم؟", search=lambda q: 1 / 0, get=lambda u: 1 / 0)
    def fake_get(url):
        if "er-api" in url:
            return {"rates": {"TRY": 42.5, "EGP": 50.0}, "time_last_update_utc": "Thu, 17 Dec 2026 00:02:31 +0000"}
        if "XAU" in url:
            return {"price": 3657.82, "updatedAt": "2026-12-16T21:21:36Z"}
        if "BTC" in url:
            return {"data": {"amount": "43753.9"}}
        raise OSError("offline")
    g = live_quotes("كيف حالك لماذا لم تبحث عن سعر الذهب اليوم", get=fake_get)
    assert "3,657.82" in g and "عيار 21" in g and "117.60" in g, g
    g = live_quotes("سعر الذهب اليوم في تركيا", get=fake_get)
    assert "TRY" in g and "155,457.35" in g, g
    assert "1 USD = 42.50 TRY" in live_quotes("كم سعر صرف الدولار مقابل الليرة التركية", get=fake_get)
    assert "43,753.90" in live_quotes("bitcoin price", get=fake_get)
    assert live_quotes("ما أخبار اليوم", get=fake_get) == ""
    assert live_quotes("سعر الفضة", get=fake_get) == ""          # the source failed: nothing invented
    ctx = live_context("ما سعر الذهب اليوم؟", search=lambda q: "", get=fake_get)
    assert "3,657.82" in ctx and "لم تصل" not in ctx, ctx
    assert local_time("2026-12-16T21:21:36Z") == "2026-12-17 00:21", local_time("2026-12-16T21:21:36Z")
    assert local_time("Thu, 17 Dec 2026 00:02:31 +0000") == "2026-12-17 03:02" and local_time("x") == ""
    y = today_line()[:4]
    assert wrong_years(f"التاريخ 2016 والسعر 3,658", "") and not wrong_years(f"بتاريخ اليوم {y}-12-17 السعر 3,658", "")
    assert "3,657.82" in plain_answer("أرقام حيّة:\n" + live_quotes("سعر الذهب", get=fake_get), "سعر الذهب")
    os.environ["SHAM_LIVE_FACTS"] = "0"
    assert not live_question("ما سعر الذهب اليوم؟")
    os.environ.pop("SHAM_LIVE_FACTS", None)
    print("sham_live_facts self-test OK")


if __name__ == "__main__":
    _selftest()
