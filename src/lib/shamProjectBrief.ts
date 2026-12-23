// Sham Pro knows the owner's projects (owner 2026-12-23): «كيف يعمل نظامك الترويجي لمواقعنا؟» was answered from nothing («تحسين تجربة المستخدم…», «لا توجد قنوات متصلة»): the question took the plain
// chat path, no tool ran, and the body described a generic promotion system. A question about OUR systems (the promotion, the bots, the Mini App, the coins, the site, the repository) is answered
// from the repository's own documents, read by the engine first (like the repository brief in shamRepoBrief.ts); the body writes from them, as a member of the team and not as a stranger.

const OURS = /(?:نظام(?:ك|نا)|مواقع(?:نا|ي)|موقع(?:نا|ي)|مشاريع(?:نا|ي)|مشروع(?:نا|ي)|بوتات(?:نا|ي)|بوت(?:نا|ي)|أدوات(?:نا|ي)|ادوات(?:نا|ي)|تطبيق(?:نا|ي)|التطبيق\s+المصغر|قنوات(?:نا|ي)|مجموعات(?:نا|ي)|عملات(?:نا|ي)|مستودع(?:نا|ي)|ترويج(?:نا|ي)|الترويج(?:ي)?|المشرف(?:ين)?|المراقب|خدمات(?:نا|ي))/i;
const ASKING = /(?:كيف|ماذا|ما\s+(?:هو|هي|هذه|الذي)|ما\s|هل|أين|اين|متى|لماذا|اشرح|وضّح|وضح|لخّص|لخص|حالي|الآن|حاليا|حاليًا|تعمل|يعمل|متصل)/;
// a write is the agent's job with its permission checks, never a read-only brief
const WRITE = /ادفع|ارفع|ادمج|دمج|انشر|احذف|عدّل|عدل\s|أصلح|اصلح|صحّح|أنشئ|انشئ|شغّل|شغل|نفّذ|نفذ|\b(?:push|merge|deploy|delete|fix|create)\b/i;

export function isProjectQuestion(text: string): boolean {
  const t = String(text || "").trim();
  if (t.length < 8 || t.length > 600) return false;
  return OURS.test(t) && ASKING.test(t) && !WRITE.test(t);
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
