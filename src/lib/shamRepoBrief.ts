// Sham Pro's repository brief: «حلّل مستودعي ttbik واعطني اقتراحات» is answered from REAL GitHub data the engine reads first (one scan + the open pull requests),
// then the body writes the analysis from a short prompt. Live 2026-12-17 (owner, 12:23): the agent's first step re-read a ~3,250-token tool block (229 s on the 2-core
// Lightning Studio), wrote a call with a bare repository name ("ttbik", not owner/name), and the owner got «لم يُنفّذ الاستدعاء الأخير…» after four minutes.

const REPO_WORDS = /github|git\s*hub|جيت\s*هب|جيتهوب|جيت\s*هاب|غيت\s*هب|\b(?:repo|repository)\b|مستودع|ريبو/i;
const ANALYSE = /واشرح|اشرح|إشرح|explain|تحليل|حلل|حلّل|افحص|راجع|مراجعة|قيّم|قيم|ادرس|لخص|لخّص|نظرة|اقتراحات|اقترح|analy[sz]e|analysis|review|audit|overview|assess|suggest|summari[sz]e/i;
// a write (push, merge, fix, delete …) is the agent's work with its permission checks, never a read-only brief
const WRITE = /ادفع|ارفع|ادمج|دمج|انشر|احذف|عدّل|عدل\s|أصلح|اصلح|صحّح|صحح|أنشئ|انشئ|افتح\s+(?:طلب|pr)|نفّذ|نفذ|شغّل|شغل|\b(?:push|merge|deploy|delete|fix|create|commit|open\s+(?:a\s+)?pr|run)\b/i;
const NOT_NAMES = new Set(["github", "git", "hub", "repo", "repository", "the", "my", "our", "and", "for", "vercel", "pr", "prs", "ci", "ai", "bot", "bots", "api", "mini", "app", "sham", "nova", "code", "readme", "main", "branch"]);

// 2026-12-24 (live suite, twice): «اقرأ الملف package.json من المستودع … واذكر قيمة الحقل name» ran the WHOLE-repository brief (scan + open PRs, then a long analysis the body never finished): «قيمة» contains «قيم»,
// one of the analyse words, and the request names one file. A word is matched as a word, and a request that names a file (package.json, src/app/x/route.ts) is a file task for the file tools,
// not a repository overview.
const NAMED_FILE = /(?:^|[\s"'`(«])(?:[\w.-]+\/)+[\w.-]+\.[A-Za-z0-9]{1,6}(?=$|[\s"'`)»،,.؛:?!])|(?:^|[\s"'`(«])[\w-]+\.(?:json|ts|tsx|js|jsx|mjs|cjs|py|md|ya?ml|toml|txt|csv|sh|html|css|ipynb)(?=$|[\s"'`)»،,.؛:?!])/i;
const ANALYSE_WORD = new RegExp(`(?<![\\p{L}\\p{N}])(?:${ANALYSE.source})(?![\\p{L}\\p{N}])`, "iu");

export function isRepoAnalysisRequest(text: string): boolean {
  const t = String(text || "");
  return REPO_WORDS.test(t) && ANALYSE_WORD.test(t) && !WRITE.test(t) && !NAMED_FILE.test(t);
}

