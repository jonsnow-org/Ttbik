import { shamRunTool } from "@/lib/shamExec";

const b64 = (t: string) => Buffer.from(t).toString("base64");

describe("Sham github_repo_scan on a large repository", () => {
  it("names the root folders from the root listing, not from the capped recursive one", async () => {
    const seen: string[] = [];
    const answer = (path: string) => {
      if (path === "/repos/o/r/contents") return { status: 200, data: [{ type: "dir", path: "ai-system" }, { type: "dir", path: "prisma" }, { type: "dir", path: "src" }, { type: "file", path: "package.json" }] };
      if (path.startsWith("/repos/o/r/contents/")) return { status: 200, data: { content: b64("{}") } };
      return { status: 200, data: { full_name: "o/r", default_branch: "main" } };
    };
    const fetchImpl = (async (url: string) => {
      const path = String(url).replace("https://api.github.com", "");
      seen.push(path);
      const r = answer(path);
      return { status: r.status, ok: true, json: async () => r.data, text: async () => JSON.stringify(r.data) };
    }) as unknown as typeof fetch;
    const out = await shamRunTool({ id: "x", type: "function", function: { name: "github_repo_scan", arguments: JSON.stringify({ repo: "o/r" }) } }, { fetchImpl, githubToken: "t", chatId: 1 } as any);
    expect(out).toContain("folders: ai-system, prisma, src");
    expect(out).toContain("=== package.json");
    expect(seen.some((p) => p.includes("/git/trees/"))).toBe(false);
  });
});
