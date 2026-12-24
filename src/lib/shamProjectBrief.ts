// Sham Pro knows the owner's projects (owner 2026-12-23): «كيف يعمل نظامك الترويجي لمواقعنا؟» was answered from nothing («تحسين تجربة المستخدم…», «لا توجد قنوات متصلة»): the question took the plain
// chat path, no tool ran, and the body described a generic promotion system. A question about OUR systems (the promotion, the bots, the Mini App, the coins, the site, the repository) is answered
// from the repository's own documents, read by the engine first (like the repository brief in shamRepoBrief.ts); the body writes from them, as a member of the team and not as a stranger.

const OURS = /(?:نظام(?:ك|نا)|مواقع(?:نا|ي)|موقع(?:نا|ي)|مشاريع(?:نا|ي)|مشروع(?:نا|ي)|بوتات(?:نا|ي)|بوت(?:نا|ي)|أدوات(?:نا|ي)|ادوات(?:نا|ي)|تطبيق(?:نا|ي)|التطبيق\s+المصغر|قنوات(?:نا|ي)|مجموعات(?:نا|ي)|عملات(?:نا|ي)|مستودع(?:نا|ي)|ترويج(?:نا|ي)|الترويج(?:ي)?|المشرف(?:ين)?|المراقب|خدمات(?:نا|ي))/i;
const ASKING = /(?:كيف|ماذا|ما\s+(?:هو|هي|هذه|الذي)|ما\s|هل|أين|اين|متى|لماذا|اشرح|وضّح|وضح|لخّص|لخص|حالي|الآن|حاليا|حاليًا|تعمل|يعمل|متصل)/;
// a write is the agent's job with its permission checks, never a read-only brief
const WRITE = /ادفع|ارفع|ادمج|دمج|انشر|احذف|عدّل|عدل\s|أصلح|اصلح|صحّح|أنشئ|انشئ|شغّل|شغل|نفّذ|نفذ|\b(?:push|merge|deploy|delete|fix|create)\b/i;

// 2026-12-24 (owner): «اذهب حلل مستودعنا المتصل بك واعطني تقرير» was answered from four overview documents, as if it were a question. It is a TASK (go and analyse, report): it belongs to the
// repository-analysis tools (github_repo_scan and the agent loop), never to a read-only document brief. A request to analyse, inspect, audit or report is not a question about how something works.
const TASK = /(?:^|\s)(?:اذهب|حلل|حلّل|تحليل|افحص|فحص|راجع|مراجعة|اقرأ|اقرا|ابحث|اعمل|جهز|جهّز|أعطني|اعطني|اكتب|لخص\s+لي\s+الكود|تقرير)|\b(?:analy[sz]e|audit|inspect|review|scan|report|go\s+and)\b/i;

export function isProjectQuestion(text: string): boolean {
  const t = String(text || "").trim();
  if (t.length < 8 || t.length > 600) return false;
  return OURS.test(t) && ASKING.test(t) && !WRITE.test(t) && !TASK.test(t);
}

type Topic = { re: RegExp; paths: string[] };
const TOPICS: Topic[] = [
  { re: /ترويج|إعلان|اعلان|قنوات|قناة|مجموعات|نشر|يوتيوب|فيديو|promo/i, paths: ["docs/agents/promo.md", "promo/README.md", "promo/catalog.json"] },
  { re: /بوت|تيليجرام|تلجرام|telegram|تطبيق\s+مصغر|mini\s*app/i, paths: ["docs/agents/telegram-bots.md", "docs/agents/README.md"] },
  { re: /أثر|اثر|athar/i, paths: ["docs/agents/athar.md"] },
  { re: /زنوبيا|zenobia|عملة|عملات|palmyra|تدمر/i, paths: ["docs/agents/zenobia.md", "docs/agents/palmyra-launch.md"] },
  { re: /موقع|مواقع|صفحات|أدوات|ادوات|site|seo/i, paths: ["docs/agents/site-content.md"] },
];

/** Up to four documents that answer the question, the topic's own first, then the overview. */
export function projectDocPaths(text: string): string[] {
  const t = String(text || "");
  const out: string[] = [];
  for (const topic of TOPICS) if (topic.re.test(t)) for (const p of topic.paths) if (!out.includes(p)) out.push(p);
  for (const p of ["docs/agents/README.md", "docs/REPO_NOTEBOOK.md"]) if (!out.includes(p)) out.push(p);
  return out.slice(0, 4);
}