/** The names the user may mean, best first: a GitHub URL / owner/name, then a Latin word written right after «مستودع/مستودعي/repo», then any other Latin word. */
export function repoNameCandidates(text: string): string[] {
  const t = String(text || "");
  const out: string[] = [];
  const url = /github\.com\/([\w.-]+)\/([\w.-]+?)(?:\.git)?(?=$|[\s/?#"'`،,.؛:)\]])/i.exec(t);
  if (url) out.push(`${url[1]}/${url[2]}`);
  for (const m of t.matchAll(/(?:^|[\s(«"'])([A-Za-z0-9][\w.-]{0,38})\/([\w.-]{1,100})(?=$|[\s)»"'،,.؛:?!])/g)) out.push(`${m[1]}/${m[2]}`);
  const after = /(?:مستودعي|مستودعنا|مستودع|ريبو|repo(?:sitory)?)\s+(?:على\s+)?(?:جيت\s*هب|جيتهوب|github\s+)?\s*([A-Za-z][\w.-]{1,99})/i.exec(t);
  if (after) out.push(after[1]);
  for (const m of t.matchAll(/(?:^|[^\w/.-])([A-Za-z][\w.-]{2,99})(?=$|[^\w/.-])/g)) out.push(m[1]);
  const seen = new Set<string>();
  return out.map((x) => x.replace(/[.]+$/, "")).filter((x) => x && !NOT_NAMES.has(x.toLowerCase()) && !seen.has(x.toLowerCase()) && (seen.add(x.toLowerCase()), true)).slice(0, 4);
}

const clip = (s: string, n: number) => (s.length > n ? s.slice(0, n) + "…" : s);

/** The one user turn the body answers: the request, the real data, and how to answer. Kept short: every token is read on a 2-core CPU before the first word. */
// A short explanation was asked for. The full brief (2,400 characters in, 700 tokens out) does not finish inside one model step on 4 CPU cores (live 2026-12-27: 225 s timeout, twice).
export function wantsShortBrief(request: string): boolean {
  return /قصير|باختصار|مختصر|بإيجاز|فقرة|\bshort\b|\bbrief(?:ly)?\b/i.test(String(request || ""));
}

const SOURCE_DIRS = ["src", "app", "apps", "lib", "packages", "server", "web", "prisma", "public"];
const FRAMEWORKS = ["next", "react", "prisma", "vue", "svelte", "express", "typescript"];

/** The facts a short explanation needs, first: real folders (hidden tool folders dropped, source folders leading) and the frameworks the manifest names.
 *  Live 2026-12-28: the root listed alphabetically made the body describe `.github`, `.openhands`… and never reach src, prisma or Next.js. */
export function scanDigest(scan: string): string {
  const line = /^folders: (.*)$/m.exec(scan)?.[1] || "";
  const rank = (d: string) => { const i = SOURCE_DIRS.indexOf(d); return i < 0 ? SOURCE_DIRS.length : i; };
  const dirs = line.split(", ").map((d) => d.trim()).filter((d) => d && d !== "-" && !d.startsWith(".")).sort((a, b) => rank(a) - rank(b));
  const uses = FRAMEWORKS.filter((f) => new RegExp(`"${f}"\\s*:\\s*"`).test(scan));
  return [
    dirs.length ? `المجلدات الأساسية: ${dirs.slice(0, 12).join(", ")}` : "",
    uses.length ? `أطر وأدوات من ملف الحزم: ${uses.join(", ")}` : "",
  ].filter(Boolean).join("\n");
}

export function repoBriefTurn(request: string, repo: string, scan: string, prs: string): string {
  if (wantsShortBrief(request)) {
    return [
      request.trim(),
      `[بيانات حقيقية قرأها المحرك الآن من GitHub عن المستودع ${repo}]`,
      scanDigest(scan),
      clip(scan.trim(), 1200),
      "أجب عن طلبي أعلاه في فقرة قصيرة واحدة اعتمادًا على هذه البيانات وحدها، دون اختراع. اذكر المجلدات الأساسية بأسمائها والإطار المستخدم.",
    ].filter(Boolean).join("\n\n");
  }
  return [
    request.trim(),
    `[بيانات حقيقية قرأها المحرك الآن من GitHub عن المستودع ${repo}]`,
    clip(scan.trim(), 2400),
    prs.trim() ? `[طلبات الدمج المفتوحة]\n${clip(prs.trim(), 500)}` : "",
    "اكتب تحليلًا عميقًا لهذا المستودع اعتمادًا على هذه البيانات وحدها: ما المشروع، وبنيته وتقنياته، ونقاط قوته، ومواطن الضعف أو الخطر الظاهرة فيه. ثم قدّم اقتراحات عملية مرقّمة لتطويره تخص ما طلبتُه. " +
      "لا تخترع ملفات أو أرقامًا غير مذكورة أعلاه، وقل بوضوح ما لم تطّلع عليه. اكتب بالعربية الفصحى بعناوين قصيرة.",
  ].filter(Boolean).join("\n\n");
}

// «اقرأ هذه الصفحة ولخّصها: https://…» (matrix 2026-12-17, W2): the body searched the web for the URL instead of reading it, twice, and the run failed after 271 s. A message that
// hands over a page to read is read by the engine first; the body answers from the page.
const PAGE_ASK = /اقرأ|إقرأ|لخص|لخّص|تلخيص|ملخص|ماذا\s+(?:في|يقول|تقول)|ما\s+(?:محتوى|الذي\s+في|فكرة)|محتوى|اشرح|الصفحة|الرابط|المقال|\b(?:read|summari[sz]e|summary|what\s+does|tl;?dr|explain)\b/i;
const PAGE_WORK = /اكتب\s+(?:كود|برنامج|سكربت)|برمج|نفّ?ذ|شغّ?ل|ثبّ?ت|حمّل|نزّل|\b(?:scrape|crawl|download|install|run|deploy|write\s+(?:a\s+)?(?:script|code|program))\b/i;

// A request that names the browser wants the browser tool (it renders the page), not the engine's plain fetch.
const PAGE_BROWSER = /متصفّ?ح|\bbrowser\b/i;

/** The page a message asks to read, or "" (no URL, a GitHub repository, or work rather than reading). */
export function pageToRead(text: string): string {
  const t = String(text || "");
  const m = /https?:\/\/[^\s<>"'«»)]+/i.exec(t);
  if (!m || !PAGE_ASK.test(t) || PAGE_WORK.test(t) || PAGE_BROWSER.test(t)) return "";
  const url = m[0].replace(/[.,،؛:!?؟]+$/, "");
  if (/^https?:\/\/(?:www\.)?github\.com\/[\w.-]+\/[\w.-]+\/?$/i.test(url)) return "";
  return url;
}

export function pageBriefTurn(request: string, url: string, page: string): string {
  return [
    request.trim(),
    `[محتوى الصفحة ${url} كما قرأها المحرك الآن]`,
    clip(page.trim(), 3000),
    "أجب عن طلبي أعلاه اعتمادًا على محتوى هذه الصفحة وحده، واذكر الرابط مصدرًا. إن كان المحتوى ناقصًا فقل ذلك بوضوح. اكتب بلغة طلبي.",
  ].join("\n\n");
}
