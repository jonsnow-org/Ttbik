import { visibleShamReply } from "@/lib/shamReplyGuard";

/**
 * What Sham says, decided in Sham's own code (docs/MODEL_CODE_BOUNDARY.md, step 2): the transports (Telegram, the Mini App) only show the result.
 * One place decides, for a finished answer, whether it is words the user may read, a copy of an older answer, a training report, or the model's tool plan written as text.
 */
const TOOL_NAMES = "web_search|fetch_page|deep_research|github_[a-z_]+|memory_save|memory_search|conversation_search|schedule_[a-z]+|connector_api|outreach|mcp_list_tools|mcp_call|sandbox_[a-z_]+|make_media|ask_user|view_image|view_video|run_command|bash";

/** A "final answer" that is really the model's plan of tool calls written as text («… ← sandbox_exec ثم sandbox_write_file.»): it must never reach the user as the answer. */
export function looksLikeShamToolPlan(text: string): boolean {
  const t = String(text || "").trim();
  if (!t || t.length > 600) return false;
  const names = t.match(new RegExp(`\\b(?:${TOOL_NAMES})\\b`, "g")) || [];
  if (!names.length) return false;
  const arrows = /(←|→|->|=>|\bثم\b|\bthen\b|\+)/.test(t);
  const mostlyTools = names.join("").length / t.replace(/\s+/g, "").length > 0.25;
  return arrows || mostlyTools || /^\s*(tool|call|plan|الأداة|أستخدم)\b/i.test(t);
}

export type ShamVisible = {
  /** The text to show (the model's words; the plain notice when the guard blocked them). */
  text: string;
  /** Why the words were blocked: "echo" (copied from an answer to a different question), "report" (a training report), "" (not blocked). */
  blocked: "echo" | "report" | "";
  /** The model's tool plan written as an answer: not an answer, the caller says so honestly. */
  toolPlan: boolean;
};

/** `kind`: "reply" and "text" are the model's words; "ask" is its question to the user (shown as it is, never guarded). */
export function shamVisibleOutput(raw: string, opts: { kind: "reply" | "text" | "ask"; history?: Array<{ q?: string; a?: string }>; request?: string }): ShamVisible {
  if (opts.kind === "ask") return { text: raw, blocked: "", toolPlan: false };
  const vis = visibleShamReply(raw, opts.history, opts.request);
  if (opts.kind === "reply") return { text: vis.blocked || !vis.text ? vis.text : raw, blocked: vis.blocked, toolPlan: false };   // an empty visible text stays empty: the caller says so instead of staying silent
  const text = vis.blocked ? vis.text : raw;
  return { text, blocked: vis.blocked, toolPlan: looksLikeShamToolPlan(text) };
}