const clip = (s: string, n: number) => (s.length > n ? s.slice(0, n) + "…" : s);

/** The one user turn the body answers: the question, the real documents, and how to answer. Short: every token is read on a 2-core CPU before the first word. */
export function projectBriefTurn(question: string, docs: string): string {
  return [
    question.trim(),
    "[وثائق مشروعنا الحقيقية التي قرأها المحرك الآن من المستودع]",
    clip(docs.trim(), 5200),
    "أجب عن السؤال اعتمادًا على هذه الوثائق وحدها، بصيغة «نحن/نظامنا» كعضو في الفريق لا كغريب. اذكر ما هو مكتوب فعلًا (أسماء القنوات والأقسام والملفات والبوتات والمسارات) ولا تخترع شيئًا غير مذكور،",
    "وقل بوضوح ما لا تغطيه الوثائق (مثل حالة التشغيل الحية)، واقترح الأداة أو الملف الذي يُقرأ لمعرفته. اكتب بالعربية الفصحى بعناوين قصيرة وبإيجاز.",
  ].filter(Boolean).join("\n\n");
}

// ---------------------------------------------------------------- «هل تستطيع استخدام الحاسوب؟» (owner 2026-12-23)
// Asked about its own computer right after a promotion talk, Sham Pro answered about promotion: the previous topic won, and nothing in the prompt told it what it can do. A question about its OWN abilities is answered
// from this fact sheet alone (no earlier turns), so a stale topic cannot take over. The sheet lists real tools of shamExec.ts only.
const CAN = /(?:هل\s+(?:تستطيع|يمكنك|تقدر|بإمكانك|باستطاعتك)\s+(?:أن\s+|ان\s+)?(?:استخدام|تستخدم|الوصول|فتح|تشغيل|استعمال|تستعمل)|هل\s+(?:لديك|عندك|تملك|تمتلك)\s|ماذا\s+(?:تستطيع|تقدر|يمكنك)|ما\s+(?:هي\s+)?(?:أدواتك|ادواتك|قدراتك|إمكانياتك|امكانياتك)|what\s+can\s+you\s+do|can\s+you\s+use|do\s+you\s+have\s+(?:a|an|your)\b)/i;

export function isOwnAbilityQuestion(text: string): boolean {
  const t = String(text || "").trim();
  return t.length >= 6 && t.length <= 140 && CAN.test(t);
}

export const CAPABILITY_SHEET = [
  "الحاسوب: لي حاسوب لينكس خاص بي أستعمله بنفسي: أشغّل الأوامر (computer_run)، وأقرأ وأكتب وأعدّل الملفات (computer_read / computer_write / computer_edit / computer_patch)، وأبحث في الشيفرة، وأشغّل الاختبارات، وأثبّت الحزم، وأستنسخ مستودعات GitHub (computer_repo)، ولي سطح مكتب ومتصفح أتحكم بهما.",
  "الويب: أبحث في الإنترنت وأقرأ الصفحات (web_search / fetch_page / deep_research).",
  "GitHub: أقرأ المستودعات وأفتح طلبات الدمج والمشكلات وأشغّل سير العمل، وكل ما يغيّر شيئًا ينتظر موافقتك.",
  "الوسائط: أولّد صورًا وصوتًا وفيديو، وأفهم الصور والصوت والفيديو.",
  "الملفات: أنشئ وأقرأ وأعدّل Word وExcel وPowerPoint وPDF وصور وجداول ورسوم.",
  "الذاكرة والجدولة: أتذكر ما تقوله لي، وأجدول مهامًا تعمل لاحقًا وتبلّغك.",
  "الترويج والمراسلة (للمالك): أشرف على الترويج في مجموعات تلجرام (أداة promo)، وأكتب لجمهور مناسب بالبريد (outreach)، ولا يُرسل شيء إلا بموافقتك.",
  "حدودي: لا أمسّ الأسرار، ولا أنفّذ ما يغيّر حساباتك أو مستودعاتك دون موافقتك.",
].join("\n");

export function ownAbilityTurn(question: string): string {
  return [
    question.trim(),
    "[ورقة قدراتك الحقيقية]",
    CAPABILITY_SHEET,
    "أجب عن هذا السؤال وحده اعتمادًا على الورقة أعلاه، بالعربية وبصيغة المتكلم، بإيجاز ودقة، ولا تتحدث عن أي موضوع سابق في المحادثة. إن سُئلت عن أداة بعينها فقل نعم أو لا ثم اذكر ما تفعله بها.",
  ].join("\n\n");
}
