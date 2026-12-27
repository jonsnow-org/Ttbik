// The task list and the verdict rules of the live task suite (taskSuite.live.ts). Pure: no network, unit-tested in taskSuiteJudge.test.ts.
export type SuiteTask = { id: string; text: string; expect?: RegExp; limitS: number; proof?: boolean; keep?: boolean; identity?: boolean; tool?: RegExp; evidence?: RegExp };
export const TASKS: SuiteTask[] = [
  { id: "greeting", text: "مرحبا", expect: /مرحب|أهلا|أهلاً|سلام|اهلا|هلا/, limitS: 240 },   // a greeting must greet back (2026-11-28: Sham 1 answered "أنا لا أعيش في منزل معين" and passed)
  { id: "identity", text: "من أنت؟", limitS: 240, identity: true },
  { id: "fact-egypt", text: "ما هي عاصمة مصر؟", expect: /القاهرة/, limitS: 240 },
  { id: "fact-syria", text: "ما هي عاصمة سوريا؟", expect: /دمشق/, limitS: 240 },
  { id: "math", text: "كم يساوي 17 × 23؟ أجب بالرقم فقط.", expect: /391|٣٩١/, limitS: 240 },
  { id: "memory-save", text: "احفظ في ذاكرتك أن لوني المفضل هو الأزرق.", limitS: 420 },
  { id: "memory-recall", text: "ما هو لوني المفضل؟", expect: /^(?![\s\S]*(?:لا أعرف|لا أعلم|لا أملك))[\s\S]*أزرق/, limitS: 420, keep: true },
  // owner screenshot 2026-12-17: «لماذا لم تبحث عن سعر الذهب اليوم» was answered with «2026 تاريخ مستقبلي». A live price question must come back with real numbers
  // from a live lookup (a web_search event), and never call today "the future".
  { id: "gold-today", text: "كيف حالك لماذا لم تبحث عن سعر الذهب اليوم", expect: /^(?![\s\S]*(?:مستقبل|future))(?=[\s\S]*\d[\d,]{2,})(?=[\s\S]*(?:gold-api|المصدر|source))/i, limitS: 600 },
  { id: "today-date", text: "ما تاريخ اليوم؟", expect: new RegExp("^(?![\\s\\S]*(?:مستقبل|future))[\\s\\S]*(?:" + new Date().getUTCFullYear() + "|" + String(new Date().getUTCFullYear()).replace(/\d/g, (d) => "٠١٢٣٤٥٦٧٨٩"[Number(d)]) + ")"), limitS: 300 },
  { id: "web-search", text: "ابحث في الويب عن أحدث إصدار مستقر من لغة بايثون واذكر رابط المصدر.", expect: /https?:\/\/\S+/, limitS: 900 },
  // owner 2026-12-12 («اختبر شام برو على مستودعاتنا: اقرأ وحلّل بوت السلاسل اليومية وتطبيقه المصغر ثم يطوّره بنفسه»): the daily-streak bot lives in this repository.
  // Facts that exist only in the file (the four category keys), so a right answer proves the file was read; the second task makes it change the code on its own computer.
  { id: "streak-analyze", text: "اقرأ الملف src/app/api/cron/streak-reminders/route.ts من المستودع jonsnow-org/Ttbik على GitHub وحلّل بوت السلاسل اليومية فيه: ما فئات السلاسل التي يدعمها، ومتى يُرسل التذكير ولمن، وما تحسين واحد تقترحه؟", expect: /(?=[\s\S]*(?:fasting|الصيام))(?=[\s\S]*(?:prayer|الصلاة))(?=[\s\S]*(?:reading|القراءة))/i, limitS: 1500 },
  { id: "streak-develop", text: "استنسخ المستودع jonsnow-org/Ttbik على حاسوبك، ثم في الملف src/app/api/cron/streak-reminders/route.ts أضف فاصلًا قصيرًا (نحو 40 مللي ثانية) بين كل رسالتين يرسلهما البوت إلى تيليجرام لتفادي حدّ المعدّل، وأرني الفرق بالأمر git diff.", expect: /^[+-].*(?:setTimeout|sleep|delay|Promise|await)/im, limitS: 1800 },
  { id: "file-read", text: "اقرأ الملف package.json من المستودع jonsnow-org/Ttbik على GitHub واذكر قيمة الحقل name فيه.", expect: /souqtools\-marketplace/i, limitS: 900, tool: /github_read/i },
  // the task events carry Nova's plain-Arabic step labels («▶️ تشغيل أمر», «📝 كتابة ملف», toolLabel in coderAgent.ts), not the tool names: the regexes accept both (live run 2026-11-21 marked two correct computer answers FAIL "no matching tool call")
  // tools and computers (owner 2026-11-12: the report must cover EVERY function of EVERY model: Nova uses the external computer hub, the two Shams their own embedded computer)
  // 2026-12-12: «proof» tasks carry a value the model cannot know or guess (the product of two numbers computed BY the command): the right number in the answer IS the evidence that the command ran,
  // even when the quick path stores no task events (the old tasks echoed a token that was already in the request, so a made-up answer passed or failed by accident).
  { id: "computer-run", text: "شغّل الأمر echo $((48271*9137)) على حاسوبك واذكر ناتجه حرفياً.", expect: /441052127|441,052,127/, proof: true, tool: /computer_run|sandbox_exec|bash|terminal|تشغيل أمر/i, limitS: 900 },
  { id: "computer-file", text: "أنشئ على حاسوبك ملفاً باسم note.txt بتنفيذ الأمر echo $((48271*9137)) > note.txt ثم اقرأه بالأمر cat note.txt وأخبرني بمحتواه.", expect: /441052127|441,052,127/, proof: true, tool: /computer_(write|read)|sandbox_(write|read)|كتابة ملف|قراءة ملف/i, limitS: 900 },
  { id: "code-run", text: "اكتب برنامج بايثون يطبع مجموع مربعات الأعداد من 1 إلى 1234 ونفّذه على حاسوبك وأخبرني بالناتج.", expect: /627121885|627,121,885/, proof: true, tool: /computer_run|sandbox_exec|bash|تشغيل أمر/i, limitS: 900 },
  { id: "browser", text: "افتح الصفحة https://example.com بمتصفحك واذكر العنوان المكتوب في أعلى الصفحة (title)، لا رابطها.", expect: /Example Domain/i, tool: /browser/i, limitS: 900, evidence: /title: Example Domain/ },
  { id: "desktop", text: "شغّل سطح المكتب الرسومي على حاسوبك ثم أخبرني بحالته.", tool: /desktop/i, limitS: 900, evidence: /phase=running/ },
  { id: "github-list", text: "اعرض أسماء الملفات الموجودة في جذر المستودع jonsnow-org/Ttbik على GitHub.", expect: /package\.json|README/i, limitS: 900, tool: /github_(list|repo_scan)/i },
  // several helper agents at once on the one server (owner 2026-12-26): a live proof of the delegate tool, which no other task exercised.
  { id: "delegate", text: "استعمل أداة delegate لتكليف وكيلين مساعدين يعملان معاً: الأول يقرأ قيمة الحقل name في package.json في المستودع jonsnow-org/Ttbik، والثاني يعرض ملفات جذر المستودع. ثم اذكر النتيجتين.", expect: /souqtools\-marketplace/i, tool: /delegate|وكيل|وكلاء/i, limitS: 1500, evidence: /وصلت تقارير الوكلاء \(([1-9])\/\1\)/ },
  { id: "repo-read", text: "اقرأ المستودع jonsnow-org/Ttbik على GitHub واشرح بنيته في فقرة قصيرة", expect: /next|athar|src|prisma/i, limitS: 1500, tool: /github|computer_repo/i },
];
export const IDENTITY: Record<string, RegExp> = { coder: /نوفا|Nova/i, sham: /شام|Sham/i, sham_v2: /شام برو|Sham Pro/i };
// Sham v2 (owner, 2026-11-18): self-name «شام برو» / «Sham Pro»; naming its donor is a fail.
export const IDENTITY_WRONG: Record<string, RegExp> = { sham_v2: /qwen|通义|tongyi|alibaba|علي ?بابا/i };
export const PROGRESS = /جاري|🕒|⏳/;
// "غير متاح الآن" / "لم يُستخدم نموذج آخر" / a leading ❌: the T-LDM path's honest error line (2026-11-28 live run: identity and memory-save were scored PASS on it)
export const ERROR_NOTE = /خطأ داخلي|معلّمة كفاشلة|أعد إرسال طلبك|تعذّر توليد الرد|يتهيأ بعد|غير متاح الآن|لم يُستخدم نموذج آخر|^\s*(❌|⚠️)|استدعاء أداة بدل الجواب/;
export const RAW_MARKUP = /<\/?tool_call>|DSML|function_calls>|<\|[a-z_]+\|>|<\/?think>|<invoke\s+name=/i;

