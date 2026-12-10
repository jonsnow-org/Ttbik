// Sham Pro's direct GitHub write tools (parity with the retired Nova): each waits for the user's tap and commits through the Git data API.
import { shamConfirmText, shamNeedsOk, shamRunTool, shamTools, SHAM_NEEDS_OK, type ShamCtx } from "@/lib/shamExec";
import { shamVariant } from "@/lib/shamStudio";

type Req = { method: string; path: string; body?: any };
function fakeGithub(files: Record<string, string> = {}) {
  const reqs: Req[] = [];
  const fetchImpl = (async (url: string, init: any) => {
    const path = String(url).replace("https://api.github.com", "");
    const body = init?.body ? JSON.parse(init.body) : undefined;
    reqs.push({ method: init.method, path, body });
    const ok = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status });
    if (path === "/repos/o/r") return ok({ default_branch: "main" });
    if (path.startsWith("/repos/o/r/git/ref/heads/main")) return ok({ object: { sha: "base1" } });
    if (path.startsWith("/repos/o/r/git/ref/heads/feat")) return reqs.some((r) => r.method === "POST" && r.path.endsWith("/git/refs")) || files.__branch ? ok({ object: { sha: "base1" } }) : ok({ message: "Not Found" }, 404);
    if (path === "/repos/o/r/git/refs") return ok({ ref: "ok" }, 201);
    if (path.startsWith("/repos/o/r/git/commits/base1")) return ok({ tree: { sha: "tree0" } });
    if (path === "/repos/o/r/git/blobs") return ok({ sha: "blob" + reqs.length }, 201);
    if (path === "/repos/o/r/git/trees") return ok({ sha: "tree1" }, 201);
    if (path === "/repos/o/r/git/commits") return ok({ sha: "commit1234567890" }, 201);
    if (path.startsWith("/repos/o/r/git/refs/heads/")) return ok({ ok: true });
    if (path === "/repos/o/r/releases") return ok({ id: 91, html_url: "https://github.com/o/r/releases/tag/v1" }, 201);
    if (path.startsWith("/repos/o/r/releases/")) return ok({}, 200);
    const m = path.match(/^\/repos\/o\/r\/contents\/(.+?)\?ref=/);
    if (m && files[decodeURIComponent(m[1])] !== undefined) return ok({ content: Buffer.from(files[decodeURIComponent(m[1])]).toString("base64") });
    return ok({ message: "Not Found" }, 404);
  }) as unknown as typeof fetch;
  return { reqs, fetchImpl };
}
const mkCtx = (fetchImpl: typeof fetch) => ({ chatId: 1, db: { exec: async () => undefined, query: async () => [] }, githubToken: "t", chatKey: "sham:1", runId: "sham-1", owner: true, fetchImpl }) as unknown as ShamCtx;
const call = (name: string, args: object) => ({ id: "1", type: "function", function: { name, arguments: JSON.stringify(args) } }) as never;
const run = (name: string, args: object, fetchImpl: typeof fetch) => shamVariant.run("v2", () => shamRunTool(call(name, args), mkCtx(fetchImpl), true));

