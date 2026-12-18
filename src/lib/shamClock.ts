// Sham Pro's own clock: a question that only asks for today's date or the time is answered from the server clock (no model call, no typo).
// Live 2026-12-17 (matrix D1): «ما تاريخ اليوم وكم الساعة الآن في إسطنبول؟» took 27 s and the body wrote «17 ديسمبر 2626».

const MONTHS_AR = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"];
const DAYS_AR: Record<string, string> = { Mon: "الاثنين", Tue: "الثلاثاء", Wed: "الأربعاء", Thu: "الخميس", Fri: "الجمعة", Sat: "السبت", Sun: "الأحد" };

/** Places a clock question may name -> [IANA zone, the name said back]. A place not listed is left to the model (with its live tools). */
const PLACES: [RegExp, string, string, string][] = [
  [/(?:إ|ا)سطنبول|istanbul|تركيا|turkey|أنقرة|انقرة|ankara/i, "Europe/Istanbul", "إسطنبول", "Istanbul"],
  [/دمشق|سوريا|سورية|حلب|damascus|syria|aleppo/i, "Asia/Damascus", "دمشق", "Damascus"],
  [/القاهرة|مصر|cairo|egypt/i, "Africa/Cairo", "القاهرة", "Cairo"],
  [/الرياض|السعودية|مكة|جدة|riyadh|saudi/i, "Asia/Riyadh", "الرياض", "Riyadh"],
  [/دبي|أبوظبي|ابوظبي|الإمارات|الامارات|dubai|uae/i, "Asia/Dubai", "دبي", "Dubai"],
  [/بيروت|لبنان|beirut|lebanon/i, "Asia/Beirut", "بيروت", "Beirut"],
  [/بغداد|العراق|baghdad|iraq/i, "Asia/Baghdad", "بغداد", "Baghdad"],
  [/الأردن|الاردن|jordan|amman/i, "Asia/Amman", "عمّان", "Amman"],
  [/لندن|بريطانيا|london|\buk\b/i, "Europe/London", "لندن", "London"],
  [/باريس|فرنسا|paris|france/i, "Europe/Paris", "باريس", "Paris"],
  [/برلين|ألمانيا|المانيا|berlin|germany/i, "Europe/Berlin", "برلين", "Berlin"],
  [/موسكو|روسيا|moscow|russia/i, "Europe/Moscow", "موسكو", "Moscow"],
  [/نيويورك|new\s*york/i, "America/New_York", "نيويورك", "New York"],
  [/طوكيو|اليابان|tokyo|japan/i, "Asia/Tokyo", "طوكيو", "Tokyo"],
];

const ASKS_AR = /(?:كم|ما|ماهي|ما\s+هي|قديش|شو)\s*(?:هي\s+)?الساعة|الساعة\s+(?:كم|الآن|الان)|(?:ما|ماهو|ما\s+هو|شو|ايش|إيش)\s*(?:هو\s+)?(?:تاريخ|التاريخ)|تاريخ\s+(?:اليوم|اليوم؟)|التاريخ\s+(?:اليوم|الآن|الان)|(?:أي|اي|ما|ماهو|ما\s+هو)\s+(?:هو\s+)?(?:يوم|اليوم)\s+(?:اليوم|هذا|نحن)|(?:اليوم|نحن)\s+(?:في\s+)?(?:أي|اي|كم)\s+(?:يوم|تاريخ|من\s+الشهر)|الوقت\s+(?:الآن|الان|الحالي)|(?:كم|ما)\s+الوقت/;
const ASKS_EN = /what(?:'s|\s+is)\s+(?:the\s+)?(?:current\s+)?(?:time|date)|what\s+time\s+is\s+it|what\s+day\s+is\s+(?:it|today)|today'?s\s+date|current\s+(?:time|date)|time\s+now/i;
// anything else in the message (a price, the weather, a task, an age to work out) is not a plain clock question
const OTHER = /ذهب|سعر|أسعار|اسعار|طقس|الجو|حرارة|أخبار|اخبار|مباراة|دولار|ليرة|عملة|صلاة|الصلاة|أذان|اذان|عمر|كم\s+(?:يوم|سنة|شهر)\s+(?:بقي|باقي|مضى|حتى|منذ|بين)|رمضان|عيد|اكتب|برمج|كود|حلل|ابحث|weather|price|gold|news|prayer|how\s+many\s+days|until|since|code/i;

export function isClockQuestion(text: string): boolean {
  const t = String(text || "").trim();
  if (!t || t.length > 90 || OTHER.test(t)) return false;
  return ASKS_AR.test(t) || ASKS_EN.test(t);
}

function parts(now: Date, zone: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const p of new Intl.DateTimeFormat("en-US", { timeZone: zone, year: "numeric", month: "numeric", day: "numeric", weekday: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZoneName: "shortOffset" }).formatToParts(now)) out[p.type] = p.value;
  return out;
}

/** The answer to a plain date / time question, or null (not one, or it names a place this clock does not know). defaultZone = the owner's zone (SHAM_CLOCK_TZ). */
export function clockAnswer(text: string, now: Date = new Date(), defaultZone = (process.env.SHAM_CLOCK_TZ || "Europe/Istanbul").trim()): string | null {
  if (!isClockQuestion(text)) return null;
  const t = String(text || "");
  const place = PLACES.find(([re]) => re.test(t));
  // «في <مكان>» / "in <place>" naming a place that is not in the list: the model answers it (it may know the zone), not a wrong clock
  if (!place && /(?:\s|^)(?:في|ب)\s*[\u0600-\u06FF]{3,}|\bin\s+[A-Z][a-z]+/.test(t.replace(/(?:في\s+)?(?:الوقت|اليوم|هذا|الشهر|العالم)/g, ""))) return null;
  const zone = place ? place[1] : defaultZone;
  let p: Record<string, string>;
  try { p = parts(now, zone); } catch { return null; }
  const offset = (p.timeZoneName || "GMT").replace("GMT", "UTC").replace(/^UTC$/, "UTC+0");
  const ymd = `${p.year}-${String(p.month).padStart(2, "0")}-${String(p.day).padStart(2, "0")}`;
  const hm = `${p.hour === "24" ? "00" : p.hour}:${p.minute}`;
  const english = !/[\u0600-\u06FF]/.test(t);
  if (english) {
    const city = place ? place[3] : zone === "Europe/Istanbul" ? "Istanbul" : zone;
    const date = new Intl.DateTimeFormat("en-GB", { timeZone: zone, weekday: "long", day: "numeric", month: "long", year: "numeric" }).format(now);
    return `Today is ${date} (${ymd}), and the time now is ${hm} in ${city} (${offset}).`;
  }
  const city = place ? place[2] : zone === "Europe/Istanbul" ? "إسطنبول" : zone;
  return `اليوم ${DAYS_AR[p.weekday] || ""} ${Number(p.day)} ${MONTHS_AR[Number(p.month) - 1]} ${p.year} (${ymd})، والساعة الآن ${hm} بتوقيت ${city} (${offset}).`;
}
