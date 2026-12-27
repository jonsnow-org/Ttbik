import { isRepoAnalysisRequest, pageToRead, repoBriefTurn, repoNameCandidates, wantsShortBrief } from "@/lib/shamRepoBrief";
import { resolveShamRepo, type ShamCtx } from "@/lib/shamExec";

const OWNER_ASK = "قم بتحليل عميق وشامل لمستودعي على جيتهوب ttbik \n\nواعطني اقتراحات لتطوير مشاريعنا البوتات وموقع شام آي ونماذج الذكاء";

describe("shamRepoBrief", () => {
  it("knows the owner's request of 2026-12-17 as a read-only repository analysis and finds the name in it", () => {
    expect(isRepoAnalysisRequest("اقرأ المستودع jonsnow-org/Ttbik على GitHub واشرح بنيته في فقرة قصيرة")).toBe(true);
    expect(isRepoAnalysisRequest(OWNER_ASK)).toBe(true);
    expect(repoNameCandidates(OWNER_ASK)[0]).toBe("ttbik");
    expect(repoNameCandidates("حلل https://github.com/octocat/Hello-World.git")[0]).toBe("octocat/Hello-World");
    expect(repoNameCandidates("review the repo vercel/next.js please")[0]).toBe("vercel/next.js");
  });
  it("leaves writes and plain chat to the agent", () => {
    expect(isRepoAnalysisRequest("ادمج طلب الدمج في مستودع ttbik")).toBe(false);
    expect(isRepoAnalysisRequest("أصلح الخطأ في مستودعي ttbik وارفع التعديل")).toBe(false);
    expect(isRepoAnalysisRequest("مرحبا كيف حالك")).toBe(false);
  });
  it("puts the real data in one short turn", () => {
    const t = repoBriefTurn(OWNER_ASK, "jonsnow-org/Ttbik", "jonsnow-org/Ttbik | default main | TypeScript", "#1 x");
    expect(t).toContain("jonsnow-org/Ttbik");
    expect(t).toContain("لا تخترع");
    expect(t.length).toBeLessThan(4200);
  });
  it("reads a page the user hands over, not a repository or a coding task", () => {
    expect(pageToRead("اقرأ هذه الصفحة ولخّصها في سطرين: https://example.com")).toBe("https://example.com");
    expect(pageToRead("summarize https://example.com/a.html.")).toBe("https://example.com/a.html");
    expect(pageToRead("اكتب سكربت يحمّل https://example.com")).toBe("");
    expect(pageToRead("حلل https://github.com/octocat/Hello-World")).toBe("");
    expect(pageToRead("مرحبا")).toBe("");
    expect(pageToRead("افتح الصفحة https://example.com بمتصفحك واذكر العنوان")).toBe("");
  });
});

describe("short repository brief", () => {
  it("is shorter when a short paragraph was asked for", () => {
    const ask = "اقرأ المستودع jonsnow-org/Ttbik على GitHub واشرح بنيته في فقرة قصيرة";
    expect(wantsShortBrief(ask)).toBe(true);
    expect(wantsShortBrief(OWNER_ASK)).toBe(false);
    expect(repoBriefTurn(ask, "a/b", "x".repeat(5000), "#1").length).toBeLessThan(1700);
  });
});

describe("resolveShamRepo", () => {
  const ctxWith = (routes: Record<string, unknown>, extra: Partial<ShamCtx> = {}): ShamCtx => ({
    chatId: 1, db: {} as never, githubToken: null, chatKey: "k", runId: "r", modelId: "sham_v2", owner: false, ...extra,
    fetchImpl: (async (url: string) => {
      const key = Object.keys(routes).find((k) => String(url).includes(k));
      return { status: key ? 200 : 404, text: async () => JSON.stringify(key ? routes[key] : { message: "Not Found" }) };
    }) as never,
  } as ShamCtx);
  const env = { ...process.env };
  afterEach(() => { process.env = { ...env }; });
  it("keeps an exact owner/name and reads a GitHub URL", async () => {
    expect(await resolveShamRepo(ctxWith({}), "octocat/Hello-World")).toBe("octocat/Hello-World");
    expect(await resolveShamRepo(ctxWith({}), "https://github.com/octocat/Hello-World.git")).toBe("octocat/Hello-World");
  });
  it("finds this site's own repository by its bare name, any case", async () => {
    process.env.VERCEL_GIT_REPO_OWNER = "jonsnow-org";
    process.env.VERCEL_GIT_REPO_SLUG = "Ttbik";
    expect(await resolveShamRepo(ctxWith({}), "ttbik")).toBe("jonsnow-org/Ttbik");
  });
  it("prefers the chat's own repositories, then GitHub search with the exact name and most stars", async () => {
    delete process.env.VERCEL_GIT_REPO_SLUG;
    expect(await resolveShamRepo(ctxWith({ "/user/repos": [{ name: "Ttbik", full_name: "me/Ttbik" }] }, { githubToken: "t" }), "ttbik")).toBe("me/Ttbik");
    const search = { "/search/repositories": { items: [{ name: "ttbik-fork", full_name: "a/ttbik-fork", stargazers_count: 99 }, { name: "Ttbik", full_name: "b/Ttbik", stargazers_count: 1 }, { name: "ttbik", full_name: "c/ttbik", stargazers_count: 5 }] } };
    expect(await resolveShamRepo(ctxWith(search), "ttbik")).toBe("c/ttbik");
    expect(await resolveShamRepo(ctxWith({}), "nothing-here")).toBe("");
  });
});

describe("a named file is a file task, and an analyse word is matched as a word (live suite 2026-12-24)", () => {
  it("«قيمة» is not «قيّم», and a request that names a file does not trigger the repository overview", () => {
    expect(isRepoAnalysisRequest("اقرأ الملف package.json من المستودع jonsnow-org/Ttbik على GitHub واذكر قيمة الحقل name فيه.")).toBe(false);
    expect(isRepoAnalysisRequest("اقرأ الملف src/app/api/cron/streak-reminders/route.ts من المستودع jonsnow-org/Ttbik على GitHub وحلّل بوت السلاسل")).toBe(false);
    expect(isRepoAnalysisRequest("حلل مستودعي ttbik واعطني اقتراحات")).toBe(true);
    expect(isRepoAnalysisRequest("قيّم مستودعنا")).toBe(true);
    expect(isRepoAnalysisRequest("اذهب حلل مستودعنا المتصل بك ttibk واعطني تقرير")).toBe(true);
  });
});
