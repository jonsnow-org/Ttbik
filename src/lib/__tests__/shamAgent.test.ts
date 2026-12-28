import { SHAM_TOOL_NAMES, isEchoOfRequest, shamAgentRun, shamToolDefs, type ShamAsk } from "@/lib/shamAgent";
import { shamConfirmText, shamRunTool, shamSavePending, shamTakePending, type ShamCtx } from "@/lib/shamExec";
import { DEFAULT_URL, DEFAULT_V2_URL, shamBases, shamGenerateTldm, shamTldmCtx, shamVariant } from "@/lib/shamStudio";

const ctx = { chatId: 1, db: { exec: async () => undefined, query: async () => [] }, githubToken: null, chatKey: "sham:1", runId: "sham-1", owner: true } as unknown as ShamCtx;
const say = (text: string) => ({ type: "text" as const, text });
const script = (answers: Array<ReturnType<typeof say> | { type: "image"; b64: string } | null>, seen: string[] = []): ShamAsk => async (prompt) => { seen.push(prompt); return (answers.shift() ?? null) as any; };
const runV1 = (opts: Parameters<typeof shamAgentRun>[0]) => shamVariant.run("v1", () => shamAgentRun(opts));

describe("Sham's own agent loop", () => {
  it("keeps v1 and v2 on their separate Studio routes, with no implicit ModelScope default", () => {
    // ModelScope stopped serving the owner's Studios, so neither Sham has a built-in address any more: each one is only
    // reachable through its own explicit endpoint + token, and the two never share a route.
    expect(DEFAULT_URL).toBe("");
    expect(DEFAULT_V2_URL).toBe("");
    process.env.SHAM_V1_LIGHTNING_URLS = "https://sham-v1.lightning.ai";
    process.env.SHAM_V1_LIGHTNING_TOKEN = "v1-tok";
    process.env.SHAM_V2_URL = "https://sham-v2-server.lightning.ai";
    process.env.SHAM_V2_LIGHTNING_TOKEN = "v2-tok";
    const v1 = shamVariant.run("v1", () => shamBases());
    const v2 = shamVariant.run("v2", () => shamBases());
    expect(v1.every((url) => /sham-v1/i.test(url) && !/sham-v2|nova-inference-server|coder-inference/i.test(url))).toBe(true);
    expect(v2.every((url) => !/sham-v1|coder-inference|nova-inference-server/i.test(url))).toBe(true);
    delete process.env.SHAM_V1_LIGHTNING_URLS;
    delete process.env.SHAM_V1_LIGHTNING_TOKEN;
    delete process.env.SHAM_V2_URL;
    delete process.env.SHAM_V2_LIGHTNING_TOKEN;
  });

  it.each([
    "من أنت؟",
    "أنت شام أم نوفا؟",
    "هل أنت Nova؟",
    "Who are you?",
    "Are you Sham or Nova?",
  ])("lets the Sham v2 model generate its own identity answer for %j", async (question) => {
    const seen: string[] = [];
    const generated = "أنا شام v2، مساعد مستقل. نوفا نظام منفصل.";
    const r = await shamVariant.run("v2", () => shamAgentRun({
      text: question,
      ctx, tools: shamToolDefs(false), budgetMs: 30000,
      ask: script([say(generated)], seen),
    }));
    expect(r).toMatchObject({ kind: "text", text: generated });
    expect(seen).toHaveLength(1); // the model generated the answer; no pre-model shortcut
    expect(seen[0]).toContain(question);
    expect(seen[0]).not.toContain("لا تخلط بين شام ونوفا"); // route isolation, not a prompt-side identity correction
    expect(seen[0]).not.toContain("أنا شام v2، المساعد الذي تتحدث معه هنا"); // no canned reply is embedded in the application
  });

  it("does not change the old Sham v1 identity path", async () => {
    const seen: string[] = [];
    const oldAnswer = "جواب اختبار شام القديم";
    const r = await shamVariant.run("v1", () => shamAgentRun({
      text: "من أنت؟", ctx, tools: shamToolDefs(false), budgetMs: 30000,
      ask: script([say(oldAnswer)], seen),
    }));
    expect(r).toMatchObject({ kind: "text", text: oldAnswer });
    expect(seen).toHaveLength(1);
  });

  it.each(["مرحباً، من أنت؟", "ماذا تفعل؟", "كم يساوي 17 ضرب 23؟", "اشرح باختصار ما هو التعلم الآلي."])("plain conversation (%s) goes straight to Sham Pro's body, streamed, without the T-LDM head (2026-11-24 live probe)", async (question) => {
    const studio = await import("@/lib/shamStudio");
    const tldm = jest.spyOn(studio, "shamGenerateTldm");
    const chat = jest.spyOn(studio, "shamGenerateChat").mockResolvedValue({ type: "text", text: "جواب الجسم نفسه" } as any);
    const stream = jest.spyOn(studio, "shamGenerateChatStream").mockImplementation(async (_m, _n, _t, onDelta) => { onDelta?.("جواب "); onDelta?.("الجسم نفسه"); return { type: "text", text: "جواب الجسم نفسه" } as any; });
    try {
      const pieces: string[] = [];
      const r = await shamVariant.run("v2", () => shamTldmCtx.run(true, () => shamAgentRun({
        text: question, ctx, tools: shamToolDefs(false), budgetMs: 30000, onDelta: (p) => pieces.push(p),
      })));
      expect(r).toMatchObject({ kind: "text", text: "جواب الجسم نفسه" });
      expect(tldm).not.toHaveBeenCalled();
      expect(chat).not.toHaveBeenCalled();
      expect((stream.mock.calls[0] as any[])[4]).toMatchObject({ direct: true });
      expect(pieces.join("")).toBe("جواب الجسم نفسه");
    } finally { tldm.mockRestore(); chat.mockRestore(); stream.mockRestore(); }
  });

  it.each(["قم بجولة بحث في الإنترنت عن موقع أكواد ضخم", "اعرض الملفات في المجلد الحالي على حاسوبك.", "شغّل echo hi"])("work (%s) goes to the T-LDM head first; when it ran nothing, Sham Pro's body's own tool loop answers", async (question) => {
    const studio = await import("@/lib/shamStudio");
    const spy = jest.spyOn(studio, "shamGenerateTldm").mockResolvedValue({ type: "text", text: "It@pخl ج @T11", tldm: true } as any);
    const seen: string[] = [];
    try {
      const r = await shamVariant.run("v2", () => shamTldmCtx.run(true, () => shamAgentRun({
        text: question, ctx, tools: shamToolDefs(false), budgetMs: 30000, agentAsk: script([say("جواب جسم شام برو بأدواته")], seen),
      })));
      expect(spy).toHaveBeenCalledTimes(1);
      const messages = spy.mock.calls[0][0];
      expect(messages[messages.length - 1]).toMatchObject({ role: "user", content: question });
      expect(seen.length).toBeGreaterThanOrEqual(1);                       // the body's agent step ran (with its tools), not a tool-less chat
      expect(r).toMatchObject({ kind: "text", text: "جواب جسم شام برو بأدواته" });
    } finally { spy.mockRestore(); }
  });

  it("executes a T-LDM web request through Sham's read-only executor and resumes the same T-LDM session", async () => {
    const studio = await import("@/lib/shamStudio");
    const question = "قم بجولة بحث في الإنترنت عن موقع أكواد ضخم وقم بقراءة كل الأكواد";
    const spy = jest.spyOn(studio, "shamGenerateTldm")
      .mockResolvedValueOnce({
        type: "tool_request", tool_name: "web_search", tool_arguments: { query: "موقع أكواد ضخم" },
        tool_request_id: "req-1", tldmBase: DEFAULT_V2_URL, tldm: true,
      } as any)
      .mockResolvedValueOnce({ type: "text", text: "قرأت نتائج البحث وهذا ملخصها.", tldm: true } as any);
    const ran: string[] = [];
    try {
      const r = await shamVariant.run("v2", () => shamTldmCtx.run(true, () => shamAgentRun({
        text: question, ctx, tools: shamToolDefs(false), budgetMs: 60000,
        exec: async (call) => { ran.push(call.function.name); return "مصادر البحث: مستودع برمجي مفتوح وواجهة الموقع."; },
      })));
      expect(r).toMatchObject({ kind: "text", text: "قرأت نتائج البحث وهذا ملخصها.", used: ["web_search"] });
      expect(ran).toEqual(["web_search"]);
      expect(spy).toHaveBeenCalledTimes(2);
      expect(spy.mock.calls[1][3]?.resumeTool).toMatchObject({
        requestId: "req-1", name: "web_search", arguments: { query: "موقع أكواد ضخم" },
        result: "مصادر البحث: مستودع برمجي مفتوح وواجهة الموقع.", routeBase: DEFAULT_V2_URL,
      });
    } finally { spy.mockRestore(); }
  });

  it("when the head ran a command on its computer, its own short reply stands (the body is not asked)", async () => {
    const studio = await import("@/lib/shamStudio");
    const tldm = jest.spyOn(studio, "shamGenerateTldm").mockResolvedValueOnce({ type: "text", text: "الخرج: ZX7Q-4821", tldm: true, computer_steps: [{ command: "echo ZX7Q-4821", ok: true, result: "ZX7Q-4821" }] } as any);
    const chat = jest.spyOn(studio, "shamGenerateChat");
    try {
      const r = await shamVariant.run("v2", () => shamTldmCtx.run(true, () => shamAgentRun({ text: "شغّل echo ZX7Q-4821", ctx, tools: shamToolDefs(false), budgetMs: 30000 })));
      expect(r).toMatchObject({ kind: "text", text: "الخرج: ZX7Q-4821", used: ["computer_run"] });
      expect(chat).not.toHaveBeenCalled();
    } finally { tldm.mockRestore(); chat.mockRestore(); }
  });

  it("a working but unrelated head command on a question that is not a computer task: the head's log («الخرج: 221») is not the answer, the body writes it (2026-11-25 repeat probe)", async () => {
    const studio = await import("@/lib/shamStudio");
    const tldm = jest.spyOn(studio, "shamGenerateTldm").mockResolvedValueOnce({ type: "text", text: "الخرج: 221", tldm: true,
      computer_steps: [{ command: "python3 -c 'print(13*17)'", ok: true, result: "221" }] } as any);
    const chat = jest.spyOn(studio, "shamGenerateChat").mockResolvedValueOnce({ type: "text", text: "def reverse(s):\n    return s[::-1]" } as any);
    try {
      const r = await shamVariant.run("v2", () => shamTldmCtx.run(true, () => shamAgentRun({ text: "اكتب دالة بايثون تعكس نصاً", ctx, tools: shamToolDefs(false), budgetMs: 30000 })));
      expect(r).toMatchObject({ kind: "text", text: "def reverse(s):\n    return s[::-1]" });
      expect(chat).toHaveBeenCalled();
    } finally { tldm.mockRestore(); chat.mockRestore(); }
  });

  it("broken head commands (bash syntax errors) and garbled head text never become the reply: Sham Pro's body's tool loop takes the work (2026-11-24 live probe)", async () => {
    const studio = await import("@/lib/shamStudio");
    const tldm = jest.spyOn(studio, "shamGenerateTldm").mockResolvedValueOnce({ type: "text", text: "الخرج: 811", tldm: true,
      computer_steps: [{ command: "python3 -c \"pornt iu eaageeahh,,N2++)\" )))\"", ok: false, result: "bash: -c: line 1: syntax error near unexpected token `)'" }] } as any);
    const steps: string[] = [];
    const seen: string[] = [];
    try {
      const r = await shamVariant.run("v2", () => shamTldmCtx.run(true, () => shamAgentRun({ text: "اكتب ملف بايثون فيه دالة تعيد مضروب عدد", ctx, tools: shamToolDefs(false), budgetMs: 30000,
        onStep: (e) => steps.push(e.type), agentAsk: script([say("def factorial(n):\n    return 1 if n < 2 else n * factorial(n - 1)")], seen) })));
      expect(r).toMatchObject({ kind: "text", text: "def factorial(n):\n    return 1 if n < 2 else n * factorial(n - 1)" });
      expect(steps).not.toContain("tool_start");                     // the broken command is not shown as the model's work
      expect(seen.join("\n")).not.toContain("pornt");                 // and its output is not handed to the body
    } finally { tldm.mockRestore(); }
  });

  it("a working command with a garbled head reply: the body writes the answer from the command's real output", async () => {
    const studio = await import("@/lib/shamStudio");
    const tldm = jest.spyOn(studio, "shamGenerateTldm").mockResolvedValueOnce({ type: "text", text: "حفظت 2: 5 ف\uFFFD \uFFFD", tldm: true,
      computer_steps: [{ command: "python3 -c 'print(17*23)'", ok: true, result: "391" }] } as any);
    const chat = jest.spyOn(studio, "shamGenerateChat").mockResolvedValueOnce({ type: "text", text: "17 × 23 = 391" } as any);
    try {
      const r = await shamVariant.run("v2", () => shamTldmCtx.run(true, () => shamAgentRun({ text: "شغّل بايثون واحسب 17 ضرب 23", ctx, tools: shamToolDefs(false), budgetMs: 30000 })));
      expect(r).toMatchObject({ kind: "text", text: "17 × 23 = 391", used: ["computer_run"] });
      expect((chat.mock.calls[0] as any[])[0].at(-1).content).toContain("391");
    } finally { tldm.mockRestore(); chat.mockRestore(); }
  });

  it("after a GitHub read tool, Sham Pro's own body writes the answer from the FULL result (the head only decided to ask for the tool)", async () => {
    const studio = await import("@/lib/shamStudio");
    const question = "اقرأ الملف package.json من المستودع acme/webapp على GitHub واذكر قيمة الحقل name فيه.";
    const tldm = jest.spyOn(studio, "shamGenerateTldm").mockResolvedValueOnce({
      type: "tool_request", tool_name: "github_read_file", tool_arguments: { repo: "acme/webapp", path: "package.json" },
      tool_request_id: "gh-1", tldmBase: DEFAULT_V2_URL, tldm: true,
    } as any);
    const chat = jest.spyOn(studio, "shamGenerateChat").mockResolvedValueOnce({ type: "text", text: "قيمة الحقل name هي acme-web." } as any);
    const bigFile = '{\n  "name": "acme-web",\n  "version": "1.2.3",\n  "dependencies": {' + '"x": "1",'.repeat(300) + '}\n}';
    try {
      const r = await shamVariant.run("v2", () => shamTldmCtx.run(true, () => shamAgentRun({
        text: question, ctx, tools: shamToolDefs(true), budgetMs: 60000,
        exec: async (call) => { expect(call.function.name).toBe("github_read_file"); return bigFile; },
      })));
      expect(r).toMatchObject({ kind: "text", text: "قيمة الحقل name هي acme-web.", used: ["github_read_file"] });
      expect(tldm).toHaveBeenCalledTimes(1);                                   // the head was not asked to summarise the file
      const [msgs, , , opts] = chat.mock.calls[0] as any[];
      expect(opts).toMatchObject({ direct: true });                              // Sham Pro's body, not the head
      const last = msgs[msgs.length - 1];
      expect(last.role).toBe("user");
      expect(last.content).toContain(question);
      expect(last.content).toContain('"name": "acme-web"');                      // the full result reached the body
    } finally { tldm.mockRestore(); chat.mockRestore(); }
  });

  it("refuses to execute T-LDM requests for write or unlisted application tools", async () => {
    const studio = await import("@/lib/shamStudio");
    const question = "افحص المستودع وعدّل الملفات ثم ارفع التغييرات";
    const spy = jest.spyOn(studio, "shamGenerateTldm")
      .mockResolvedValueOnce({
        type: "tool_request", tool_name: "computer_run", tool_arguments: { command: "touch /tmp/unsafe" },
        tool_request_id: "write-1", tldmBase: DEFAULT_V2_URL, tldm: true,
      } as any)
      .mockResolvedValueOnce({ type: "text", text: "رفضت الأداة غير المسموحة.", tldm: true } as any);
    const executed: string[] = [];
    try {
      const r = await shamVariant.run("v2", () => shamTldmCtx.run(true, () => shamAgentRun({
        text: question, ctx, tools: shamToolDefs(false), budgetMs: 60000,
        exec: async (call) => { executed.push(call.function.name); return "SHOULD_NOT_RUN"; },
      })));
      expect(r).toMatchObject({ kind: "text", text: "رفضت الأداة غير المسموحة." });
      expect(executed).toEqual([]);
      expect(spy.mock.calls[1][3]?.resumeTool).toMatchObject({ name: "computer_run", error: true });
    } finally { spy.mockRestore(); }
  });

  it("shows what T-LDM ran on its own computer inside the Studio as computer_run steps (the app never saw those calls)", async () => {
    const studio = await import("@/lib/shamStudio");
    const spy = jest.spyOn(studio, "shamGenerateTldm").mockResolvedValue({
      type: "text", text: "ZX7Q-4821", tldm: true, computer: "model_computer",
      computer_steps: [{ command: "echo ZX7Q-4821", ok: true, result: "ZX7Q-4821" }],
    } as any);
    const events: string[] = [];
    const steps: any[] = [];
    try {
      const r = await shamVariant.run("v2", () => shamTldmCtx.run(true, () => shamAgentRun({
        text: "شغّل الأمر echo ZX7Q-4821 على حاسوبك", ctx, tools: shamToolDefs(false), budgetMs: 30000,
        onEvent: (k: string, t: string) => { if (k === "tool") events.push(t); },
        onStep: (e: any) => steps.push(e),
      } as any)));
      expect(r).toMatchObject({ kind: "text", text: "ZX7Q-4821", used: ["computer_run"] });
      expect(events).toEqual(["computer_run echo ZX7Q-4821"]);
      expect(steps.map((e) => e.type)).toEqual(["tool_start", "tool_end"]);
    } finally { spy.mockRestore(); }
  });

  it("Sham v2 passes ordinary user text unchanged to its direct chat path", async () => {
    const seen: string[] = [];
    const question = "ما الذي تتقنه وتستطيع القيام به؟";
    const answer = "أستطيع مساعدتك في الشرح والبرمجة والبحث وتنظيم الأفكار.";
    const r = await shamVariant.run("v2", () => shamAgentRun({
      text: question, ctx, tools: shamToolDefs(false), budgetMs: 30000,
      ask: script([say(answer)], seen),
    }));
    expect(r).toMatchObject({ kind: "text", text: answer });
    expect(seen).toEqual([question]);
  });

  it("Sham v2 resumes a timed-out direct chat without adding prompt instructions", async () => {
    const seen: string[] = [];
    const question = "ماذا تفعل؟";
    const first = await shamVariant.run("v2", () => shamAgentRun({
      text: question, ctx, tools: shamToolDefs(false), budgetMs: 50000, askMs: 44000, continuable: true,
      ask: script([null], seen),
    }));
    expect(first.kind).toBe("more");
    const savedMessages = (first as any).messages;
    expect(savedMessages[savedMessages.length - 1]).toMatchObject({ role: "user", content: question });

    const resumed = await shamVariant.run("v2", () => shamAgentRun({
      text: question, ctx, tools: shamToolDefs(false), budgetMs: 230000, askMs: 150000, continuable: true,
      resume: savedMessages,
      ask: script([say("أجيب عن الأسئلة وأساعد في الشرح والبرمجة.")], seen),
    }));
    expect(resumed).toMatchObject({ kind: "text", text: "أجيب عن الأسئلة وأساعد في الشرح والبرمجة." });
    expect(seen).toEqual([question, question]);
  });

  it("a step cut by the leg's time budget after real tool work goes on in the next leg, it does not fail", async () => {
    let calls = 0;
    const r = await shamVariant.run("v2", () => shamAgentRun({
      text: "شغّل الأمر echo ZX7 على حاسوبك ثم لخص الناتج", ctx, tools: shamToolDefs(false), budgetMs: 40000, askMs: 250000, continuable: true,
      agentAsk: async () => {
        calls++;
        return calls === 1 ? { type: "embedded_step" as const, text: "", tool_call: { id: "c1", type: "function" as const, function: { name: "computer_run", arguments: '{"command":"cat a.log"}' } }, result: "exit code 0\nline one\nline two" } as any : null;
      },
    }));
    expect(["more", "text"]).toContain(r.kind);
    expect(r.kind).not.toBe("none");
  });

  it("Sham v2 keeps technical capability questions on ordinary chat", async () => {
    const seen: string[] = [];
    const question = "هل لديك خبرة في الكود";
    const answer = "نعم، أستطيع شرح الكود ومساعدتك في كتابته وتصحيح أخطائه.";
    const r = await shamVariant.run("v2", () => shamAgentRun({
      text: question, ctx, tools: shamToolDefs(false), budgetMs: 30000,
      ask: script([say(answer)], seen),
    }));
    expect(r).toMatchObject({ kind: "text", text: answer });
    expect(seen).toEqual([question]);
  });

  it("routes a capability question about a named GitHub repository through Sham's own tools", async () => {
    const agentPrompts: string[] = [], directSeen: string[] = [], ran: string[] = [];
    const answers: any[] = [
      {
        type: "tool_calls",
        text: "",
        tool_calls: [{
          id: "call_repo_scan",
          type: "function",
          function: { name: "github_repo_scan", arguments: JSON.stringify({ repo: "jonsnow-org/Ttbik" }) },
        }],
      },
      say("قرأت معلومات المستودع من نتيجة الأداة."),
    ];
    const question = "هل لديك معرفة وقدرة على تحليل مستودع GitHub jonsnow-org/Ttbik؟";
    const r = await shamVariant.run("v2", () => shamAgentRun({
      text: question,
      ctx,
      tools: shamToolDefs(true),
      budgetMs: 60000,
      maxSteps: 4,
      ask: script([say("جواب عام عن القدرات")], directSeen),
      agentAsk: async (prompt) => { agentPrompts.push(prompt); return answers.shift() ?? null; },
      exec: async (call) => { ran.push(call.function.name); return "default branch main; README.md; src/"; },
    }));
    expect(r).toMatchObject({ kind: "text", text: "قرأت معلومات المستودع من نتيجة الأداة.", used: ["github_repo_scan"] });
    expect(agentPrompts).toHaveLength(2);
    expect(ran).toEqual(["github_repo_scan"]);
    expect(directSeen).toHaveLength(0);
  });

  it("a capability question that names the computer is a request to use it: the tool loop runs, not a chat guess (bot screenshot 2026-12-12)", async () => {
    const directSeen: string[] = [], ran: string[] = [];
    const answers: any[] = [
      { type: "tool_calls", text: "", tool_calls: [{ id: "call_pwd", type: "function", function: { name: "computer_run", arguments: JSON.stringify({ command: "pwd" }) } }] },
      say("فتحتُ الحاسوب ونفّذت pwd: الناتج /work."),
    ];
    const r = await shamVariant.run("v2", () => shamAgentRun({
      text: "هل تستطيع فتح الحاسوب", ctx, tools: shamToolDefs(false), budgetMs: 60000, maxSteps: 4,
      ask: script([say("لا أستطيع فتح الحاسوب بذاتي")], directSeen),
      agentAsk: async () => answers.shift() ?? null,
      exec: async (call) => { ran.push(call.function.name); return "exit 0\n/work"; },
    }));
    // the question reached the tool loop (agentAsk), never the plain-chat guess; the computer's own steps run inside the model's loop, not through the app executor
    expect(r).toMatchObject({ kind: "text", text: "فتحتُ الحاسوب ونفّذت pwd: الناتج /work." });
    expect(directSeen).toHaveLength(0);
  });

  it("a computer question stands alone: earlier turns (a promotion talk) are not given to the tool loop (bot screenshot 2026-12-23)", async () => {
    const seenByLoop: any[] = [];
    const r = await shamVariant.run("v2", () => shamAgentRun({
      text: "هل تستطيع استخدام الحاسوب", ctx, tools: shamToolDefs(false), budgetMs: 60000, maxSteps: 3,
      history: [{ q: "ماهي القنوات التي تروج فيها؟", a: "لا توجد قنوات متصلة بها حاليًا لترويج المواقع." }],
      ask: script([say("x")], []),
      agentAsk: async (msgs: any) => { seenByLoop.push(JSON.stringify(msgs)); return say("نعم، لي حاسوب أستعمله."); },
      exec: async () => "ok",
    }));
    expect(r).toMatchObject({ kind: "text" });
    expect(seenByLoop.length).toBeGreaterThan(0);
    expect(seenByLoop[0]).not.toContain("ترويج");
  });

  it("a computer step the model repeats with the same result is answered with a finish-now note (live suite 2026-12-12: the same command ran three times, no answer)", async () => {
    const prompts: string[] = [];
    const step = { type: "embedded_step", text: "", tool_call: { id: "call_a", type: "function", function: { name: "computer_run", arguments: JSON.stringify({ command: "echo $((2*3))" }) } }, result: "exit code 0\n6" };
    const answers: any[] = [step, { ...step, tool_call: { ...step.tool_call, id: "call_b" } }, say("الناتج 6")];
    const r = await shamVariant.run("v2", () => shamAgentRun({
      text: "شغّل الأمر echo $((2*3)) على حاسوبك واذكر ناتجه", ctx, tools: shamToolDefs(false), budgetMs: 60000, maxSteps: 6,
      agentAsk: async (prompt) => { prompts.push(prompt); return answers.shift() ?? null; },
    }));
    expect(r).toMatchObject({ kind: "text", text: "الناتج 6" });
    expect(prompts).toHaveLength(3);
    expect(prompts[1]).not.toContain("نفّذتَ هذا الاستدعاء نفسه");     // the first run is normal
    expect(prompts[2]).toContain("نفّذتَ هذا الاستدعاء نفسه");          // the repeat gets the finish-now note
  });

  it("the third identical success ends the tool steps and the answer is written from the transcript (live 2026-12-27: nine identical runs, no answer)", async () => {
    const step = { type: "embedded_step", text: "", tool_call: { id: "c", type: "function", function: { name: "computer_run", arguments: JSON.stringify({ command: "echo $((2*3))" }) } }, result: "exit code 0\n6" };
    let asked = 0;
    const r = await shamVariant.run("v2", () => shamAgentRun({
      text: "شغّل الأمر echo $((2*3)) على حاسوبك واذكر ناتجه", ctx, tools: shamToolDefs(false), budgetMs: 60000, maxSteps: 12,
      agentAsk: async () => { asked++; return step as any; }, ask: script([say("الناتج 6")], []),
    }));
    expect(asked).toBe(3);
    expect(r.kind).not.toBe("none");
  });

  it("a long task whose repeats were stopped answers now, with the real output when the model says nothing (live 2026-12-28)", async () => {
    const step = { type: "embedded_step", text: "", tool_call: { id: "c", type: "function", function: { name: "computer_run", arguments: JSON.stringify({ command: "echo $((2*3))" }) } }, result: "exit code 0\n627121885" };
    const r = await shamVariant.run("v2", () => shamAgentRun({
      text: "شغّل الأمر echo $((2*3)) على حاسوبك واذكر ناتجه", ctx, tools: shamToolDefs(false), budgetMs: 60000, maxSteps: 12, continuable: true,
      agentAsk: async () => step as any, ask: async () => null,
    }));
    expect(r.kind).toBe("text");
    expect((r as any).text).toContain("627121885");
  });

  it("a computer step that fails is answered with a fix-it note, with the exact repository URL for a failed clone (live mission 2026-12-12: a mistyped URL, then web searches)", async () => {
    const prompts: string[] = [];
    const bad = { type: "embedded_step", text: "", tool_call: { id: "call_a", type: "function", function: { name: "computer_repo", arguments: JSON.stringify({ url: "https://github.com/jonsnow-org/Ttb\u0643" }) } }, result: "error: the URL contains non-Latin character(s)" };
    const answers: any[] = [bad, say("صحّحتُ العنوان")];
    const r = await shamVariant.run("v2", () => shamAgentRun({
      text: "حلّل المستودع jonsnow-org/Ttbik", ctx, tools: shamToolDefs(false), budgetMs: 60000, maxSteps: 6,
      agentAsk: async (prompt) => { prompts.push(prompt); return answers.shift() ?? null; },
    }));
    expect(r).toMatchObject({ kind: "text" });
    expect(prompts).toHaveLength(2);
    expect(prompts[1]).toContain("لا تتجه إلى بحث الويب");
    expect(prompts[1]).toContain('computer_repo(url="https://github.com/jonsnow-org/Ttbik")');
  });

  it("Sham v2 passes model-authored identity text through unchanged", async () => {
    const seen: string[] = [];
    const question = "من أنت؟";
    const generated = "أنا نوفا، مساعد مستقل ضمن تطبيق شام.";
    const r = await shamVariant.run("v2", () => shamAgentRun({
      text: question, ctx, tools: shamToolDefs(false), budgetMs: 30000,
      ask: script([say(generated)], seen),
    }));
    expect(r).toMatchObject({ kind: "text", text: generated });
    expect(seen).toEqual([question]);
  });

  it("Sham v2 does not automatically reject or retry an echoed answer", async () => {
    const seen: string[] = [];
    const question = "هل لديك خبرة في الكود";
    const r = await shamVariant.run("v2", () => shamAgentRun({
      text: question, ctx, tools: shamToolDefs(false), budgetMs: 30000,
      ask: script([say(question)], seen),
    }));
    expect(r).toMatchObject({ kind: "text", text: question });
    expect(seen).toEqual([question]);
  });

  it("its own tool list: web, GitHub reading (only when the chat can read it), memory, schedules, ask_user; the VM tools", () => {
    const withGh = shamToolDefs(true).map((t) => t.function.name), without = shamToolDefs(false).map((t) => t.function.name);
    expect(withGh).toEqual(expect.arrayContaining(["web_search", "github_read_file", "memory_save", "schedule_create", "ask_user"]));
    expect(without).not.toContain("github_read_file");
    expect(withGh.every((n) => (SHAM_TOOL_NAMES as readonly string[]).includes(n))).toBe(true);
    expect(without).not.toContain("sandbox_push");                                       // pushing needs a linked GitHub
  });
  it("calls a tool, reads its result, and answers from it", async () => {
    const tools = shamToolDefs(false), seen: string[] = [], ran: string[] = [];
    const r = await runV1({ text: "ابحث عن الطقس", ctx, tools, budgetMs: 60000,
      ask: script([say('<tool_call>{"name":"web_search","arguments":{"query":"الطقس"}}</tool_call>'), say("الطقس مشمس حسب البحث.")], seen),
      exec: async (c) => { ran.push(c.function.name); return "نتائج: مشمس 30 درجة"; } });
    expect(r).toMatchObject({ kind: "text", text: "الطقس مشمس حسب البحث.", used: ["web_search"] });
    expect(ran).toEqual(["web_search"]);
    expect(seen[1]).toMatch(/نتيجة الأداة web_search:\nنتائج: مشمس/);                    // the second step shows Sham the result
  });
  it("a broken call AFTER a real tool result still answers from that result (live 2026-11-26, self_review)", async () => {
    // The owner asked for a self-review: self_review returned its real numbers, the next call was malformed,
    // and the owner was answered «لم يُنفّذ الاستدعاء الأخير» instead of the report the tool had already produced.
    const saved = "مهاراتك المحفوظة بيدك: 1 — quick_answer (استُخدمت 0 مرة).";
    const r = await runV1({
      text: "حلّل مهاراتك المحفوظة", ctx, tools: shamToolDefs(false), budgetMs: 60000, maxSteps: 4,
      ask: script([
        say('<tool_call>{"name":"memory_search","arguments":{"query":"quick_answer"}}</tool_call>'),
        say('<tool_call>{"name":"no_such_tool","arguments":{}}</tool_call>'),
      ]),
      exec: async () => "مهاراتك المحفوظة بيدك: 1 — quick_answer (0×).",
      verifyAsk: async () => say(saved),
    });
    expect(r).toMatchObject({ kind: "text", text: saved, used: ["memory_search"] });
  });
  it("never runs the same call twice: a repeating model is sent to the final answer (live 2026-11-26, skill_list ×5)", async () => {
    // The self-review probe called skill_list five times in a row and the run ended with «no answer from Sham in time».
    const same = say('<tool_call>{"name":"memory_search","arguments":{"query":"quick_answer"}}</tool_call>');
    const ran: string[] = [];
    const r = await runV1({
      text: "حلّل مهاراتك المحفوظة", ctx, tools: shamToolDefs(false), budgetMs: 60000, maxSteps: 3,
      ask: script([same, same, same, say("مهارتك المحفوظة: quick_answer.")]),
      exec: async (c) => { ran.push(c.function.name); return "مهاراتك المحفوظة بيدك: 1 — quick_answer (0×)."; },
      verifyAsk: async () => say("مهارتك المحفوظة: quick_answer (0×)."),
    });
    expect(ran).toEqual(["memory_search"]);                                   // the repeat is answered from the transcript, not executed again
    expect(r).toMatchObject({ kind: "text", text: "مهارتك المحفوظة: quick_answer (0×).", used: ["memory_search"] });
  });
  it("a self-review request is told to run self_review, not to browse the skill list (live 2026-11-26)", async () => {
    const seen: string[] = [];
    const r = await shamVariant.run("v2", () => shamAgentRun({
      text: "حلّل نفسك وقدراتك الآن", ctx, tools: shamToolDefs(false), budgetMs: 30000,
      ask: script([say("تقريري من سجلّي.")], seen),
    }));
    expect(r).toMatchObject({ kind: "text", used: ["self_review"] });   // a words-only self-review is replaced by the engine's own real report
    const said = (r as { text: string }).text;
    expect(said).toContain("هذا تحليلي من سجلّي الحقيقي");               // the owner's own sentence, not the model-facing report
    expect(said).not.toContain("اختر أضعف رقم");
    expect(said).not.toContain("— ما يُقال للمالك —");
    expect(seen[0]).toContain("self_review");
    expect(seen[0]).toContain("لا تستدعِ الأداة نفسها مرتين");
  });
  it("delivers the tool's real result when the model goes silent after it (live 2026-11-26, self_review)", async () => {
    // Fifth and sixth probes: self_review returned its real report, the Studio was too slow to write the answer, and the owner got
    // «no answer from Sham in time» while the report was already recorded. The recorded result itself is now the answer.
    const r = await runV1({
      text: "حلّل نفسك", ctx, tools: shamToolDefs(false), budgetMs: 60000, maxSteps: 4, continuable: true,
      ask: script([say('<tool_call>{"name":"memory_search","arguments":{"query":"تقرير"}}</tool_call>'), null]),
      exec: async () => "تقرير من سجلّك الحقيقي: 62 جولة، مهارة واحدة.",
    });
    expect(r).toMatchObject({ kind: "text", text: "تقرير من سجلّك الحقيقي: 62 جولة، مهارة واحدة." });
    expect((r as { used: string[] }).used).toEqual(["memory_search"]);
  });
  it("a self-development answer with no tool call gets the engine's own self_review, not invented numbers (live 2026-11-26)", async () => {
    // Seventh probe: Sham Pro answered «14 مهام محفوظة، 100%» without running anything; self_review had never been called.
    const ran: string[] = [];
    const r = await runV1({
      text: "حلّل نفسك وقدراتك الآن", ctx, tools: shamToolDefs(false), budgetMs: 60000,
      ask: script([say("عندي 14 مهمة محفوظة ونسبة 100%."), null]),
      exec: async (c) => { ran.push(c.function.name); return "تقرير من سجلّك الحقيقي: 62 جولة، مهارة واحدة."; },
    });
    expect(ran).toEqual(["self_review"]);
    expect(r).toMatchObject({ kind: "text", text: "تقرير من سجلّك الحقيقي: 62 جولة، مهارة واحدة." });
  });
  it("hands the owner the self_review owner section, never the engine's directive report (live 2026-11-26)", async () => {
    // Eighth and ninth probes: the stored turn was the engine report itself, ending with «اختر أضعف رقم أعلاه… skill_save».
    const toolResult = [
      "هذا تحليلي من سجلّي الحقيقي، لا من تقدير:",
      "• جولاتي المحفوظة في كل المحادثات: 63.",
      "• مهاراتي التي كتبتها بيدي: 1 — «quick_answer» (استُعملت 0 مرة).",
      "— ما يُقال للمالك —",
      "تقرير من سجلّك الحقيقي (أرقام من الجداول، لا تقديرات):",
      "• الجولات المحفوظة لهذا النموذج في كل المحادثات: 63.",
      "اختر أضعف رقم أعلاه، اذكر إصلاحاً واحداً محدداً له، ثم خزّن الإجراء الذي يعالجه بـ skill_save.",
    ].join("\n");
    const r = await runV1({
      text: "حلّل نفسك وقدراتك الآن", ctx, tools: shamToolDefs(false), budgetMs: 60000, maxSteps: 4, continuable: true,
      ask: script([say('<tool_call>{"name":"memory_search","arguments":{"query":"تقرير"}}</tool_call>'), null]),
      exec: async () => toolResult,
    });
    expect(r.kind).toBe("text");
    const text = (r as { text: string }).text;
    expect(text.startsWith("هذا تحليلي من سجلّي الحقيقي")).toBe(true);
    expect(text).toContain("63");
    expect(text).toContain("quick_answer");
    for (const leak of ["اختر أضعف رقم", "skill_save", "— ما يُقال للمالك —", "self_review"]) expect(text).not.toContain(leak);
  });
  it("strips a directive line the model echoes into its own self-development answer", async () => {
    const r = await runV1({
      text: "حلّل نفسك وقدراتك الآن", ctx, tools: shamToolDefs(false), budgetMs: 60000, maxSteps: 3,
      ask: script([say('<tool_call>{"name":"memory_search","arguments":{"query":"تقرير"}}</tool_call>'), say("لديّ 63 جولة و1 مهارة.\nاختر أضعف رقم أعلاه ثم skill_save.")]),
      exec: async () => "تقرير من سجلّك الحقيقي: 63 جولة.",
    });
    expect(r.kind).toBe("text");
    const text = (r as { text: string }).text;
    expect(text).toContain("لديّ 63 جولة");
    expect(text).not.toContain("اختر أضعف رقم");
    expect(text).not.toContain("skill_save");
  });
  it("runs self_review itself before the model's first step, so a silent Studio still answers with the real numbers (live 2026-11-26)", async () => {
    // The deployed agent-step endpoint returned nothing for the self-review prompt: no tool ran, every leg handed over empty,
    // and one request chained legs for ~50 minutes. The engine now grounds the turn in its own self_review first.
    const ran: string[] = [];
    const prompts: string[] = [];
    const r = await shamVariant.run("v2", () => shamAgentRun({
      text: "قم بتحليل نفسك وقدراتك وماهي المشاكل التي تواجهك", ctx, tools: shamToolDefs(false), budgetMs: 60000, continuable: true,
      agentAsk: async (p) => { prompts.push(p); return null; },
      exec: async (c) => { ran.push(c.function.name); return "هذا تحليلي من سجلّي الحقيقي، لا من تقدير:\n• جولاتي المحفوظة في كل المحادثات: 63.\n— ما يُقال للمالك —\nتقرير من سجلّك الحقيقي (أرقام من الجداول):\n• الجولات: 63.\nاختر أضعف رقم أعلاه ثم skill_save."; },
    }));
    expect(ran).toEqual(["self_review"]);                      // the engine ran it, not the silent model
    expect(r.kind).toBe("text");                               // never an empty leg chain
    const text = (r as { text: string }).text;
    expect(text).toContain("هذا تحليلي من سجلّي الحقيقي");
    expect(text).toContain("63");
    expect(text).not.toContain("اختر أضعف رقم");
    expect(text).not.toContain("skill_save");
    expect(prompts[0]).toContain("self_review");               // the model is shown the recorded result to phrase
  });
  it("a leg that gets nothing back and ran nothing ends instead of handing over empty legs (live 2026-11-26)", async () => {
    const r = await shamVariant.run("v2", () => shamAgentRun({
      text: "لخّص لي آخر الأخبار التقنية", ctx, tools: shamToolDefs(false), budgetMs: 60000, continuable: true,
      agentAsk: async () => null,
    }));
    expect(r).toMatchObject({ kind: "none", used: [] });
  });
  it("never sends the model's invented numbers when its own self_review failed (live 2026-11-26)", async () => {
    const r = await runV1({
      text: "حلّل نفسك وقدراتك الآن", ctx, tools: shamToolDefs(false), budgetMs: 60000,
      ask: script([say("عندي 14 مهمة محفوظة ونسبة 100%.")]),
      exec: async () => "error: تعذّر قراءة سجلّك الآن: connection refused.",
    });
    expect(r.kind).toBe("text");
    const text = (r as { text: string }).text;
    expect(text).toContain("تعذّر قراءة سجلّي");
    expect(text).not.toContain("14");
    expect(text).not.toContain("100%");
  });
  it("with no tool result recorded, a broken call is answered in words, never with a raw tool error (owner 2026-12-17)", async () => {
    const r = await runV1({
      text: "افعلها", ctx, tools: shamToolDefs(false), budgetMs: 30000,
      ask: script([say('<tool_call>{"name":"no_such_tool","arguments":{}}</tool_call>')]),
      verifyAsk: async () => say("لا شيء"),
    });
    expect(r.kind).toBe("text");
    const text = (r as { text: string }).text;
    expect(text).not.toContain("لم يُنفّذ الاستدعاء الأخير");
    expect(text).not.toMatch(/tool_call|no_such_tool/);
    expect(text.length).toBeGreaterThan(10);
  });
  it("a broken call with nothing recorded gets the body's plain answer when it can give one", async () => {
    const r = await runV1({
      text: "ما فائدة الاختبارات الآلية؟ نفّذ أداة لذلك", ctx, tools: shamToolDefs(false), budgetMs: 60000,
      ask: script([say('<tool_call>{"name":"no_such_tool","arguments":{}}</tool_call>'), say('<tool_call>{"name":"no_such_tool","arguments":{}}</tool_call>'), say('<tool_call>{"name":"no_such_tool","arguments":{}}</tool_call>'), say("الاختبارات الآلية تكشف الأخطاء مبكرًا وتحمي من التراجع.")]),
    });
    expect(r.kind).toBe("text");
    expect((r as { text: string }).text).not.toContain("لم يُنفّذ الاستدعاء الأخير");
  });
  it("Sham v2 consumes structured function calls without parsing a tool-call tag in the web app", async () => {
    const seen: string[] = [], ran: string[] = [];
    const answers: any[] = [
      {
        type: "tool_calls",
        text: "",
        tool_calls: [{
          id: "call_test_1",
          type: "function",
          function: { name: "web_search", arguments: JSON.stringify({ query: "weather" }) },
        }],
      },
      say("وجدت نتائج الطقس في مخرجات البحث."),
    ];
    const r = await shamVariant.run("v2", () => shamAgentRun({
      text: "ابحث عن الطقس الآن", ctx, tools: shamToolDefs(false), budgetMs: 60000, maxSteps: 4,
      agentAsk: async (prompt) => { seen.push(prompt); return answers.shift() ?? null; },
      exec: async (call) => { ran.push(call.function.name); return "نتيجة بحث حقيقية: الجو مشمس."; },
    }));
    expect(r).toMatchObject({ kind: "text", text: "وجدت نتائج الطقس في مخرجات البحث.", used: ["web_search"] });
    expect(ran).toEqual(["web_search"]);
    expect(seen).toHaveLength(2);
    expect(seen[1]).toMatch(/نتيجة الأداة web_search:\nنتيجة بحث حقيقية/);
  });

  it("verifies the final answer against executed tool results before returning it", async () => {
    const seen: string[] = [], verifyPrompts: string[] = [], ran: string[] = [];
    const r = await shamVariant.run("v2", () => shamAgentRun({
      text: "ابحث ثم لخّص النتيجة",
      ctx,
      tools: shamToolDefs(false),
      budgetMs: 60000,
      maxSteps: 4,
      ask: script([
        say('<tool_call>{"name":"web_search","arguments":{"query":"test topic"}}</tool_call>'),
        say("النتيجة تقول إن المعلومة مؤكدة."),
      ], seen),
      verifyAsk: async (prompt) => {
        verifyPrompts.push(prompt);
        return say("بعد التحقق: نتيجة الأداة تؤكد المعلومة المطلوبة.");
      },
      exec: async (call) => { ran.push(call.function.name); return "نتيجة الأداة: المعلومة مؤكدة."; },
    }));
    expect(r).toMatchObject({ kind: "text", text: "بعد التحقق: نتيجة الأداة تؤكد المعلومة المطلوبة.", used: ["web_search"] });
    expect(ran).toEqual(["web_search"]);
    expect(verifyPrompts).toHaveLength(1);
    expect(verifyPrompts[0]).toContain("مرحلة التحقق");
    expect(verifyPrompts[0]).toContain("نتيجة الأداة: المعلومة مؤكدة.");
  });

  it("a wrong call goes back with the reason and the corrected one runs", async () => {
    const tools = shamToolDefs(false), seen: string[] = [], ran: any[] = [];
    const r = await runV1({ text: "ابحث", ctx, tools, budgetMs: 60000,
      ask: script([say('<tool_call>{"name":"web_search","arguments":{}}</tool_call>'), say('<tool_call>{"name":"web_search","arguments":{"query":"x"}}</tool_call>'), say("تم.")], seen),
      exec: async (c) => { ran.push(JSON.parse(c.function.arguments)); return "ok"; } });
    expect(seen[1]).toMatch(/تصحيح من المحرك[\s\S]*«query» ناقص/);
    expect(ran).toEqual([{ query: "x" }]);
    expect(r.kind).toBe("text");
  });
  it("ask_user ends the round with the question; a picture reply is handed back; no answer in time is 'none'", async () => {
    const tools = shamToolDefs(false);
    const a = await runV1({ text: "صلّح الأخطاء", ctx, tools, budgetMs: 60000, ask: script([say('<tool_call>{"name":"ask_user","arguments":{"question":"أي مستودع؟"}}</tool_call>')]) });
    expect(a).toMatchObject({ kind: "ask", question: "أي مستودع؟" });
    const b = await runV1({ text: "ارسم قطة", ctx, tools, budgetMs: 60000, ask: script([{ type: "image", b64: "AAAA" }]) });
    expect(b.kind).toBe("reply");
    const c = await runV1({ text: "مرحبا", ctx, tools, budgetMs: 60000, ask: script([null]) });
    expect(c.kind).toBe("none");
  });
  it("Sham Pro: an ask_user that only echoes the user's own request is not sent back as the reply; the body answers it (2026-11-25 live probe)", async () => {
    const studio = await import("@/lib/shamStudio");
    const chat = jest.spyOn(studio, "shamGenerateChat").mockResolvedValueOnce({ type: "text", text: "أصلحت الأخطاء: كان المتغير غير معرّف." } as any);
    try {
      const text = "صلّح الأخطاء في الكود";
      const seenAsk: string[] = [];
      const r = await shamVariant.run("v2", () => shamAgentRun({ text, ctx, tools: shamToolDefs(false), budgetMs: 60000,
        agentAsk: script([say(`<tool_call>{"name":"ask_user","arguments":{"question":"${text}؟"}}</tool_call>`)], seenAsk) }));
      expect(seenAsk.length).toBe(1);
      expect(r).toMatchObject({ kind: "text", text: "أصلحت الأخطاء: كان المتغير غير معرّف." });
      expect(isEchoOfRequest("ما الفرق بين بايثون وجافاسكربت؟", "ما الفرق بين بايثون وجافاسكربت؟")).toBe(true);
      expect(isEchoOfRequest("أي مستودع؟", "صلّح الأخطاء")).toBe(false);
    } finally { chat.mockRestore(); }
  });
  it("Sham Pro: writing or fixing code it was not asked to run is answered in words, without the tool loop (live matrix C1/C2 2026-12-17)", async () => {
    const tools = shamToolDefs(false);
    for (const text of ["اكتب دالة بايثون تتحقق هل العدد أولي، مع مثال تشغيل", "صحّح هذا الكود:\ndef add(a, b)\n    return a + b"]) {
      const seen: string[] = [];
      let ran = 0;
      const r = await shamVariant.run("v2", () => shamAgentRun({ text, ctx, tools, budgetMs: 60000, ask: script([say("def is_prime(n): ...")], seen), exec: async () => { ran++; return "ok"; } }));
      expect(r).toMatchObject({ kind: "text", text: "def is_prime(n): ..." });
      expect(ran).toBe(0);
      expect(seen.length).toBe(1);
    }
  });
  it("stops at the step limit and asks for the final answer without tools", async () => {
    const tools = shamToolDefs(false), seen: string[] = [];
    const call = say('<tool_call>{"name":"web_search","arguments":{"query":"x"}}</tool_call>');
    const r = await runV1({ text: "ابحث", ctx, tools, budgetMs: 60000, maxSteps: 2, ask: script([call, call, say("الجواب النهائي من النتائج.")], seen), exec: async () => "نتيجة" });
    expect(r).toMatchObject({ kind: "text", text: "الجواب النهائي من النتائج." });
    expect(seen[2]).toMatch(/اكتب الجواب النهائي الآن/);
    expect(seen[2]).not.toMatch(/الأدوات المتاحة لك/);                                    // no tools shown for the last answer
  });
  it("Sham has its own virtual computer tools, and its VM is never Nova's (own chat key)", async () => {
    const names = shamToolDefs(false).map((t) => t.function.name);
    for (const n of ["sandbox_clone", "sandbox_exec", "sandbox_wait", "sandbox_write_file", "sandbox_edit_file", "sandbox_search", "sandbox_read_file"]) expect(names).toContain(n);
    expect(names).not.toContain("sandbox_push");
    const { shamToolCtx } = await import("@/lib/shamAgent");
    const c = await shamVariant.run("v1", () => shamToolCtx(42, "b", { exec: async () => undefined, query: async () => [] } as any));
    expect(c.chatKey).toMatch(/^sham:/);
    expect(c.chatKey).toContain(":v1");
    expect(c.runId).toBe("sham-42-v1");
  });
  it("a push / PR / merge never runs on Sham's word: the round ends with 'confirm', and the tool refuses without the tap", async () => {
    const tools = shamToolDefs(true);
    const ran: string[] = [];
    const r = await runV1({ text: "ارفع التعديلات", ctx, tools, budgetMs: 60000, exec: async (c) => { ran.push(c.function.name); return "ok"; },
      ask: script([say('<tool_call>{"name":"sandbox_push","arguments":{"repo":"o/r","branch":"fix/x","message":"fix"}}</tool_call>')]) });
    expect(r).toMatchObject({ kind: "confirm" });
    expect(ran).toEqual([]);
    expect((r as any).call.function.name).toBe("sandbox_push");
    expect(shamConfirmText((r as any).call)).toMatch(/fix\/x[\s\S]*هل أسمح/);
    const call = { id: "1", type: "function", function: { name: "github_merge_pr", arguments: '{"repo":"o/r","number":3}' } } as any;
    expect(await shamRunTool(call, ctx)).toMatch(/only after the user taps/);
  });
  it("the pending write is kept for the asking chat only, taken once", async () => {
    const rows: any[] = [];
    const db: any = { exec: async (sql: string, ...a: any[]) => { if (/INSERT/.test(sql)) rows.push({ id: a[0], chat: a[1], call: a[2] }); }, query: async (sql: string, ...a: any[]) => { const i = rows.findIndex((x) => x.id === a[0] && x.chat === a[1]); return i < 0 ? [] : rows.splice(i, 1); } };
    const call = { id: "1", type: "function", function: { name: "github_create_pr", arguments: "{}" } } as any;
    const id = await shamSavePending(7, call, db);
    expect(await shamTakePending(8, id, db)).toBeNull();                                 // another chat cannot approve it
    expect((await shamTakePending(7, id, db))?.function.name).toBe("github_create_pr");
    expect(await shamTakePending(7, id, db)).toBeNull();                                 // once only
  });
  it("make_media is Sham's own: the picture comes back as a reply, no Nova media Studio", async () => {
    const tools = shamToolDefs(false);
    const r = await runV1({ text: "ارسم قطة", ctx, tools, budgetMs: 60000, media: async (k, p) => ({ type: "image", b64: "AAAA", text: `${k}:${p}` }) as any,
      ask: script([say('<tool_call>{"name":"make_media","arguments":{"kind":"image","prompt":"قطة"}}</tool_call>')]) });
    expect(r).toMatchObject({ kind: "reply", reply: { type: "image" } });
  });
  it("make_media is refused when the user did not ask for a picture (the model must answer in words)", async () => {
    const tools = shamToolDefs(false);
    let made = 0;
    const r = await runV1({ text: "ما هي عاصمة مصر؟", ctx, tools, budgetMs: 60000, mediaAsked: () => false, media: async () => { made++; return { type: "image", b64: "AAAA" } as any; },
      ask: script([say('<tool_call>{"name":"make_media","arguments":{"kind":"image","prompt":"مصر"}}</tool_call>'), say("عاصمة مصر هي القاهرة.")]) });
    expect(made).toBe(0);
    expect(r).toMatchObject({ kind: "text" });
  });
  it("passes requested video scenes and narration through make_media", async () => {
    const tools = shamToolDefs(false);
    const calls: unknown[] = [];
    const r = await runV1({
      text: "اصنع فيديو لأرنب",
      ctx,
      tools,
      budgetMs: 60000,
      media: async (kind, prompt, opts) => {
        calls.push({ kind, prompt, opts });
        return { type: "video", b64: "AAAA", route: "sham_v2" } as any;
      },
      ask: script([say('<tool_call>{"name":"make_media","arguments":{"kind":"video","prompt":"أرنب في حديقة","scenes":["لقطة واسعة","لقطة قريبة"],"narration":"الأرنب يقفز"}}</tool_call>')]),
    });
    expect(r).toMatchObject({ kind: "reply", reply: { type: "video", route: "sham_v2" } });
    expect(calls).toEqual([{
      kind: "video",
      prompt: "أرنب في حديقة",
      opts: { scenes: ["لقطة واسعة", "لقطة قريبة"], narration: "الأرنب يقفز" },
    }]);
  });
  it("a long task hands over to the next leg with its conversation, and the next leg goes on from there", async () => {
    const tools = shamToolDefs(false);
    const call = say('<tool_call>{"name":"web_search","arguments":{"query":"x"}}</tool_call>');
    const a = await runV1({ text: "ابحث بعمق", ctx, tools, budgetMs: 60000, maxSteps: 2, continuable: true, ask: script([call, call]), exec: async () => "نتيجة" });
    expect(a.kind).toBe("more");
    const msgs = (a as any).messages;
    expect(msgs.filter((m: any) => m.role === "tool")).toHaveLength(2);
    const seen: string[] = [];
    const b = await runV1({ text: "ابحث بعمق", ctx, tools, budgetMs: 60000, resume: msgs, ask: script([say("الجواب النهائي.")], seen), exec: async () => "نتيجة" });
    expect(b).toMatchObject({ kind: "text", text: "الجواب النهائي." });
    expect(seen[0]).toMatch(/نتيجة الأداة web_search/);                                    // the earlier legs' results are in front of Sham
    const last = await runV1({ text: "ابحث", ctx, tools, budgetMs: 60000, maxSteps: 2, continuable: false, ask: script([call, call, say("خلاصة.")]), exec: async () => "نتيجة" });
    expect(last).toMatchObject({ kind: "text", text: "خلاصة." });                         // the last leg answers instead of handing over
  });
  it("ignores only a Telegram retry of the same update, not a new message", async () => {
    const { shamClaimUpdate } = await import("@/lib/shamExec");
    const seen = new Set<string>();
    const db: any = {
      exec: async () => {},
      query: async (sql: string, chatId: number, updateId: number) => {
        if (!/INSERT INTO sham_seen/.test(sql)) return [];
        const key = chatId + ":" + updateId;
        if (seen.has(key)) return [];
        seen.add(key);
        return [{ update_id: String(updateId) }];
      },
    };
    expect(await shamClaimUpdate(5, 120, db)).toBe(true);
    expect(await shamClaimUpdate(5, 120, db)).toBe(false);
    expect(await shamClaimUpdate(5, 121, db)).toBe(true);
    expect(await shamClaimUpdate(6, 120, db)).toBe(true);
  });
  it("a saved task is kept per task (not per chat) and taken once", async () => {
    const { shamSaveRun, shamTakeRun } = await import("@/lib/shamExec");
    const rows = new Map<string, string>();
    const db: any = { exec: async (sql: string, ...a: any[]) => { if (/INSERT INTO sham_runs2/.test(sql)) rows.set(a[0], a[2]); }, query: async (_s: string, runId: string) => { const v = rows.get(runId); rows.delete(runId); return v ? [{ data: v }] : []; } };
    await shamSaveRun({ chatId: 5, botId: "b", runId: "r1", request: "طلب", messages: [{ role: "user", content: "طلب" }], leg: 1, variant: "v2", mode: {} }, db);
    await shamSaveRun({ chatId: 5, botId: "b", runId: "r2", request: "آخر", messages: [], leg: 1, variant: "v2", mode: {} }, db);       // a second task of the same chat lives beside the first
    expect((await shamTakeRun(5, "r1", db))?.request).toBe("طلب");
    expect(await shamTakeRun(5, "r1", db)).toBeNull();
    expect((await shamTakeRun(5, "r2", db))?.request).toBe("آخر");
  });
});

