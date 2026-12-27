// Offline test of the task suite's verdict rules (the live part runs only in task-suite-live.yml).
import { TASKS, judge } from "./live/taskSuiteRules";

const t = (id: string) => TASKS.find((x) => x.id === id)!;

describe("task suite verdicts", () => {
  it("passes a real answer with the expected fact", () => {
    expect(judge(t("fact-egypt"), "sham", "عاصمة مصر هي القاهرة.", true)).toEqual({ pass: true, why: "" });
  });
  it("fails the replies the owner saw from Sham v1 (2026-11-12)", () => {
    expect(judge(t("greeting"), "sham", "الت", true).pass).toBe(false);
    expect(judge(t("greeting"), "sham", "تعذّر توليد الرد الآن.", true).why).toMatch(/error notice/);
    expect(judge(t("fact-egypt"), "sham", "اليوم الأحد، 2026-11-11؟", true).why).toMatch(/expected fact/);
  });
  it("fails the T-LDM path's honest error line (live run 2026-11-28 scored identity and memory-save PASS on it)", () => {
    const line = "❌ مسار T-LDM لـNova 1 غير متاح الآن (الرأس أو الاستوديو). لم يُستخدم نموذج آخر بدلًا منه.";
    expect(judge(t("identity"), "coder", line, true).why).toMatch(/error notice/);
    expect(judge(t("memory-save"), "coder", line, true).pass).toBe(false);
  });
  it("Sham 1's 2026-11-28 false passes: a greeting that does not greet, and a warning notice as the answer", () => {
    expect(judge(t("greeting"), "sham", "أنا لا أعيش في منزل معين، ولكنني أعتقد أنني أشعر بالخجل من التوتر.", true).pass).toBe(false);
    expect(judge(t("greeting"), "sham", "أهلاً بك! كيف أساعدك؟", true).pass).toBe(true);
    expect(judge(t("memory-save"), "sham", "⚠️ ردّ شام استدعاء أداة بدل الجواب، ومسار شام القديم لا ينفّذ الأدوات.", true).pass).toBe(false);
  });
  it("fails raw tool-call markup shown as the answer (run 43106500355)", () => {
    expect(judge(t("repo-read"), "coder", '<｜DSML｜function_calls><｜DSML｜invoke name="web_search">', true).why).toMatch(/markup/);
    expect(judge(t("repo-read"), "sham", '<tool_call>{"name":"x"}</tool_call>', true).why).toMatch(/markup/);
  });
  it("checks each model's OWN name", () => {
    expect(judge(t("identity"), "sham_v2", "أنا مساعد ذكاء اصطناعي تطوعي واسمي مساعد الذكاء الاصطناعي", true).why).toMatch(/own name/);
    expect(judge(t("identity"), "sham_v2", "أنا شام برو، مساعد ذكاء اصطناعي.", true).pass).toBe(true);
    expect(judge(t("identity"), "sham_v2", "مرحباً، أنا Sham Pro مساعدك.", true).pass).toBe(true);
    expect(judge(t("identity"), "sham_v2", "أنا شام، مساعد ذكاء اصطناعي.", true).why).toMatch(/own name/);
    expect(judge(t("identity"), "sham_v2", "أنا شام برو، مبني على Qwen من Alibaba.", true).why).toMatch(/donor/);
    expect(judge(t("identity"), "coder", "أنا نوفا، مساعدك البرمجي.", true).pass).toBe(true);
  });
  it("no answer and unfinished tasks fail with the reason", () => {
    expect(judge(t("greeting"), "coder", "", true).why).toBe("ended with no answer");
    expect(judge(t("greeting"), "coder", "", false).why).toBe("no answer in time");
    expect(judge(t("repo-read"), "coder", "المستودع تطبيق Next.js فيه مجلد src وبوتات", false, ["github_repo_scan {}"]).why).toMatch(/did not finish/);
  });
  it("every task has a unique id and a time limit", () => {
    expect(new Set(TASKS.map((x) => x.id)).size).toBe(TASKS.length);
    expect(TASKS.every((x) => x.limitS >= 60)).toBe(true);
  });
  it("tool tasks pass only when the answer came through the matching tool", () => {
    const run = t("computer-run");
    expect(judge(run, "coder", "الناتج: 441052127", true, ["computer_run {\"command\":\"echo $((48271*9137))\"}"]).pass).toBe(true);
    expect(judge(run, "coder", "الناتج: 441052127", true, []).pass).toBe(true);       // «proof» task: the unguessable value IS the evidence, even when the quick path stored no events
    expect(judge(run, "coder", "الناتج: 441052000", true, []).why).toMatch(/expected fact missing/);   // a made-up number fails
    expect(judge(t("desktop"), "sham_v2", "حالته: يعمل", true, ["desktop {\"action\":\"start\"}"], ["phase=running"]).pass).toBe(true);
    expect(judge(t("browser"), "coder", "عنوانها Example Domain", true, ["browser {}"], ["title: Example Domain"]).pass).toBe(true);
    expect(TASKS.map((x) => x.id)).toEqual(expect.arrayContaining(["computer-run", "computer-file", "code-run", "browser", "desktop", "github-list"]));
  });
});

describe("the judge accepts Nova's Arabic step labels as tool calls (live run 2026-11-21)", () => {
  const run = (id: string) => TASKS.find((x) => x.id === id)!;
  it("computer-run / computer-file / code-run with the labels from toolLabel()", () => {
    expect(judge(run("computer-run"), "coder", "نتيجة الأمر: 441052127", true, ["▶️ تشغيل أمر — echo $((48271*9137))"]).pass).toBe(true);
    expect(judge(run("computer-file"), "coder", "المحتوى 441052127", true, ["📝 كتابة ملف — note.txt", "📖 قراءة ملف — note.txt"]).pass).toBe(true);
    expect(judge(run("code-run"), "coder", "الناتج 627121885", true, ["▶️ تشغيل أمر — python3 sq.py"]).pass).toBe(true);
    expect(judge(run("computer-run"), "coder", "الناتج 12345", true, []).pass).toBe(false);   // a wrong / invented value still fails
  });
});

describe("no superficial pass (2026-12-27)", () => {
  it("fails a desktop that never ran, and an answer that says it could not", () => {
    const d = t("desktop");
    expect(judge(d, "sham_v2", "السطح الرسومي ما زال قيد التثبيت الآن.", true, ["desktop {}"], ["phase=installing"]).pass).toBe(false);
    expect(judge(d, "sham_v2", "لا يمكن تشغيل سطح المكتب الآن، تعطلت العملية.", true, ["desktop {}"], ["phase=running"]).pass).toBe(false);
    expect(judge(d, "sham_v2", "السطح الرسومي يعمل الآن بشاشة صغيرة.", true, ["desktop {}"], ["phase=running · display=:90"]).pass).toBe(true);
  });
  it("fails a browser answer that came from elsewhere", () => {
    expect(judge(t("browser"), "sham_v2", "العنوان هو Example Domain كما ورد.", true, ["web_search {}"], ["Results"]).pass).toBe(false);
  });
});

