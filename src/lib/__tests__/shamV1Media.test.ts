const generateAny = jest.fn();
const chatAuto = jest.fn();
const chatMemory = jest.fn();
jest.mock("@/lib/shamStudio", () => ({
  shamGenerateAny: (...a: unknown[]) => generateAny(...a),
  shamChatAuto: (...a: unknown[]) => chatAuto(...a),
  shamChatMemory: (...a: unknown[]) => chatMemory(...a),
}));
import { shamV1Reply } from "@/lib/shamV1Reply";

describe("Sham 1 reply: the model's own media is the answer", () => {
  beforeEach(() => { generateAny.mockReset(); chatAuto.mockReset(); });

  it("returns the picture the model chose instead of saying nothing understood", async () => {
    generateAny.mockResolvedValueOnce({ type: "image", mime: "image/png", b64: "AAAA" });
    const r = await shamV1Reply("قم بتوليد صورة ارنب", null, false, 52000);
    expect(r.media?.type).toBe("image");
    expect(r.said).toBe(true);
    expect(chatAuto).not.toHaveBeenCalled();
  });

  it("keeps words when the model answers with words", async () => {
    generateAny.mockResolvedValueOnce({ type: "text", text: "أنا شام، كيف أساعدك؟" });
    chatAuto.mockResolvedValueOnce({ type: "text", text: "أهلاً بك، أنا شام." });
    const r = await shamV1Reply("مرحبا", null, false, 52000);
    expect(r.media).toBeUndefined();
    expect(r.text).toBe("أهلاً بك، أنا شام.");
  });

  it("falls back to the plain sample's words when the calm chain gives none", async () => {
    generateAny.mockResolvedValueOnce({ type: "text", text: "عاصمة فرنسا هي باريس." });
    chatAuto.mockResolvedValue(null);
    generateAny.mockResolvedValue(null);
    const r = await shamV1Reply("ما عاصمة فرنسا", null, false, 52000);
    expect(r.text).toBe("عاصمة فرنسا هي باريس.");
  });

  it("shows Sham's own statement about media it could not make, not scattered words", async () => {
    generateAny.mockResolvedValueOnce({ type: "notice", text: "لا يمكن توليد فيديو من هذه النقطة" });
    expect((await shamV1Reply("اعطني فديو ارنب", null, false, 52000)).text).toBe("لا يمكن توليد فيديو من هذه النقطة");
    generateAny.mockResolvedValueOnce({ type: "error", reason: "noise_image", text: "خرجت الصورة ضجيجًا" });
    expect((await shamV1Reply("اريد صورة ارنب", null, false, 52000)).text).toBe("خرجت الصورة ضجيجًا");
    expect(chatAuto).not.toHaveBeenCalled();
  });
});

describe("Sham 1: each user has their own workspace key", () => {
  const before = process.env.CRON_SECRET;
  beforeEach(() => { generateAny.mockReset(); chatAuto.mockReset(); });
  afterAll(() => { process.env.CRON_SECRET = before; });
  const mem = (chatKey: string) => ({ chatKey, history: [], summary: "", facts: {} }) as never;
  const header = async (chatKey: string | null) => {
    generateAny.mockResolvedValueOnce({ type: "image", mime: "image/png", b64: "AAAA" });
    await shamV1Reply("صورة قط", chatKey ? mem(chatKey) : null, false, 52000);
    return String(generateAny.mock.calls.at(-1)?.[0]).match(/^\[\[sham sid=([a-f0-9]{32})\]\]\nصورة قط$/)?.[1] || "";
  };

  it("sends a stable hex key per chat, different between chats, and none without a secret or a chat", async () => {
    process.env.CRON_SECRET = "test-only-secret";
    const a = await header("bot:1");
    expect(a).toHaveLength(32);
    expect(await header("bot:1")).toBe(a);
    expect(await header("bot:2")).not.toBe(a);
    expect(await header(null)).toBe("");
    process.env.CRON_SECRET = "";
    expect(await header("bot:1")).toBe("");
  });
});

describe("Sham 1: an earlier answer is not copied to a new message", () => {
  const history = [{ q: "ماهي عاصمة ايطاليا", a: "عاصمة ايطاليا هي بوخارست." }];
  const mem = { chatKey: "bot:1", history, summary: "", facts: {} } as never;
  beforeEach(() => { generateAny.mockReset(); chatAuto.mockReset(); chatMemory.mockReset(); });
  const ask = async (text: string) => {
    generateAny.mockResolvedValueOnce({ type: "text", text: "" });
    chatMemory.mockResolvedValueOnce({ type: "text", text: "عاصمة ايطاليا هي بوخارست." });
    chatAuto.mockResolvedValueOnce({ type: "text", text: "عاصمة إيطاليا هي روما." });
    return (await shamV1Reply(text, mem, false, 52000)).text;
  };

  it("asks again without history when the user's correction gets the old answer", async () => {
    expect(await ask("لا غير صحيح بوخارست هي عاصمة رومانيا")).toBe("عاصمة إيطاليا هي روما.");
  });

  it("keeps the same answer to the same question", async () => {
    expect(await ask("ماهي عاصمة ايطاليا")).toBe("عاصمة ايطاليا هي بوخارست.");
    expect(chatAuto).not.toHaveBeenCalled();
  });
});