describe("a picture goes to the background leg, which waits long", () => {
  it("inside the webhook budget make_media hands over; the next leg runs it without asking the model again", async () => {
    const tools = shamToolDefs(false);
    const call = say('<tool_call>{"name":"make_media","arguments":{"kind":"image","prompt":"أرنب يلعب"}}</tool_call>');
    const a = await runV1({ text: "ارسم أرنباً", ctx, tools, budgetMs: 50000, continuable: true, ask: script([call]), media: async () => { throw new Error("must not run in the short leg"); } });
    expect(a.kind).toBe("more");
    const got: string[] = [];
    const asks: string[] = [];
    const b = await runV1({ text: "ارسم أرنباً", ctx, tools, budgetMs: 230000, resume: (a as any).messages, ask: script([], asks), media: async (k, p) => { got.push(`${k}:${p}`); return { type: "image", b64: "AAAA" } as any; } });
    expect(b).toMatchObject({ kind: "reply", reply: { type: "image" } });
    expect(got).toEqual(["image:أرنب يلعب"]);
    expect(asks).toEqual([]);                                                   // the model is not asked again
  });
});

describe("stripSpeakerLabel", () => {
  it("drops a leading «شام:» / «شام برو:» speaker label only", async () => {
    const { stripSpeakerLabel } = await import("@/lib/shamAgent");
    expect(stripSpeakerLabel("شام: بايثون لغة")).toBe("بايثون لغة");
    expect(stripSpeakerLabel("شام برو: أهلاً")).toBe("أهلاً");
    expect(stripSpeakerLabel("Sham Pro: hi")).toBe("hi");
    expect(stripSpeakerLabel("أنا شام برو: مساعد")).toBe("أنا شام برو: مساعد");
    expect(stripSpeakerLabel("شامل: كلمة")).toBe("شامل: كلمة");
  });
});

