jest.mock("@/lib/shamExec", () => ({
  shamTakePending: jest.fn(), shamRunTool: jest.fn(), qalamToolContext: jest.fn(async () => ({})), shamNeedsOk: () => false, shamSavePending: jest.fn(), shamConfirmText: () => "?",
}));
jest.mock("@/lib/qalamHands", () => ({ qalamToolsOn: () => true, qalamWithHands: jest.fn(async () => ({ ok: true, reply: "تم", step: 1, totalMs: 1 })) }));

import { qalamHandleApproval } from "@/lib/qalamRun";
import * as E from "@/lib/shamExec";
import { qalamWithHands } from "@/lib/qalamHands";

const call = { function: { name: "connector_api", arguments: "{}" }, qalam: { text: "انشر", stream: [1, 2] } };

describe("the tap on a write Qalam asked about", () => {
  const sent: string[] = [], edits: string[] = [];
  const bot = { api: { sendMessage: async (_: number, t: string) => { sent.push(t); } } };
  const tap = (kind: string) => qalamHandleApproval(bot, { chatId: 7, kind, id: "x", db: {} as never }, async (t) => { edits.push(t); });
  beforeEach(() => { jest.clearAllMocks(); sent.length = 0; edits.length = 0; (E.shamTakePending as jest.Mock).mockResolvedValue(call); (E.shamRunTool as jest.Mock).mockResolvedValue("HTTP 200"); });

  it("runs it once and Qalam goes on from the result", async () => {
    await tap("qlmok");
    expect(E.shamRunTool).toHaveBeenCalledWith(call, {}, true);
    expect((qalamWithHands as jest.Mock).mock.calls[0][1].resume).toEqual({ stream: [1, 2], result: "HTTP 200", ok: true });
    expect(sent).toEqual(["تم"]);
  });

  it("runs nothing when the user cancels", async () => {
    await tap("qlmno");
    expect(E.shamRunTool).not.toHaveBeenCalled();
    expect(edits[0]).toContain("ألغيتَ");
  });
});