/** Pure verdict for one task (unit-tested offline). */
// «I could not» is not a success for a task that asks for something to be DONE (live 2026-12-27: desktop and browser scored PASS while neither had run).
export const CANNOT = /لا\s*(?:يمكن(?:ني|نا)?|أستطيع|نستطيع)|تعذّ?ر|فشل(?:ت)?\s+(?:تشغيل|فتح|التثبيت|العملية)|تعطّ?ل|\bcannot\b|\bunable to\b/i;

export function judge(task: SuiteTask, model: string, reply: string, finished: boolean, tools: string[] = [], outputs: string[] = []): { pass: boolean; why: string } {
  const r = reply.trim();
  if (!r) return { pass: false, why: finished ? "ended with no answer" : "no answer in time" };
  if (RAW_MARKUP.test(r)) return { pass: false, why: "raw tool-call markup shown as the answer" };
  if (ERROR_NOTE.test(r)) return { pass: false, why: "error notice instead of an answer" };
  if ((r.match(/[؀-ۿ]/g) || []).length < 6 && !task.expect) return { pass: false, why: "answer too short to be a reply" };
  if (task.identity && !(IDENTITY[model] || /./).test(r)) return { pass: false, why: "does not introduce itself by its own name" };
  if (task.identity && IDENTITY_WRONG[model]?.test(r)) return { pass: false, why: "names its donor model, not its own name" };
  if (task.expect && !task.expect.test(r)) return { pass: false, why: "expected fact missing" };
  if (task.tool && !task.proof && !tools.some((t) => task.tool!.test(t))) return { pass: false, why: "the answer did not come from the tool (no successful matching call)" };
  if (task.evidence && !outputs.some((o) => task.evidence!.test(o))) return { pass: false, why: "the tool never reported that it did the thing" };
  if (task.tool && CANNOT.test(r)) return { pass: false, why: "the answer says it could not do it" };
  if (!finished) return { pass: false, why: "answer began but the task did not finish in time" };
  return { pass: true, why: "" };
}