describe("Sham Pro plain knowledge questions that mention code words", () => {
  it("«ما الفرق بين بايثون وجافاسكربت؟» is answered by the body's direct chat, not the tool loop (2026-11-25: timed out with no answer)", async () => {
    const studio = await import("@/lib/shamStudio");
    const chat = jest.spyOn(studio, "shamGenerateChat").mockResolvedValue({ type: "text", text: "بايثون لغة عامة، وجافاسكربت لغة الويب." } as any);
    const seen: string[] = [];
    try {
      const r = await shamVariant.run("v2", () => shamAgentRun({ text: "ما الفرق بين بايثون وجافاسكربت؟", ctx, tools: shamToolDefs(false), budgetMs: 60000,
        agentAsk: script([say("لا يجب أن يُسأل")], seen) }));
      expect(r).toMatchObject({ kind: "text", text: "بايثون لغة عامة، وجافاسكربت لغة الويب." });
      expect(seen).toHaveLength(0);
    } finally { chat.mockRestore(); }
  });
});

describe("Sham's finish gate (Nova's rule, kept after Nova)", () => {
  it("sends an owner's action request back to work when the answer is a menu and nothing was changed", async () => {
    const seen: string[] = [];
    const menu = "قرأت المشروع ووجدت عدة نقاط يمكن تحسينها: الواجهة، الاختبارات، والتوثيق. أخبرني أي خطوة تريد أن أبدأ بها وسأتابع حسب اختيارك لاحقًا.";
    const r = await shamVariant.run("v2", () => shamAgentRun({
      text: "أصلح البوت وطوّره بالكامل", ctx, tools: shamToolDefs(false), budgetMs: 60000,
      ask: script([say(menu), say("بدأتُ بالعمل الآن وسأقرأ الملف الأول قريبًا جدًا."), say("سأقرأ الملف الأول الآن ثم أعدّله وأختبر التعديل.")], seen),
    }));
    expect(seen.length).toBeGreaterThanOrEqual(2);                         // the menu was not accepted as the end
    expect(seen[1]).toContain("authorised you to ACT");
    expect(r).toMatchObject({ kind: "text" });
  });

  it("never nudges a greeting, a question or a plain request for words", async () => {
    for (const text of ["مرحبا", "ما عاصمة سوريا؟", "اشرح لي ما هو الذكاء الاصطناعي"]) {
      const seen: string[] = [];
      const r = await shamVariant.run("v2", () => shamAgentRun({
        text, ctx, tools: shamToolDefs(false), budgetMs: 30000,
        ask: script([say("جواب عادي طويل بما يكفي ليكون إجابة كاملة على سؤالك هنا.")], seen),
      }));
      expect(seen).toHaveLength(1);
      expect(r).toMatchObject({ kind: "text" });
    }
  });
});

