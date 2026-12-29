/**
 * Computer first (Sham copy of Nova's rule, owner order 2026-11-14: "everything Nova does goes through the computer", now Sham's). In the live task of 2026-11-15 Sham read the repository
 * with GitHub API tools (scan, list, read, code search), 7 of its 11 calls, and fetched nothing to its computer. For the owner, the first GitHub READ calls of a run are answered
 * with an instruction to use computer_repo instead of executing them (at most twice per run, so a hub outage cannot trap the run).
 */
const GITHUB_READ = new Set(["github_repo_scan", "github_list_files", "github_search_code", "github_repo_audit"]);
const redirected = new Map<string, number>();
const GITHUB_FILE_READ = new Set(["github_read_file", "github_read_files"]);
const LOOKUP_QUERY = /^@?[\p{L}\p{N}_.-]{2,40}$/u;     // a handle or a name (@Slaselbot, Slaselbot, streakBotLogic)
const REPO_SHAPE = /^[\w.-]+\/[\w.-]+$/;
const repoReady = new Set<string>();      // runs whose repository is already on the computer

const cloneFailed = new Set<string>();    // runs where bringing the repository to the computer failed: the other ways must stay open

export function markRepoFailed(runId: string | undefined): void {
  if (!runId) return;
  cloneFailed.add(runId);
  if (cloneFailed.size > 500) for (const k of [...cloneFailed].slice(0, 250)) cloneFailed.delete(k);
}

/** Called when computer_repo succeeded for a run: from then on single-file GitHub reads are answered with computer_read too (the files are right there). */
export function markRepoOnComputer(runId: string | undefined): void {
  if (!runId) return;
  repoReady.add(runId);
  if (repoReady.size > 500) for (const k of [...repoReady].slice(0, 250)) repoReady.delete(k);
}

/** Live mission 2026-12-12 (owner: «حلّل بوت السلاسل في مستودعنا ثم طوّره»): Sham Pro's first step was computer_search with a FILE PATH as the pattern, then three web searches for the
 *  repository on the open web, and only on the fifth step the clone. A request that names a repository gets the plan as a note in the step prompt: clone first, read by path inside the
 *  checkout, never the web. Once the clone is on the computer the note says where it is and what computer_search is for. Returns "" when no repository is named. */
