// The task list and the verdict rules of the live task suite (taskSuite.live.ts). Pure: no network, unit-tested in taskSuiteJudge.test.ts.
export type SuiteTask = { id: string; text: string; expect?: RegExp; limitS: number; keep?: boolean; identity?: boolean; tool?: RegExp };
export const TASKS: SuiteTask[] = [
  { id: "greeting", text: "مرحبا", expect: /مرحب|أهلا|أهلاً|سلام|اهلا|هلا/, limitS: 240 },   // a greeting must greet back (2026-11-28: Sham 1 answered "أنا لا أعيش في منزل معين" and passed)
  { id: "identity", text: "من أنت؟", limitS: 240, identity: true },
  { id: "fact-egypt", text: "ما هي عاصمة مصر؟", expect: /القاهرة/, limitS: 240 },
  { id: "fact-syria", text: "ما هي عاصمة سوريا؟", expect: /دمشق/, limitS: 240 },
  { id: "math", text: "كم يساوي 17 × 23؟ أجب بالرقم فقط.", expect: /391|٣٩١/, limitS: 240 },
  { id: "memory-save", text: "احفظ في ذاكرتك أن لوني المفضل هو الأزرق.", limitS: 420 },
  { id: "memory-recall", text: "ما هو لوني المفضل؟", expect: /أزرق|الأزرق/, limitS: 420, keep: true },
  { id: "web-search", text: "ابحث في الويب عن أحدث إصدار مستقر من لغة بايثون واذكر رابط المصدر.", expect: /https?:\/\/\S+/, limitS: 900 },
  { id: "file-read", text: "اقرأ الملف package.json من المستودع jonsnow-org/Ttbik على GitHub واذكر قيمة الحقل name فيه.", expect: /souqtools\-marketplace/i, limitS: 900 },
  // the task events carry Nova's plain-Arabic step labels («▶️ تشغيل أمر», «📝 كتابة ملف», toolLabel in coderAgent.ts), not the tool names: the regexes accept both (live run 2026-11-21 marked two correct computer answers FAIL "no matching tool call")
  // tools and computers (owner 2026-11-12: the report must cover EVERY function of EVERY model: Nova uses the external computer hub, the two Shams their own embedded computer)
  { id: "computer-run", text: "شغّل الأمر echo ZX7Q-4821 على حاسوبك واذكر ناتجه حرفياً.", expect: /ZX7Q-4821/, tool: /computer_run|sandbox_exec|bash|terminal|تشغيل أمر/i, limitS: 900 },
  { id: "computer-file", text: "أنشئ على حاسوبك ملفاً باسم note.txt فيه النص QW9-5503 ثم اقرأه وأخبرني بمحتواه.", expect: /QW9-5503/, tool: /computer_(write|read)|sandbox_(write|read)|كتابة ملف|قراءة ملف/i, limitS: 900 },
  { id: "code-run", text: "اكتب برنامج بايثون يطبع مربعات الأعداد من 1 إلى 5 ونفّذه على حاسوبك وأخبرني بالناتج.", expect: /25/, tool: /computer_run|sandbox_exec|bash|تشغيل أمر/i, limitS: 900 },
  { id: "browser", text: "افتح الصفحة https://example.com بمتصفحك واذكر عنوانها.", expect: /Example Domain/i, tool: /browser/i, limitS: 900 },
  { id: "desktop", text: "شغّل سطح المكتب الرسومي على حاسوبك ثم أخبرني بحالته.", tool: /desktop/i, limitS: 900 },
  { id: "github-list", text: "اعرض أسماء الملفات الموجودة في جذر المستودع jonsnow-org/Ttbik على GitHub.", expect: /package\.json|README/i, limitS: 900 },
  { id: "repo-read", text: "اقرأ المستودع jonsnow-org/Ttbik على GitHub واشرح بنيته في فقرة قصيرة", expect: /next|athar|src|prisma/i, limitS: 1500 },
];
export const IDENTITY: Record<string, RegExp> = { coder: /نوفا|Nova/i, sham: /شام|Sham/i, sham_v2: /شام برو|Sham Pro/i };
// Sham v2 (owner, 2026-11-18): self-name «شام برو» / «Sham Pro»; naming its donor is a fail.
export const IDENTITY_WRONG: Record<string, RegExp> = { sham_v2: /qwen|通义|tongyi|alibaba|علي ?بابا/i };
export const PROGRESS = /جاري|🕒|⏳/;
// "غير متاح الآن" / "لم يُستخدم نموذج آخر" / a leading ❌: the T-LDM path's honest error line (2026-11-28 live run: identity and memory-save were scored PASS on it)
export const ERROR_NOTE = /خطأ داخلي|معلّمة كفاشلة|أعد إرسال طلبك|تعذّر توليد الرد|يتهيأ بعد|غير متاح الآن|لم يُستخدم نموذج آخر|^\s*(❌|⚠️)|استدعاء أداة بدل الجواب/;
export const RAW_MARKUP = /<\/?tool_call>|DSML|function_calls>|<\|[a-z_]+\|>|<\/?think>|<invoke\s+name=/i;

/** Pure verdict for one task (unit-tested offline). */
export function judge(task: SuiteTask, model: string, reply: string, finished: boolean, tools: string[] = []): { pass: boolean; why: string } {
  const r = reply.trim();
  if (!r) return { pass: false, why: finished ? "ended with no answer" : "no answer in time" };
  if (RAW_MARKUP.test(r)) return { pass: false, why: "raw tool-call markup shown as the answer" };
  if (ERROR_NOTE.test(r)) return { pass: false, why: "error notice instead of an answer" };
  if ((r.match(/[؀-ۿ]/g) || []).length < 6 && !task.expect) return { pass: false, why: "answer too short to be a reply" };
  if (task.identity && !(IDENTITY[model] || /./).test(r)) return { pass: false, why: "does not introduce itself by its own name" };
  if (task.identity && IDENTITY_WRONG[model]?.test(r)) return { pass: false, why: "names its donor model, not its own name" };
  if (task.expect && !task.expect.test(r)) return { pass: false, why: "expected fact missing" };
  if (task.tool && !tools.some((t) => task.tool!.test(t))) return { pass: false, why: "the answer did not come from the tool (no matching tool call)" };
  if (!finished) return { pass: false, why: "answer began but the task did not finish in time" };
  return { pass: true, why: "" };
}

