import { validToolArgs, wireMessages } from "@/lib/openCoderStudio";

describe("validToolArgs (llama-server 500: Failed to parse tool call arguments as JSON)", () => {
  it("keeps valid JSON, stringifies objects", () => {
    expect(validToolArgs('{"a":1}')).toBe('{"a":1}');
    expect(validToolArgs({ a: 1 })).toBe('{"a":1}');
  });
  it("repairs a cut-off or comma-trailing string, else {}", () => {
    expect(JSON.parse(validToolArgs('{"command":"python x.py'))).toEqual({ command: "python x.py" });
    expect(JSON.parse(validToolArgs('{"a":1,}'))).toEqual({ a: 1 });
    expect(validToolArgs("not json at all")).toBe("{}");
    expect(validToolArgs("")).toBe("{}");
    expect(validToolArgs(undefined)).toBe("{}");
  });
  it("is applied to every earlier assistant tool call in the history", () => {
    const w: any[] = wireMessages([
      { role: "user", content: "hi" },
      { role: "assistant", content: "", tool_calls: [{ id: "1", type: "function", function: { name: "computer_run", arguments: '{"command":"ls' } }] },
    ] as any);
    expect(JSON.parse(w[1].tool_calls[0].function.arguments)).toEqual({ command: "ls" });
  });
});
