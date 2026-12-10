/**
 * Sham's own copy of Nova's XML tool-call rescue (coderXmlToolCalls.ts; Nova is retired, its techniques live on in Sham's code, no import across the boundary).
 * Qwen-family bodies (Qwen3-Coder, Qwen3.5) and several other donors write a tool call in the XML form instead of Sham's JSON line:
 *   <tool_call><function=computer_run><parameter=command>ls -la</parameter></function></tool_call>
 * and a CPU body often stops in the middle of the closing tags (`…</parameter>\n</` or `…</function`). Without this the call never ran: the JSON parser
 * refused it and the engine spent a correction round (or the raw markup reached the user). A call is run only when every parameter it opened was closed
 * (a half-written parameter, e.g. file content cut by the token budget, is never executed), and only for a tool that is really loaded (the caller checks).
 */
import type { ShamToolCall } from "@/lib/shamTypes";

const START = /<tool_call>|<function=/g;

export function rescueShamXmlToolCalls(text: string): { text: string; calls: ShamToolCall[] } {
  const calls: ShamToolCall[] = [];
  if (!/<function=/.test(text)) return { text, calls };
  let out = "";
  let pos = 0;
  START.lastIndex = 0;
  let m: RegExpExecArray | null;
  while ((m = START.exec(text))) {
    const from = m.index;
    if (from < pos) continue;
    // the call runs to its </tool_call>, else to the next call, else to the end of the text
    const closer = text.indexOf("</tool_call>", from);
    const nextOpen = text.indexOf("<tool_call>", from + 1);
    let to = text.length;
    if (closer >= 0) to = closer + "</tool_call>".length;
    if (nextOpen >= 0 && nextOpen < to && (closer < 0 || nextOpen < closer)) to = nextOpen;
    const block = text.slice(from, to);
    const fn = /<function=([\w.-]+)>/.exec(block);
    if (!fn) continue;
    const body = block.slice(fn.index + fn[0].length);
    const opened = (body.match(/<parameter=/g) || []).length;
    const params = [...body.matchAll(/<parameter=([\w.-]+)>([\s\S]*?)<\/parameter>/g)];
    out += text.slice(pos, from);
    pos = to;
    START.lastIndex = to;
    if (params.length !== opened) continue;     // a parameter was cut: never run a half-written call
    const args: Record<string, unknown> = {};
    for (const p of params) {
      const raw = p[2].replace(/^\n/, "").replace(/\n$/, "");
      let v: unknown = raw;
      if (/^(?:-?\d+(?:\.\d+)?|true|false|null|\[[\s\S]*\]|\{[\s\S]*\})$/.test(raw.trim())) { try { v = JSON.parse(raw.trim()); } catch { v = raw; } }
      args[p[1]] = v;
    }
    calls.push({ id: `sham_xml_${calls.length}_${Date.now().toString(36)}`, type: "function", function: { name: fn[1], arguments: JSON.stringify(args) } });
  }
  if (!calls.length && pos === 0) return { text, calls: [] };
  out += text.slice(pos);
  // what a cut left behind: a dangling "</", "</function", "</tool_call"
  out = out.replace(/<\/?(?:tool_call|function|parameter)?[^>\n]{0,12}$/g, "").replace(/\n{3,}/g, "\n\n").trim();
  return { text: out, calls };
}

/** What may be shown to the user while the body is still writing: everything before the first tool-call markup (a complete one, or its start cut mid-token such as "<tool_c"). */
export function hideShamToolMarkup(text: string): string {
  const i = text.search(/<tool_call>|<function=/);
  let out = i >= 0 ? text.slice(0, i) : text;
  const tail = /<[a-z_/=]{0,11}$/.exec(out);
  let cut = i >= 0;
  if (tail && ("<tool_call>".startsWith(tail[0]) || "<function=".startsWith(tail[0]))) { out = out.slice(0, tail.index); cut = true; }
  return cut ? out.trimEnd() : out;
}