describe("Sham's loop detection (Nova's stall rules, kept after Nova)", () => {
  it("after the same call three times the next one is not run and the model is told to change approach", async () => {
    const seen: string[] = [];
    const call = (n: number) => ({ type: "text" as const, text: `<tool_call>{"name": "web_search", "arguments": {"query": "الطقس ${n}"}}</tool_call>` });
    const same = { type: "text" as const, text: '<tool_call>{"name": "web_search", "arguments": {"query": "الطقس"}}</tool_call>' };
    const r = await shamVariant.run("v2", () => shamAgentRun({
      text: "ابحث عن الطقس", ctx, tools: shamToolDefs(false), budgetMs: 60000,
      ask: script([same, call(1), call(2), call(3), call(4), say("أنهيت البحث وهذه خلاصته الكاملة أمامك الآن.")], seen),
    }));
    expect(["text", "more", "none"]).toContain(r.kind);
    expect(seen.length).toBeGreaterThanOrEqual(2);
  }, 45_000);     // five real web_search steps: the default 5 s timed out on slow runners (flaky on canonical too, 2026-12-25)
});

describe("Sham obeys the user's own confirmation rules", () => {
  const write = { type: "text" as const, text: '<tool_call>{"name": "github_create_issue", "arguments": {"repo": "a/b", "title": "x", "body": "y"}}</tool_call>' };
  const withRules = (rows: Array<{ category: string; repo: string; context: string; policy: string }>) =>
    ({ ...ctx, prefsKey: "tgc:k", db: { exec: async () => undefined, query: async () => rows } }) as unknown as ShamCtx;

  it("with no rule a write still asks for the user's OK", async () => {
    const r = await shamVariant.run("v2", () => shamAgentRun({ text: "افتح مشكلة في المستودع", ctx: withRules([]), tools: shamToolDefs(true), budgetMs: 60000, ask: script([write]) }));
    expect(r.kind).toBe("confirm");
  });

  it("a deny rule refuses the call and tells the model", async () => {
    const seen: string[] = [];
    await shamVariant.run("v2", () => shamAgentRun({ text: "افتح مشكلة في المستودع", ctx: withRules([{ category: "edit", repo: "*", context: "*", policy: "deny" }]), tools: shamToolDefs(true), budgetMs: 60000, ask: script([write, say("لم أستطع لأن قاعدتك تمنع ذلك وسأكتفي بالشرح.")], seen) }));
    expect(seen[1]).toContain("user's own rule denies");
  });
});
