/**
 * «إذا فشل في حاسوب وطريقة فيجب أن يستخدم طريقة أخرى» (owner 2026-12-29). When a tool call fails, the model is told which OTHER ways it really has in this run; it chooses.
 * Only tools that are in its list are named, never the failed one.
 */
const GROUPS: string[][] = [
  // a repository and its files
  ["computer_repo", "github_list_files", "github_read_file", "github_read_files", "github_repo_scan", "fetch_page", "browser"],
  // running code
  ["computer_run", "computer_test", "computer_batch", "sandbox_exec", "computer_job"],
  // a page on the web
  ["fetch_page", "browser", "web_search", "deep_research"],
  // reading a file
  ["computer_read", "github_read_file", "computer_search", "fetch_page"],
  // a screen
  ["browser", "desktop"],
];

export function otherRoutes(failed: string, available: string[], dead: ReadonlySet<string> = new Set()): string[] {
  const have = new Set(available);
  const out: string[] = [];
  for (const g of GROUPS) {
    if (!g.includes(failed)) continue;
    for (const t of g) if (t !== failed && have.has(t) && !dead.has(t) && !out.includes(t)) out.push(t);
  }
  return out.slice(0, 5);
}

export function routesNote(failed: string, available: string[], dead?: ReadonlySet<string>): string {
  const other = otherRoutes(failed, available, dead);
  return other.length ? ` طرق أخرى متاحة لك الآن: ${other.join("، ")}. جرّب واحدة منها بدل الاعتذار.` : "";
}
