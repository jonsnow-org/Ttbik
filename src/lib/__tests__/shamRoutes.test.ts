import { otherRoutes, routesNote } from "@/lib/shamRoutes";
import { computerFirstRedirect, markRepoFailed, repoTaskNote } from "@/lib/shamComputerFirst";

const tools = ["computer_repo", "computer_run", "github_list_files", "github_read_file", "browser", "web_search", "fetch_page"];

describe("when one way fails there are others", () => {
  it("names only real, live alternatives", () => {
    expect(otherRoutes("computer_repo", tools)).toEqual(["github_list_files", "github_read_file", "fetch_page", "browser"]);
    expect(otherRoutes("computer_repo", tools, new Set(["browser"]))).not.toContain("browser");
    expect(routesNote("ask_user", tools)).toBe("");
  });

  it("stops forcing the computer once it failed to fetch the repository", () => {
    const run = "r-routes";
    const args = { repo: "jonsnow-org/Ttbik" };
    markRepoFailed(run);
    expect(computerFirstRedirect("github_list_files", args, "owner", run, true)).toBe("");
    expect(repoTaskNote("أصلح الخطأ في مستودع jonsnow-org/Ttbik", run)).toContain("github_list_files");
  });

  it("offers the fast way for a plain listing and keeps the clone first for work", () => {
    expect(repoTaskNote("اعرض أسماء الملفات في مستودع jonsnow-org/Ttbik", "r2")).toMatch(/^للسرد والقراءة/);
    expect(repoTaskNote("أصلح الخطأ في مستودع jonsnow-org/Ttbik", "r3")).toContain("خطوتك الأولى");
  });
});
