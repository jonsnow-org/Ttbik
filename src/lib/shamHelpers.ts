// Sham's own copy of Nova's agent roles and preset helper jobs (coderAgents.ts: HELPERS, roles reader / tester, REPORT_RULES). Nova is retired; its multi-agent technique lives here.
// Why presets matter MORE for Sham: a 1.7B body writes vague helper instructions ("افحص المستودع"); with a preset it names a job and ONE argument, and the server writes the
// proven recipe, so the helper gets a precise instruction and cannot widen its own tools by what it writes. Roles:
//   - reader (default): reading tools only (SHAM_HELPER_TOOLS in shamAgent.ts);
//   - tester: reading tools + its own disposable sandbox (clone, run, wait, read, search). Never writes to GitHub or to Sham's permanent computer. At most ONE per call (the VM is the costly part).
// Every helper reports in the same four lines (JOB / DONE / NOT DONE / OUTPUT), so the parent combines reports instead of re-reading prose.
export type ShamHelperRole = "reader" | "tester";
export type ShamHelperTask = { title: string; task: string; role: ShamHelperRole; direct?: { tool: string; args: Record<string, unknown> } };

export const SHAM_TESTER_TOOLS: ReadonlySet<string> = new Set(["sandbox_clone", "sandbox_exec", "sandbox_wait", "sandbox_read_file", "sandbox_search"]);
export const shamHelperSteps = (role: ShamHelperRole): number => (role === "tester" ? 5 : 3);

const NEVER_INVENT = "اذكر فقط ما أظهرته نتيجة أداة؛ لا تسمِّ مستودعاً أو ملفاً أو إصداراً أو صفحة لم ترها. وإن لم تجد شيئاً فقل ذلك بوضوح.";
type Job = { title: string; role: ShamHelperRole; hint: string; make: (arg: string) => string };
export const SHAM_HELPER_JOBS: Record<string, Job> = {
  repo_reader: { title: "قارئ مستودع", role: "reader", hint: "owner/name [focus]", make: (a) => `ادرس المستودع ${a}: نفّذ github_repo_scan له، ثم اقرأ بـ github_read_files ملفين أو ثلاثة هي الأقرب للتركيز (أو نقاط الدخول). اكتب البنية والملفات الأساسية بمساراتها الدقيقة وكيف يُشغَّل وما يخص التركيز. ${NEVER_INVENT}` },
  code_finder: { title: "باحث كود", role: "reader", hint: "owner/name | symbol or phrase", make: (a) => `ابحث في الكود (الصيغة "owner/name | ما المطلوب"): ${a}. استعمل github_search_code ثم اقرأ الملفات حول النتائج بـ github_read_file، واكتب المسارات الدقيقة وأرقام الأسطر واقتباساً قصيراً لكل نتيجة وما يفعله الكود. ${NEVER_INVENT}` },
  web_researcher: { title: "باحث ويب", role: "reader", hint: "keywords", make: (a) => `ابحث في الويب عن: ${a}. نفّذ web_search باستعلامين مختلفين مركّزين، واقرأ أفضل صفحتين بـ fetch_page، واكتب الحقائق مع رابط كل منها. فضّل التوثيق والمقالات التقنية. ${NEVER_INVENT}` },
  page_reader: { title: "قارئ صفحة", role: "reader", hint: "url [question]", make: (a) => `اقرأ هذه الصفحة واستخرج المهم (الصيغة "url [سؤال]"): ${a}. استعمل fetch_page واكتب النقاط التي تجيب عن السؤال مع اقتباسات قصيرة. ${NEVER_INVENT}` },
  verifier: { title: "متحقق", role: "reader", hint: "claim | optional source", make: (a) => `تحقق من هذا الادعاء من مصادر حقيقية (الصيغة "ادعاء | مصدر أو مستودع اختياري"): ${a}. ابحث واقرأ ما يلزم ثم أعطِ حكماً: مؤكَّد أو غير مؤكَّد أو غير موجود، مع الدليل وأين رأيته. ${NEVER_INVENT}` },
  ci_doctor: { title: "طبيب CI", role: "reader", hint: "owner/name [branch]", make: (a) => `اعرف لماذا فشل CI في (الصيغة "owner/name [branch]"): ${a}. نفّذ github_ci له، ثم اقرأ الملف والأسطر التي يشير إليها السجل بـ github_read_file. اكتب: المهمة والخطوة الفاشلتين، الخطأ بنصه، الملف والسطر، وأصغر إصلاح. ${NEVER_INVENT}` },
  pr_reviewer: { title: "مراجع طلب دمج", role: "reader", hint: "owner/name #number", make: (a) => `راجع طلب الدمج (الصيغة "owner/name #number"): ${a}. نفّذ github_prs له، واقرأ أهم ملفين أو ثلاثة تغيّرت، واكتب: ماذا يغيّر، والمخاطر أو العيوب التي تستطيع الإشارة إليها (ملف وسطر)، وهل يبدو جاهزاً. ${NEVER_INVENT}` },
  runner: { title: "منفّذ أوامر", role: "tester", hint: "owner/name | commands", make: (a) => `شغّل أوامر في جهازك المؤقت الخاص (الصيغة "owner/name | الأوامر"): ${a}. انسخ المستودع بـ sandbox_clone، ثبّت ما تحتاجه الأوامر، شغّلها بـ sandbox_exec (وsandbox_wait للطويلة)، واكتب الأوامر بنصها وأهم أسطر ناتجها وPASS/FAIL. لا تستطيع الكتابة إلى GitHub. ${NEVER_INVENT}` },
};
export const SHAM_HELPER_IDS = Object.keys(SHAM_HELPER_JOBS);

