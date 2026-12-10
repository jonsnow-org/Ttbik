import { loadShamPrefs, pickRule, shamCategoryOf, shamPolicyFor, type PrefRule } from "@/lib/shamPrefs";
import type { ShamToolCall } from "@/lib/shamTypes";

const call = (name: string, args: Record<string, unknown> = {}): ShamToolCall => ({ id: "1", type: "function", function: { name, arguments: JSON.stringify(args) } });

describe("Sham's confirmation policy (Nova's coderPrefs, kept after Nova)", () => {
  it("maps Sham's tools to the categories the Mini App shows", () => {
    expect(shamCategoryOf(call("github_edit_file"))).toBe("edit");
    expect(shamCategoryOf(call("github_merge_pr"))).toBe("merge");
    expect(shamCategoryOf(call("github_run_workflow"))).toBe("deploy");
    expect(shamCategoryOf(call("github_delete_files"))).toBe("delete");
    expect(shamCategoryOf(call("outreach", { action: "send" }))).toBe("external");
    expect(shamCategoryOf(call("outreach", { action: "draft" }))).toBe("");
    expect(shamCategoryOf(call("http_request", { method: "GET" }))).toBe("");
    expect(shamCategoryOf(call("http_request", { method: "POST" }))).toBe("external");
    expect(shamCategoryOf(call("web_search"))).toBe("");
  });

  it("no rule = the standing behaviour; the most specific rule wins (repo beats *)", () => {
    expect(shamPolicyFor(call("github_edit_file", { repo: "a/b" }), []).policy).toBe("default");
    const rules: PrefRule[] = [
      { category: "edit", repo: "*", context: "*", policy: "ask" },
      { category: "edit", repo: "a/b", context: "*", policy: "allow" },
      { category: "merge", repo: "*", context: "*", policy: "deny" },
    ];
    expect(shamPolicyFor(call("github_edit_file", { repo: "a/b" }), rules).policy).toBe("allow");
    expect(shamPolicyFor(call("github_edit_file", { repo: "c/d" }), rules).policy).toBe("ask");
    expect(shamPolicyFor(call("github_merge_pr", { repo: "a/b" }), rules).policy).toBe("deny");
    expect(pickRule(rules, "delete", "a/b", "interactive")).toBeNull();
  });

  it("reads the rules the Mini App wrote and ignores a missing table", async () => {
    const db = { exec: async () => undefined, query: async <T,>() => [{ category: "edit", repo: "*", context: "*", policy: "allow" }, { category: "bogus", repo: "*", context: "*", policy: "allow" }] as T[] };
    expect(await loadShamPrefs(db, "tgc:abc")).toEqual([{ category: "edit", repo: "*", context: "*", policy: "allow" }]);
    const broken = { exec: async () => undefined, query: async () => { throw new Error("no such table"); } };
    expect(await loadShamPrefs(broken as never, "tgc:abc")).toEqual([]);
    expect(await loadShamPrefs(db, undefined)).toEqual([]);
  });
});
