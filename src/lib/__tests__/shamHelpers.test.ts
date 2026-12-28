// Nova's agent roles and preset helper jobs, in Sham's own code (shamHelpers.ts), driven through Sham's real agent loop with a fake body.
import { normalizeShamTasks, shamHelperPrompt, SHAM_HELPER_JOBS } from "@/lib/shamHelpers";
import { shamAgentRun, shamToolDefs, type ShamAsk } from "@/lib/shamAgent";
import type { ShamCtx } from "@/lib/shamExec";
import { shamVariant } from "@/lib/shamStudio";

const mkCtx = () => ({ chatId: 1, db: { exec: async () => undefined, query: async () => [] }, githubToken: "t", chatKey: "sham:1", runId: "sham-1", owner: true } as unknown as ShamCtx);
const call = (name: string, args: object) => `<tool_call>${JSON.stringify({ name, arguments: args })}</tool_call>`;
const text = (t: string) => ({ type: "text" as const, text: t });

describe("Sham helper roles and preset jobs (Nova's, Sham's copy)", () => {
  it("a preset writes the proven recipe from ONE argument; the body cannot widen its tools by what it writes", () => {
    const [t] = normalizeShamTasks({ tasks: [{ helper: "ci_doctor", arg: "o/r main", role: "worker" }] });
    expect(t.role).toBe("reader");
    expect(t.task).toContain("github_ci");
    expect(t.task).toContain("o/r main");
    expect(t.title).toMatch(/^طبيب CI: o\/r main/);
  });
  it("at most one tester per call, at most three tasks, empty ones dropped", () => {
    const ts = normalizeShamTasks({ tasks: [{ helper: "runner", arg: "o/r | npm test" }, { title: "x", task: "شغّل", role: "tester" }, { task: "" }, "اقرأ README", { helper: "web_researcher", arg: "vite" }] });
    expect(ts.map((t) => t.role)).toEqual(["tester", "reader", "reader"]);
    expect(normalizeShamTasks({ helper: "page_reader", arg: "https://example.com" })).toHaveLength(1);
    expect(normalizeShamTasks({ tasks: [{ helper: "runner" }] })).toEqual([]);
  });
  it("every report has the four-line shape and the role's limits", () => {
    const p = shamHelperPrompt({ title: "a", task: "افعل", role: "tester" });
    for (const l of ["JOB:", "DONE:", "NOT DONE:", "OUTPUT:", "sandbox_"]) expect(p).toContain(l);
    expect(Object.keys(SHAM_HELPER_JOBS)).toEqual(expect.arrayContaining(["repo_reader", "code_finder", "web_researcher", "page_reader", "verifier", "ci_doctor", "pr_reviewer", "runner"]));
  });
  it("in the loop: the tester gets its own sandbox (and runs it), the reader does not see it; the parent gets both reports with their roles", async () => {
    const seen: string[] = [], ran: string[] = [];
    const ask: ShamAsk = async (prompt) => {
      seen.push(prompt);
      if (!/\[مهمة وكيل\]/.test(prompt)) return (/نتيجة الأداة/.test(prompt) ? text("الخلاصة من التقريرين.") : text(call("delegate", { tasks: [{ helper: "runner", arg: "o/r | npm test" }, { helper: "ci_doctor", arg: "o/r" }] }))) as any;
      const tester = /منفّذ|sandbox_clone/.test(prompt) && /دورك: مختبِر/.test(prompt);
      if (/نتيجة الأداة/.test(prompt)) return text(tester ? "JOB: الاختبارات\nDONE: npm test FAIL\nNOT DONE:\nOUTPUT: none" : "JOB: CI\nDONE: build فشل\nNOT DONE:\nOUTPUT: none") as any;
      return text(tester ? call("sandbox_exec", { command: "npm test" }) : call("github_ci", { repo: "o/r" })) as any;
    };
    const r = await shamVariant.run("v2", () => shamAgentRun({ text: "لماذا يفشل o/r؟ افحص CI وشغّل الاختبارات", ctx: mkCtx(), tools: shamToolDefs(true), budgetMs: 120000, now: () => Date.now(), ask, exec: async (c) => { ran.push(c.function.name); return "ok"; } }));
    expect(r.kind).toBe("text");
    expect(ran.sort()).toEqual(["github_ci", "sandbox_exec"]);
    const testerPrompt = seen.find((p) => /دورك: مختبِر/.test(p))!;
    const readerPrompt = seen.find((p) => /دورك: قارئ/.test(p))!;
    expect(testerPrompt).toContain("- sandbox_exec(");
    expect(readerPrompt).not.toContain("- sandbox_exec(");
    for (const w of ["- github_merge_pr(", "- computer_publish(", "- sandbox_push(", "- delegate("]) expect(testerPrompt).not.toContain(w);
    const parent2 = seen.filter((p) => !/\[مهمة وكيل\]/.test(p))[1];
    expect(parent2).toMatch(/## وكيل 1 \(tester\): منفّذ أوامر: o\/r \| npm test — DONE/);
    expect(parent2).toMatch(/## وكيل 2 \(reader\): طبيب CI: o\/r — DONE/);
  });
});

describe("a job written as a tool call", () => {
  it("becomes a task with a direct read call (live 2026-12-27)", () => {
    const [t] = normalizeShamTasks({ tasks: [{ name: "read_package_name", action: "github_read_file", repo: "o/r", path: "package.json" }] });
    expect(t.title).toBe("read_package_name");
    expect(t.direct).toEqual({ tool: "github_read_file", args: { repo: "o/r", path: "package.json" } });
    expect(t.task).toContain("github_read_file");
  });
});