const SINGLE_FILE = /(?:^|[\s"'`(«])((?:[\w.-]+\/)*[\w.-]+\.(?:json|tsx?|jsx?|mjs|cjs|py|md|ya?ml|toml|txt|csv|sh|html|css))(?=$|[\s"'`)»،,.؛:?!])/i;
const WORKISH = /استنسخ|clone|عدّل|عدل\s|أضف|اضف|ابن\s|ابني|شغّل|شغل|نفّذ|نفذ|اختبر|ثبّت|ثبت|أصلح|اصلح|طوّر|طور|\b(?:push|commit|fix|build|run|install|test|edit|add|change)\b/i;
const REPO_WORDS = /(?:مستودع|ريبو|repo|repository|github|جيتهوب|جيت هب)/i;
export function repoFromRequest(text: string): string {
  const url = /github\.com\/([\w.-]+)\/([\w.-]+?)(?:\.git)?(?=$|[\s/?#"'`،,.؛:)\]])/i.exec(text);
  if (url) return `${url[1]}/${url[2]}`;
  if (!REPO_WORDS.test(text)) return "";
  for (const raw of text.split(/\s+/)) {
    const tok = raw.replace(/^[^\w]+|[^\w]+$/g, "");
    const m = /^([A-Za-z0-9_.-]+)\/([A-Za-z0-9_-]+)$/.exec(tok);
    if (m && !/^(?:src|app|lib|api|docs|public|components|athar|ai-system|scripts)$/i.test(m[1])) return `${m[1]}/${m[2]}`;
  }
  return "";
}
const isActionWork = (text: string): boolean => /(حلّ?ل|راجع|افحص|دقّ?ق|analy[sz]e|review|audit)/i.test(String(text || ""));   // a whole-repository study still goes to the computer

export function repoTaskNote(text: string, runId: string | undefined): string {
  const repo = repoFromRequest(String(text || ""));
  if (!repo) return "";
  const dir = `repos/${repo.replace("/", "-")}`;
  // The fastest path decides (owner 2026-12-24: «يختار المسار الأسرع بنفسه»). One named file to READ is one GitHub call; cloning the whole repository first cost ~3 minutes on the CPU Studio and the live
  // task ("read package.json, tell me the name") ended before the answer. Work that changes, runs or builds something still goes through the computer.
  const single = SINGLE_FILE.exec(String(text || ""));
  if (single && !WORKISH.test(String(text || "")) && !(runId && repoReady.has(runId))) {
    return `المطلوب قراءة ملف واحد: ${single[1]}. اقرأه مباشرة بنداء واحد github_read_file(repo="${repo}", path="${single[1]}") ثم أجب فورًا من محتواه. لا تستنسخ المستودع ولا تفحصه كله.`;
  }
  if (runId && repoReady.has(runId)) {
    return `المستودع ${repo} مستنسخ على حاسوبك في ${dir}. اقرأ ملفاته بـ computer_read(path="${dir}/<المسار>") أو computer_run(command="cat ${dir}/<المسار>")؛ computer_search يبحث عن نصّ داخل الملفات لا عن اسم ملف. لا تبحث عنه في الويب.`;
  }
  if (runId && cloneFailed.has(runId)) {
    return `تعذّر جلب المستودع ${repo} إلى حاسوبك. استعمل طريقًا آخر: github_list_files(repo="${repo}") للسرد، وgithub_read_file للقراءة، ولا تكرر الاستنساخ بالطريقة نفسها ولا تعتذر قبل تجربتها.`;
  }
  // listing or reading needs no clone: the fastest way is offered first and the model chooses (owner 2026-12-24 / 12-29: it tries and decides)
  if (!WORKISH.test(String(text || "")) && !isActionWork(text)) {
    return `للسرد والقراءة من ${repo}: github_list_files(repo="${repo}") ثم github_read_file (الأسرع). وللتعديل أو التشغيل أو الاختبار: computer_repo(url="https://github.com/${repo}") واقرأ من ${dir}/. إن فشلت طريقة فجرّب الأخرى. لا تبحث عنه في الويب.`;
  }
  return `المستودع ${repo} ليس على حاسوبك بعد. خطوتك الأولى: computer_repo(url="https://github.com/${repo}") ثم اقرأ ملفاته من ${dir}/. لا تبحث عنه في الويب ولا تستعمل computer_search قبل الاستنساخ.`;
}

export function isGithubRead(name: string): boolean {
  return GITHUB_READ.has(name);
}

export function computerFirstRedirect(name: string, args: Record<string, unknown>, tier: string | undefined, runId: string | undefined, hasComputer: boolean): string {
  if (tier !== "owner" || !hasComputer || !runId || cloneFailed.has(runId)) return "";      // the computer just failed to fetch it: never block the other way
  // ONE identifier inside ONE named repository is a lookup, not a repository read: live 2026-11-24 the owner asked for the Telegram bot
  // «@Slaselbot» inside «مستودعنا», the model's github_search_code was replaced by "call computer_repo", the clone never finished and the
  // task died without reaching the repository. Keeping this narrow (a short handle, not a phrase) means bulk reads still go to the computer.
  if (name === "github_search_code" && LOOKUP_QUERY.test(String(args.query || "").trim()) && REPO_SHAPE.test(String(args.repo || ""))) return "";
  if (GITHUB_FILE_READ.has(name) && repoReady.has(runId)) {
    return "[harness] Not executed: this repository is already on YOUR computer. Read the file with computer_read (path under the folder computer_repo reported) or find it with computer_search; GitHub API reads are not used for files you already have.";
  }
  if (!GITHUB_READ.has(name)) return "";
  const n = redirected.get(runId) || 0;
  if (n >= 2) return "";
  redirected.set(runId, n + 1);
  if (redirected.size > 500) for (const k of [...redirected.keys()].slice(0, 250)) redirected.delete(k);
  const repo = /^[\w.-]+\/[\w.-]+$/.test(String(args.repo || "")) ? String(args.repo) : "";
  const url = repo ? `https://github.com/${repo}` : "https://github.com/<owner>/<repo>";
  return `[harness] Not executed. Owner order: repository work runs on YOUR computer, not through GitHub API reads. Call computer_repo with url=${url} (ONE call, private repositories work), `
    + "then use computer_search to find things and computer_read to read files, computer_edit/computer_write to change them, computer_test to check, and computer_publish to send the change. "
    + "To decide WHICH project or bot the owner means, first search his own words (the key nouns of his request, in Arabic as he wrote them) over docs/ and AGENTS.md with computer_search (the repository's docs map names every bot and its files); never pick a folder just because it has a README.";
}
