export type FxRow = { code: string; name: string; rate: number | null; source: string };
export type MarketSnapshot = {
  updatedAt: string;
  goldUsd: number | null;
  goldGram24: number | null;
  goldGram21: number | null;
  goldGram21Syp: number | null;
  goldGram21Try: number | null;
  sypPerUsd: number | null;
  tryPerUsd: number | null;
  btc: number | null;
  eth: number | null;
  sol: number | null;
  fx: FxRow[];
  note: string;
};

import { keepLastGood } from "./lastGood";

const FX = [
  { code: "TRY", name: "ليرة تركية" },
  { code: "SYP", name: "ليرة سورية" },
  { code: "SAR", name: "ريال سعودي" },
  { code: "AED", name: "درهم إماراتي" },
  { code: "EGP", name: "جنيه مصري" },
  { code: "IQD", name: "دينار عراقي" },
  { code: "JOD", name: "دينار أردني" },
  { code: "LBP", name: "ليرة لبنانية" },
  { code: "QAR", name: "ريال قطري" },
  { code: "KWD", name: "دينار كويتي" },
  { code: "BHD", name: "دينار بحريني" },
  { code: "OMR", name: "ريال عماني" },
  { code: "YER", name: "ريال يمني" },
  { code: "ILS", name: "شيكل" },
] as const;

const TROY = 31.1034768;