/** {tasks:[{title, task, role?} | {helper, arg} | string]} or a single {task}: at most `max`, empty ones dropped, at most one tester. */
export function normalizeShamTasks(a: Record<string, unknown>, max = 3): ShamHelperTask[] {
  const raw: unknown[] = Array.isArray(a.tasks) ? a.tasks : a.task || a.helper ? [a] : [];
  const out: ShamHelperTask[] = [];
  let testers = 0;
  for (const x of raw) {
    const o = (typeof x === "string" ? { task: x } : x) as Record<string, unknown> | null;
    const job = SHAM_HELPER_JOBS[String(o?.helper || "").trim().toLowerCase()];
    let task = String(o?.task ?? o?.prompt ?? o?.instruction ?? "").trim().slice(0, 700);
    let role: ShamHelperRole = String(o?.role || "").toLowerCase() === "tester" ? "tester" : "reader";
    let title = String(o?.title || "").trim();
    if (job) {
      const arg = String(o?.arg ?? o?.task ?? "").trim().slice(0, 400);
      if (!arg) continue;
      task = job.make(arg);
      role = job.role;
      title = `${job.title}: ${arg}`;
    }
    // {name, action:"github_read_file", repo, path} — the body writes a job as a tool call (live 2026-12-27, twice refused, then the task timed out): run that tool as the job.
    let direct: ShamHelperTask["direct"];
    const action = String(o?.action || o?.tool || "").trim();
    if (!task && action) {
      const args = Object.fromEntries(Object.entries(o || {}).filter(([k]) => !["name", "title", "action", "tool", "role"].includes(k)));
      direct = { tool: action, args };
      task = `استعمل الأداة ${action} بهذه المدخلات ${JSON.stringify(args)} ثم اذكر ما أظهرته.`.slice(0, 700);
      title = title || String(o?.name || action);
    }
    if (!task) continue;
    if (role === "tester") { if (testers >= 1) role = "reader"; else testers++; }
    out.push({ title: (title || task).replace(/\s+/g, " ").slice(0, 70), task, role, ...(direct ? { direct } : {}) });
    if (out.length >= max) break;
  }
  return out;
}

/** The helper's instruction: its job, its role's limits and the four-line report shape. */
export function shamHelperPrompt(t: ShamHelperTask): string {
  return [
    `[مهمة وكيل] ${t.task}`,
    t.role === "tester" ? "دورك: مختبِر. تستعمل أدوات القراءة وجهازك المؤقت (sandbox_*) فقط؛ لا تكتب إلى GitHub ولا إلى الحاسوب الدائم." : "دورك: قارئ. تستعمل أدوات القراءة فقط.",
    "تقريرك عن مهمتك وحدها، بهذه الأسطر الأربعة بالضبط (التسميات كما هي):",
    "JOB: <المهمة في سطر قصير>",
    "DONE: <ما فعلته أو وجدته فعلاً: أسماء ومسارات وأرقام ومصادر؛ فقط ما أظهرته الأدوات>",
    "NOT DONE: <ما لم تستطع فعله أو لم تجده؛ اتركه فارغاً إن أُنجز كل شيء>",
    "OUTPUT: <أوامر أو ملفات أو روابط نتجت؛ أو none>",
  ].join("\n");
}
