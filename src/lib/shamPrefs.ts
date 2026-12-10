// The user's confirmation policy (Nova's `coderPrefs`, kept after Nova): for each category of consequential action the user chose in the Mini App ask / allow / deny,
// optionally for one repository and one context. The Mini App writes them to `coder_permission_prefs` (one table for every model, keyed by the chat's account key); Sham's engine
// reads that same table, so a switch in the app now changes what Sham Pro does. With no rule Sham keeps its standing behaviour (SHAM_NEEDS_OK asks, the rest runs).
import type { ShamToolCall } from "@/lib/shamTypes";
import type { Db } from "@/lib/shamDb";

export type Category = "delete" | "main" | "force" | "deploy" | "settings" | "release" | "external" | "edit" | "merge";
export type Policy = "ask" | "allow" | "deny";
export type Context = "interactive" | "scheduled";
export type PrefRule = { category: Category; repo: string; context: Context | "*"; policy: Policy };
export const CATEGORIES: Category[] = ["delete", "main", "force", "deploy", "settings", "release", "external", "edit", "merge"];
export const CATEGORY_AR: Record<Category, string> = {
  delete: "الحذف", main: "الدفع/الدمج إلى الفرع الأساسي", force: "الدفع القسري", deploy: "سير عمل ينشر", settings: "إعدادات المستودع",
  release: "نشر إصدار", external: "الكتابة في الخدمات المربوطة", edit: "التعديل (ملفات وفروع وطلبات دمج وتعليقات)", merge: "دمج طلب دمج",
};
const isCategory = (x: unknown): x is Category => CATEGORIES.includes(x as Category);
const isPolicy = (x: unknown): x is Policy => x === "ask" || x === "allow" || x === "deny";
const REPO_RX = /^[\w.-]+\/[\w.-]+$/;
const normRepo = (repo: unknown): string => { const r = String(repo || "").trim(); return r && r !== "*" && REPO_RX.test(r) ? r.toLowerCase() : "*"; };

const EDIT = new Set(["computer_publish", "sandbox_push", "github_create_branch", "github_write_files", "github_edit_file", "github_create_pr", "github_create_issue", "github_comment"]);

/** The category a Sham tool call belongs to, or "" when no user rule applies to it. */
export function shamCategoryOf(call: ShamToolCall): Category | "" {
  const n = call.function.name;
  let a: Record<string, unknown> = {};
  try { a = JSON.parse(call.function.arguments || "{}") as Record<string, unknown>; } catch { /* no args */ }
  if (/^github_delete_(files|branch|release)$/.test(n)) return "delete";
  if (n === "github_merge_pr") return "merge";
  if (n === "github_run_workflow") return "deploy";
  if (n === "github_create_release") return a.draft === true ? "edit" : "release";
  if (EDIT.has(n)) return "edit";
  if (n === "mcp_call") return "external";
  if (n === "outreach") return String(a.action) === "send" ? "external" : "";
  if (n === "connector_api" || n === "http_request") return /^(GET|HEAD)$/i.test(String(a.method || "GET")) ? "" : "external";
  return "";
}

export function pickRule(rules: PrefRule[], category: Category, repo: string, context: Context): PrefRule | null {
  const r = normRepo(repo);
  let best: PrefRule | null = null;
  let score = -1;
  for (const x of rules) {
    if (x.category !== category) continue;
    const repoHit = x.repo === "*" ? 0 : x.repo === r ? 2 : -1;
    const ctxHit = x.context === "*" ? 0 : x.context === context ? 1 : -1;
    if (repoHit < 0 || ctxHit < 0) continue;
    if (repoHit + ctxHit > score) { score = repoHit + ctxHit; best = x; }
  }
  return best;
}

/** "deny" | "allow" | "ask" from the user's most specific rule, or "default" (no rule: Sham's standing behaviour). */
export function shamPolicyFor(call: ShamToolCall, rules: PrefRule[], context: Context = "interactive"): { policy: Policy | "default"; category: Category | "" } {
  const category = shamCategoryOf(call);
  if (!category || !rules.length) return { policy: "default", category };
  let repo = "*";
  try { repo = normRepo((JSON.parse(call.function.arguments || "{}") as { repo?: unknown }).repo); } catch { /* none */ }
  const rule = pickRule(rules, category, repo, context);
  return { policy: rule ? rule.policy : "default", category };
}

/** The user's rules for this account (the key the Mini App wrote them under). A missing table or database means no rules. */
export async function loadShamPrefs(db: Db, accountKey: string | undefined): Promise<PrefRule[]> {
  if (!accountKey) return [];
  try {
    const rows = await db.query<PrefRule>(`SELECT category, repo, context, policy FROM coder_permission_prefs WHERE chat_key = $1`, accountKey);
    return rows.filter((r) => isCategory(r.category) && isPolicy(r.policy));
  } catch {
    return [];
  }
}