async function getJson(url: string): Promise<unknown | null> {
  try {
    const res = await fetch(url, {
      headers: { accept: "application/json", "user-agent": "ShamAI-markets/1.0" },
      next: { revalidate: 300 },
      signal: AbortSignal.timeout(6000),
    });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

async function coinbase(pair: string): Promise<number | null> {
  const data = (await getJson(`https://api.coinbase.com/v2/prices/${pair}/spot`)) as {
    data?: { amount?: string };
  } | null;
  const n = Number(data?.data?.amount);
  return Number.isFinite(n) ? n : null;
}

export async function fetchMarkets(): Promise<MarketSnapshot> {
  const [gold, btc, eth, sol, frank, open] = await Promise.all([
    getJson("https://api.gold-api.com/price/XAU") as Promise<{ price?: number } | null>,
    coinbase("BTC-USD"),
    coinbase("ETH-USD"),
    coinbase("SOL-USD"),
    getJson("https://api.frankfurter.dev/v2/rates?base=USD&quotes=TRY,SAR,AED,EGP,JOD,QAR,KWD,ILS") as Promise<
      { quote?: string; rate?: number }[] | null
    >,
    getJson("https://open.er-api.com/v6/latest/USD") as Promise<{ rates?: Record<string, number> } | null>,
  ]);

  const frankMap = new Map<string, number>();
  if (Array.isArray(frank)) {
    for (const row of frank) {
      if (row.quote && typeof row.rate === "number") frankMap.set(row.quote, row.rate);
    }
  }
  const openRates = open?.rates || {};
  const fx: FxRow[] = FX.map((item) => {
    const fromFrank = frankMap.get(item.code);
    if (typeof fromFrank === "number") return { ...item, rate: fromFrank, source: "Frankfurter" };
    const fromOpen = openRates[item.code];
    if (typeof fromOpen === "number") return { ...item, rate: fromOpen, source: "ExchangeRate-API" };
    return { ...item, rate: null, source: "غير متاح" };
  });

  const goldUsd = typeof gold?.price === "number" ? gold.price : null;
  const gram24 = goldUsd ? goldUsd / TROY : null;
  const gram21 = gram24 ? gram24 * (21 / 24) : null;
  const syp = fx.find((row) => row.code === "SYP")?.rate ?? null;
  const tryRate = fx.find((row) => row.code === "TRY")?.rate ?? null;
  return keepLastGood("markets-ar", {
    updatedAt: new Date().toISOString(),
    goldUsd,
    goldGram24: gram24,
    goldGram21: gram21,
    goldGram21Syp: gram21 && syp ? gram21 * syp : null,
    goldGram21Try: gram21 && tryRate ? gram21 * tryRate : null,
    sypPerUsd: syp,
    tryPerUsd: tryRate,
    btc,
    eth,
    sol,
    fx,
    note: "مرجع سوقي مجاني، ليس سعر صرافة محلي ولا توصية. الليرة السورية والعراقية واللبنانية من مزود يومي، والباقي من نشرة فرانكفورتر.",
  });
}


// ---------------------------------------------------------------- live facts for the bots (owner screenshot 2026-12-17)
// SHAM AI was asked «لماذا لم تبحث عن سعر الذهب اليوم»: its web search returned a Syrian dollar page, and the model answered that 2026 is "the future"
// and offered 2024/2025. A price, rate or weather question is answered from these free live sources (the same ones the markets page uses), with the
// number, the source and the update time, never from the model's memory. Used by the shared web_search (coderWeb.ts) and Sham Pro's live lane (shamAgent.ts).

export type LiveKind = "gold" | "silver" | "fx" | "crypto" | "weather";
export type LiveItem = { kind: LiveKind; title: string; url: string; lines: string[]; updatedAt: string | null };
export type LiveFacts = { at: string; items: LiveItem[] };
type LiveOpts = { fetchImpl?: typeof fetch; now?: Date; timeoutMs?: number };

const GOLD_RE = /ذهب|الذهب|دهب|عيار\s*(?:24|22|21|18)|أونص[ةه]|اونص[ةه]|\bgold\b|\bxau\b|\bounce\b/i;
const SILVER_RE = /فض[ةه]|الفض[ةه]|\bsilver\b|\bxag\b/i;
const CRYPTO_RE = /بيتكوين|بتكوين|بيتكوين|إيثيريوم|ايثيريوم|إيثريوم|ايثريوم|سولانا|كريبتو|عملات?\s*رقمي[ةه]|\bbitcoin\b|\bbtc\b|\bethereum\b|\beth\b|\bsolana\b|\bsol\b|\bcrypto\b/i;
const WEATHER_RE = /طقس|الطقس|درج[ةه]\s*الحرار[ةه]|الحرار[ةه]|أمطار|امطار|\bweather\b|\btemperature\b|\bforecast\b/i;
const PRICE_CUE = /سعر|أسعار|اسعار|كم\s|بكم|قيم[ةه]|صرف|اليوم|الآن|الان|حالي|حاليا|حاليًا|هلق|هلأ|\bprice|\brates?\b|how much|\bworth\b|\btoday\b|\bnow\b|\bcurrent\b|\bspot\b/i;

const FX_WORDS: [RegExp, string][] = [
  [/ليرة\s*(?:ال)?تركي[ةه]|الليرة التركي[ةه]|\btry\b|turkish lira/i, "TRY"],
  [/ليرة\s*(?:ال)?سوري[ةه]|الليرة السوري[ةه]|\bsyp\b|syrian pound/i, "SYP"],
  [/جنيه\s*(?:ال)?مصري|\begp\b|egyptian pound/i, "EGP"],
  [/ريال\s*(?:ال)?سعودي|\bsar\b|saudi riyal/i, "SAR"],
  [/درهم|\baed\b|dirham/i, "AED"],
  [/دينار\s*(?:ال)?أردني|دينار\s*(?:ال)?اردني|\bjod\b/i, "JOD"],
  [/دينار\s*(?:ال)?عراقي|\biqd\b/i, "IQD"],
  [/دينار\s*(?:ال)?كويتي|\bkwd\b/i, "KWD"],
  [/ريال\s*(?:ال)?قطري|\bqar\b/i, "QAR"],
  [/ليرة\s*(?:ال)?لبناني[ةه]|\blbp\b/i, "LBP"],
  [/يورو|\beur\b|\beuro/i, "EUR"],
  [/إسترليني|استرليني|\bgbp\b|pound sterling|british pound/i, "GBP"],
  [/روبل|\brub\b|ruble/i, "RUB"],
  [/\byen\b|\bjpy\b|الين الياباني/i, "JPY"],
];
const FX_GENERIC = /دولار|صرف|عمل[ةه]|عملات|\busd\b|dollar|exchange rate|currency/i;

/** Which live sources a text asks about (empty = none). */
export function liveKinds(text: string): LiveKind[] {
  const t = String(text || "");
  const out: LiveKind[] = [];
  if (GOLD_RE.test(t)) out.push("gold");
  if (SILVER_RE.test(t)) out.push("silver");
  if (CRYPTO_RE.test(t)) out.push("crypto");
  if (WEATHER_RE.test(t)) out.push("weather");
  if (FX_GENERIC.test(t) || FX_WORDS.some(([re]) => re.test(t))) out.push("fx");
  return out;
}

/** A question whose answer is a number that changes today: a price / rate (with a price cue) or the weather. */
export function isLiveFactsAsk(text: string): boolean {
  const t = String(text || "").trim();
  if (!t || t.length > 400) return false;
  const kinds = liveKinds(t);
  if (!kinds.length) return false;
  return kinds.includes("weather") || PRICE_CUE.test(t);
}

export const LIVE_TZ = "Europe/Istanbul";
/** «2026-12-17 00:30 بتوقيت إسطنبول» */
export function liveTimeLabel(iso: string | number | Date, tz = LIVE_TZ): string {
  const d = new Date(iso);
  if (isNaN(d.getTime())) return String(iso);
  try {
    const day = new Intl.DateTimeFormat("sv-SE", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit" }).format(d);
    const hm = new Intl.DateTimeFormat("en-GB", { timeZone: tz, hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(d);
    return tz === LIVE_TZ ? day + " " + hm + " بتوقيت إسطنبول" : day + " " + hm + " (" + tz + ")";
  } catch {
    return d.toISOString().slice(0, 16).replace("T", " ") + " UTC";
  }
}

const num = (n: number, digits = 2) => n.toLocaleString("en-US", { maximumFractionDigits: digits, minimumFractionDigits: digits });

async function liveJson(url: string, o: LiveOpts): Promise<any | null> {
  const f = o.fetchImpl || fetch;
  try {
    const res = await f(url, { headers: { accept: "application/json", "user-agent": "ShamAI-live/1.0" }, cache: "no-store", signal: AbortSignal.timeout(o.timeoutMs || 5000) } as RequestInit);
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

function fxCodesIn(text: string): string[] {
  const codes = FX_WORDS.filter(([re]) => re.test(text)).map(([, c]) => c);
  return [...new Set(codes)];
}

function weatherCity(text: string): string {
  const after = String(text || "").replace(/[?؟!.,،]/g, " ").split(WEATHER_RE).slice(1).join(" ");
  const STOP = new Set(["اليوم", "الآن", "الان", "غدا", "غدًا", "بكرة", "هلق", "حاليا", "حاليًا", "كيف", "ما", "هو", "هي", "كم", "today", "now", "tomorrow", "please", "is", "the", "what", "like"]);
  const words = after.split(/\s+/).filter(Boolean);
  const out: string[] = [];
  let started = false;
  for (const w0 of words) {
    let w = w0;
    if (!started) {
      if (/^(?:في|بمدينة|مدينة|in|at|for)$/i.test(w)) { started = true; continue; }
      const glued = /^(?:في|ب)(\p{L}{3,})$/u.exec(w);
      if (glued && !STOP.has(w)) { w = glued[1]; started = true; } else continue;
    }
    if (STOP.has(w.toLowerCase())) { if (out.length) break; continue; }
    out.push(w);
    if (out.length >= 3) break;
  }
  return out.join(" ") || (process.env.SHAM_DEFAULT_CITY || "Istanbul");
}

const WMO_AR: Record<number, string> = { 0: "صافٍ", 1: "صافٍ غالبًا", 2: "غائم جزئيًا", 3: "غائم", 45: "ضباب", 48: "ضباب", 51: "رذاذ خفيف", 53: "رذاذ", 55: "رذاذ كثيف", 61: "مطر خفيف", 63: "مطر", 65: "مطر غزير", 71: "ثلج خفيف", 73: "ثلج", 75: "ثلج كثيف", 80: "زخات مطر", 81: "زخات مطر", 82: "زخات غزيرة", 95: "عاصفة رعدية", 96: "عاصفة رعدية مع بَرَد", 99: "عاصفة رعدية مع بَرَد" };

async function liveWeather(text: string, o: LiveOpts): Promise<LiveItem | null> {
  const city = weatherCity(text);
  const geo = await liveJson("https://geocoding-api.open-meteo.com/v1/search?count=1&language=ar&name=" + encodeURIComponent(city), o);
  const g = geo?.results?.[0];
  if (g && typeof g.latitude === "number") {
    const w = await liveJson("https://api.open-meteo.com/v1/forecast?latitude=" + g.latitude + "&longitude=" + g.longitude + "&current=temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m&daily=temperature_2m_max,temperature_2m_min&forecast_days=1&timezone=auto", o);
    const c = w?.current;
    if (c && typeof c.temperature_2m === "number") {
      const place = [g.name, g.country].filter(Boolean).join("، ");
      const lines = [
        "الطقس الآن في " + place + ": " + num(c.temperature_2m, 1) + "°C" + (WMO_AR[c.weather_code] ? "، " + WMO_AR[c.weather_code] : "") + (typeof c.apparent_temperature === "number" ? "، الإحساس " + num(c.apparent_temperature, 1) + "°C" : ""),
        (typeof c.relative_humidity_2m === "number" ? "الرطوبة " + c.relative_humidity_2m + "%" : "") + (typeof c.wind_speed_10m === "number" ? "، الرياح " + num(c.wind_speed_10m, 1) + " كم/س" : ""),
      ];
      const d = w?.daily;
      if (d?.temperature_2m_max?.[0] != null) lines.push("اليوم: العظمى " + num(d.temperature_2m_max[0], 1) + "°C والصغرى " + num(d.temperature_2m_min[0], 1) + "°C");
      return { kind: "weather", title: "Open-Meteo", url: "https://open-meteo.com", lines: lines.filter(Boolean), updatedAt: new Date().toISOString() };
    }
  }
  // fallback: wttr.in (free, no key)
  const j = await liveJson("https://wttr.in/" + encodeURIComponent(g?.name || city) + "?format=j1", o);
  const c = j?.current_condition?.[0];
  if (!c || c.temp_C == null) return null;
  const desc = c.lang_ar?.[0]?.value || c.weatherDesc?.[0]?.value || "";
  const lines = [
    "الطقس الآن في " + (g?.name || city) + ": " + c.temp_C + "°C" + (desc ? "، " + desc : "") + (c.FeelsLikeC != null ? "، الإحساس " + c.FeelsLikeC + "°C" : ""),
    "الرطوبة " + c.humidity + "%، الرياح " + c.windspeedKmph + " كم/س",
  ];
  const day = j?.weather?.[0];
  if (day?.maxtempC != null) lines.push("اليوم: العظمى " + day.maxtempC + "°C والصغرى " + day.mintempC + "°C");
  return { kind: "weather", title: "wttr.in", url: "https://wttr.in/" + encodeURIComponent(g?.name || city), lines, updatedAt: new Date().toISOString() };
}

/** Real numbers for a price / rate / weather question, fetched now from free sources in parallel (each source ~0.3 s, 5 s cap). */
export async function liveFacts(text: string, o: LiveOpts = {}): Promise<LiveFacts> {
  const t = String(text || "");
  const kinds = liveKinds(t);
  const at = (o.now || new Date()).toISOString();
  if (!kinds.length) return { at, items: [] };
  const wantMetal = kinds.includes("gold") || kinds.includes("silver");
  const wantFx = kinds.includes("fx") || wantMetal;
  const [gold, silver, fxj, btc, eth, sol, weather] = await Promise.all([
    kinds.includes("gold") ? liveJson("https://api.gold-api.com/price/XAU", o) : null,
    kinds.includes("silver") ? liveJson("https://api.gold-api.com/price/XAG", o) : null,
    wantFx ? liveJson("https://open.er-api.com/v6/latest/USD", o) : null,
    kinds.includes("crypto") ? liveJson("https://api.coinbase.com/v2/prices/BTC-USD/spot", o) : null,
    kinds.includes("crypto") ? liveJson("https://api.coinbase.com/v2/prices/ETH-USD/spot", o) : null,
    kinds.includes("crypto") ? liveJson("https://api.coinbase.com/v2/prices/SOL-USD/spot", o) : null,
    kinds.includes("weather") ? liveWeather(t, o) : null,
  ]);
  const rates: Record<string, number> = fxj?.rates && typeof fxj.rates === "object" ? fxj.rates : {};
  const fxAt = typeof fxj?.time_last_update_unix === "number" ? new Date(fxj.time_last_update_unix * 1000).toISOString() : null;
  const asked = fxCodesIn(t);
  const items: LiveItem[] = [];
  const metal = (j: any, kind: "gold" | "silver") => {
    const oz = Number(j?.price);
    if (!Number.isFinite(oz) || oz <= 0) return;
    const g24 = oz / TROY;
    const ar = kind === "gold";
    const lines = [(ar ? "أونصة الذهب" : "أونصة الفضة") + ": " + num(oz) + " دولار"];
    if (ar) {
      lines.push("غرام الذهب بالدولار: عيار 24 = " + num(g24) + "، عيار 22 = " + num(g24 * 22 / 24) + "، عيار 21 = " + num(g24 * 21 / 24) + "، عيار 18 = " + num(g24 * 18 / 24));
    } else {
      lines.push("غرام الفضة: " + num(g24, 3) + " دولار");
    }
    const conv = [...new Set([...asked.filter((c) => c !== "USD"), "TRY", "EGP", "SAR", "AED"])].slice(0, 6);
    const parts = conv.filter((c) => typeof rates[c] === "number").map((c) => (ar ? "عيار 21 = " + num(g24 * 21 / 24 * rates[c]) + " " + c + "، عيار 24 = " + num(g24 * rates[c]) + " " + c : num(g24 * rates[c], 2) + " " + c));
    if (parts.length) lines.push((ar ? "الغرام بالعملات المحلية (السعر الرسمي للصرف): " : "غرام الفضة بالعملات: ") + parts.join("؛ "));
    items.push({ kind, title: "gold-api.com", url: "https://api.gold-api.com/price/" + (ar ? "XAU" : "XAG"), lines, updatedAt: typeof j?.updatedAt === "string" ? j.updatedAt : null });
  };
  metal(gold, "gold");
  metal(silver, "silver");
  if (kinds.includes("fx") && Object.keys(rates).length) {
    const codes = asked.length ? asked : ["TRY", "EUR", "SAR", "EGP", "SYP"];
    const lines = codes.filter((c) => typeof rates[c] === "number").map((c) => c === "EUR" || c === "GBP" ? "1 " + c + " = " + num(1 / rates[c], 4) + " USD (1 USD = " + num(rates[c], 4) + " " + c + ")" : "1 USD = " + num(rates[c], rates[c] < 10 ? 4 : 2) + " " + c);
    if (codes.includes("SYP")) lines.push("سعر الليرة السورية هنا هو السعر الرسمي بالليرة الجديدة، وقد يختلف سعر السوق المحلي في دمشق.");
    if (lines.length) items.push({ kind: "fx", title: "ExchangeRate-API", url: "https://open.er-api.com/v6/latest/USD", lines, updatedAt: fxAt });
  }
  if (kinds.includes("crypto")) {
    const c = (j: any, n: string) => { const v = Number(j?.data?.amount); return Number.isFinite(v) ? n + " = " + num(v) + " دولار" : ""; };
    const lines = [c(btc, "BTC"), c(eth, "ETH"), c(sol, "SOL")].filter(Boolean);
    if (lines.length) items.push({ kind: "crypto", title: "Coinbase", url: "https://api.coinbase.com/v2/prices/BTC-USD/spot", lines, updatedAt: new Date().toISOString() });
  }
  if (weather) items.push(weather);
  return { at, items };
}

/** The facts as a block the model reads (and the search tool prints). */
export function formatLiveFacts(f: LiveFacts): string {
  return f.items.map((it) => "[" + it.title + " — " + it.url + " — آخر تحديث: " + liveTimeLabel(it.updatedAt || f.at) + "]\n" + it.lines.join("\n")).join("\n\n");
}

/** A complete, sourced answer written from the facts alone (used when the model is unavailable or its text contradicts them). */
export function liveFactsAnswer(f: LiveFacts, arabic = true): string {
  if (!f.items.length) return "";
  const priced = f.items.some((it) => it.kind !== "weather");
  const head = arabic ? (priced ? "الأسعار الحية الآن (" : "الطقس الآن (") + liveTimeLabel(f.at) + "):" : "Live data now (" + liveTimeLabel(f.at) + "):";
  const body = f.items.map((it) => it.lines.map((l) => "• " + l).join("\n") + "\n" + (arabic ? "المصدر: " : "Source: ") + it.title + " (" + it.url + ")، " + (arabic ? "آخر تحديث " : "updated ") + liveTimeLabel(it.updatedAt || f.at)).join("\n\n");
  const note = arabic && priced ? "\n\nالأسعار مرجعية من مصادر مجانية، وقد تختلف قليلًا عن أسعار محلات الصاغة والصرافة المحلية." : "";
  return head + "\n\n" + body + note;
}

/** Does the answer carry at least one of the live numbers (so it was written from them)? */
export function citesLiveNumber(text: string, f: LiveFacts): boolean {
  const flat = String(text || "").replace(/[,\u066C\s]/g, "").replace(/[٠-٩]/g, (d) => String("٠١٢٣٤٥٦٧٨٩".indexOf(d)));
  const nums = f.items.flatMap((it) => it.lines.join(" ").match(/\d[\d,]*(?:\.\d+)?/g) || []).map((n) => n.replace(/,/g, "")).filter((n) => n.replace(/\D/g, "").length >= 2);
  return nums.some((n) => flat.includes(n.split(".")[0]));
}

/** Search hits for the shared web_search (coderWeb.ts): the live facts first, so a price question never rests on an unrelated page. */
export async function liveSearchHits(query: string, o: LiveOpts = {}): Promise<{ title: string; url: string; snippet: string; source: string }[]> {
  if (!isLiveFactsAsk(query)) return [];
  const f = await liveFacts(query, o).catch(() => null);
  if (!f?.items.length) return [];
  return f.items.map((it) => ({ title: "بيانات حية الآن: " + it.title + " (آخر تحديث " + liveTimeLabel(it.updatedAt || f.at) + ")", url: it.url, snippet: it.lines.join(" | "), source: "live" }));
}
