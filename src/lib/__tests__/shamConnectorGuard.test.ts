import { shamRunTool } from "@/lib/shamExec";

describe("a write on a linked service waits for the user's tap, whoever calls the runner", () => {
  const call = (method: string) => ({ id: "c", type: "function" as const, function: { name: "connector_api", arguments: JSON.stringify({ service: "notion", method, path: "v1/pages" }) } });

  it("refuses POST and DELETE without approval", async () => {
    for (const method of ["POST", "DELETE"]) expect(await shamRunTool(call(method) as never, { chatId: 1, modelId: "sham" } as never)).toContain("only after the user taps");
  });
});
