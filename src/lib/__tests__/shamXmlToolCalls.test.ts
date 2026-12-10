import { hideShamToolMarkup, rescueShamXmlToolCalls } from "@/lib/shamXmlToolCalls";
import { brokenCallAttempt, parseShamToolCalls } from "@/lib/shamTools";
import type { ShamTool } from "@/lib/shamTypes";

const t = (name: string, props: string[]): ShamTool => ({ type: "function", function: { name, description: name, parameters: { type: "object", properties: Object.fromEntries(props.map((p) => [p, { type: "string" }])), required: props.slice(0, 1) } } } as ShamTool);
const tools = [t("computer_run", ["command"]), t("github_read_file", ["repo", "path"])];

describe("Sham rescues the Qwen XML tool-call form (Nova's rescue, Sham's own copy)", () => {
  it("reads a complete XML call for a loaded tool, keeps the words around it", () => {
    const r = parseShamToolCalls("أشغّل الأمر.\n<tool_call>\n<function=computer_run>\n<parameter=command>\nls -la\n</parameter>\n</function>\n</tool_call>", tools);
    expect(r.calls).toHaveLength(1);
    expect(r.calls[0].function.name).toBe("computer_run");
    expect(JSON.parse(r.calls[0].function.arguments)).toEqual({ command: "ls -la" });
    expect(r.text).toBe("أشغّل الأمر.");
  });
  it("runs a call whose closers were cut by the answer limit, and normalises the arguments like any Sham call", () => {
    const r = parseShamToolCalls("<tool_call><function=github_read_file><parameter=repo>https://github.com/o/r.git</parameter><parameter=path>a.ts</parameter>\n</", tools);
    expect(r.calls).toHaveLength(1);
    expect(JSON.parse(r.calls[0].function.arguments)).toEqual({ repo: "o/r", path: "a.ts" });
    expect(r.text).toBe("");
  });
  it("never runs a half-written parameter, and the leftover counts as a broken attempt (a correction round, not raw markup to the user)", () => {
    const r = parseShamToolCalls("<tool_call><function=computer_run><parameter=command>rm -rf bu", tools);
    expect(r.calls).toHaveLength(0);
    expect(brokenCallAttempt(r.text)).toBe(true);
  });
  it("ignores tools that are not loaded", () => {
    expect(parseShamToolCalls("<function=delete_everything><parameter=x>1</parameter></function>", tools).calls).toHaveLength(0);
  });
  it("parses JSON-looking parameter values, several calls in one answer", () => {
    const x = rescueShamXmlToolCalls("<function=a><parameter=n>3</parameter><parameter=o>{\"k\":true}</parameter></function><tool_call><function=b><parameter=s>hi</parameter></function></tool_call>");
    expect(x.calls.map((c) => c.function.name)).toEqual(["a", "b"]);
    expect(JSON.parse(x.calls[0].function.arguments)).toEqual({ n: 3, o: { k: true } });
  });
  it("the JSON line Sham is trained on still works unchanged", () => {
    const r = parseShamToolCalls('<tool_call>{"name":"computer_run","arguments":{"command":"pwd"}}</tool_call>', tools);
    expect(r.calls).toHaveLength(1);
  });
  it("hides markup while streaming", () => {
    expect(hideShamToolMarkup("حسناً <tool_call><function=x>")).toBe("حسناً");
    expect(hideShamToolMarkup("حسناً <tool_c")).toBe("حسناً");
    expect(hideShamToolMarkup("نص عادي")).toBe("نص عادي");
  });
});
