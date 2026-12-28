const generateAny = jest.fn();
const chatAuto = jest.fn();
jest.mock("@/lib/shamStudio", () => ({
  shamGenerateAny: (...a: unknown[]) => generateAny(...a),
  shamChatAuto: (...a: unknown[]) => chatAuto(...a),
  shamChatMemory: jest.fn(),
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