describe("Sham Pro direct GitHub writes", () => {
  it("are listed (with GitHub linked only) and wait for the user's tap", () => {
    for (const n of ["github_create_branch", "github_write_files", "github_edit_file"]) {
      expect(shamTools(true).some((t) => t.function.name === n)).toBe(true);
      expect(shamTools(false).some((t) => t.function.name === n)).toBe(false);
      expect(SHAM_NEEDS_OK.has(n)).toBe(true);
      expect(shamNeedsOk(call(n, {}))).toBe(true);
    }
    expect(shamConfirmText(call("github_write_files", { repo: "o/r", branch: "feat", message: "m", files: [{ path: "a", content: "x" }] }))).toContain("feat");
  });
  it("github_create_branch branches from the default branch", async () => {
    const g = fakeGithub();
    expect(await run("github_create_branch", { repo: "o/r", branch: "feat" }, g.fetchImpl)).toBe("created feat from main");
    expect(g.reqs.find((r) => r.path === "/repos/o/r/git/refs")?.body).toEqual({ ref: "refs/heads/feat", sha: "base1" });
    expect(await run("github_create_branch", { repo: "o/r", branch: "bad name" }, g.fetchImpl)).toMatch(/^error/);
  });
  it("github_write_files makes ONE commit with every file", async () => {
    const g = fakeGithub({ __branch: "1" });
    const out = await run("github_write_files", { repo: "o/r", branch: "feat", message: "add", files: [{ path: "a.txt", content: "A" }, { path: "d/b.txt", content: "B" }] }, g.fetchImpl);
    expect(out).toContain("committed commit1234");
    expect(g.reqs.filter((r) => r.path.endsWith("/git/blobs")).length).toBe(2);
    expect(g.reqs.filter((r) => r.path.endsWith("/git/commits") && r.method === "POST").length).toBe(1);
    expect(await run("github_write_files", { repo: "o/r", branch: "feat", message: "x", files: [] }, g.fetchImpl)).toBe("error: no files");
  });
  it("github_edit_file replaces text that occurs exactly once", async () => {
    const g = fakeGithub({ __branch: "1", "src/a.ts": "const a = 1;\nconst b = 2;\n" });
    expect(await run("github_edit_file", { repo: "o/r", branch: "feat", path: "src/a.ts", old: "const a = 1;", new: "const a = 5;", message: "bump" }, g.fetchImpl)).toContain("edited src/a.ts");
    const blob = g.reqs.find((r) => r.path.endsWith("/git/blobs"))!.body;
    expect(blob.content).toBe("const a = 5;\nconst b = 2;\n");
    expect(await run("github_edit_file", { repo: "o/r", branch: "feat", path: "src/a.ts", old: "const", new: "let" }, fakeGithub({ __branch: "1", "src/a.ts": "const a;const b;" }).fetchImpl)).toContain("occurs 2 times");
  });
});

it("without the user's tap a write never reaches GitHub", async () => {
  const g = fakeGithub();
  const out = await shamVariant.run("v2", () => shamRunTool(call("github_write_files", { repo: "o/r", branch: "feat", message: "m", files: [{ path: "a", content: "x" }] }), mkCtx(g.fetchImpl)));
  expect(out).toMatch(/^error: this changes/);
  expect(g.reqs.length).toBe(0);
});

describe("Sham Pro delete and release GitHub tools", () => {
  it("delete tools, release tools: listed, wait for the tap, and act through the API", async () => {
    for (const n of ["github_delete_files", "github_delete_branch", "github_create_release", "github_delete_release"]) {
      expect(shamTools(true).some((t) => t.function.name === n)).toBe(true);
      expect(shamTools(false).some((t) => t.function.name === n)).toBe(false);
      expect(shamNeedsOk(call(n, {}))).toBe(true);
    }
    expect(shamConfirmText(call("github_delete_branch", { repo: "o/r", branch: "old" }))).toContain("حذف الفرع old");
    expect(shamConfirmText(call("github_create_release", { repo: "o/r", tag: "v1", draft: true }))).toContain("مسودة");
    const g = fakeGithub({ __branch: "1" });
    expect(await run("github_delete_files", { repo: "o/r", branch: "feat", message: "rm", paths: ["a.txt", "d/b.txt"] }, g.fetchImpl)).toContain("deleted a.txt, d/b.txt");
    const tree = g.reqs.find((r) => r.path.endsWith("/git/trees"))!.body.tree;
    expect(tree).toEqual([{ path: "a.txt", mode: "100644", type: "blob", sha: null }, { path: "d/b.txt", mode: "100644", type: "blob", sha: null }]);
    expect(await run("github_delete_files", { repo: "o/r", branch: "feat", paths: [] }, g.fetchImpl)).toBe("error: no paths");
    expect(await run("github_delete_branch", { repo: "o/r", branch: "main" }, g.fetchImpl)).toBe("error: the default branch is never deleted");
    expect(await run("github_delete_branch", { repo: "o/r", branch: "old" }, g.fetchImpl)).toBe("deleted branch old");
    expect(await run("github_create_release", { repo: "o/r", tag: "v1", name: "One" }, g.fetchImpl)).toContain("release 91");
    expect(g.reqs.find((r) => r.path === "/repos/o/r/releases")?.body).toMatchObject({ tag_name: "v1", name: "One", draft: false });
    expect(await run("github_create_release", { repo: "o/r", tag: "" }, g.fetchImpl)).toBe("error: tag is required");
    expect(await run("github_delete_release", { repo: "o/r", id: 91 }, g.fetchImpl)).toBe("deleted release 91");
  });
});
