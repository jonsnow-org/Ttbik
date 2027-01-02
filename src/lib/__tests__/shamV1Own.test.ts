// Owner 2027-01-02: Sham's real output is shown, poor or not — that is how its progress is seen.
const generate = jest.fn();
const chat = jest.fn();
const memory = jest.fn();
jest.mock("@/lib/shamStudio", () => ({ shamGenerateAny: (...a: unknown[]) => generate(...a), shamChatAuto: (...a: unknown[]) => chat(...a), shamChatMemory: (...a: unknown[]) => memory(...a) }));

import { shamV1Reply, SHAM_NO_ANSWER_USER } from "@/lib/shamV1Reply";

beforeEach(() => { generate.mockReset(); chat.mockReset(); memory.mockReset(); });

it("shows garbled words as they are, without asking again", async () => {
  generate.mockResolvedValue({ type: "text", text: "عاصمة سوريا دكاImplementation" });
  const r = await shamV1Reply("ما عاصمة سوريا", null, true);
  expect(r.text).toBe("عاصمة سوريا دكاImplementation");
  expect(generate).toHaveBeenCalledTimes(1);
  expect(chat).not.toHaveBeenCalled();
});

it("shows a tool call that was never run", async () => {
  generate.mockResolvedValue({ type: "text", text: '<tool_call>{"name":"web_search","arguments":{}}</tool_call>' });
  chat.mockResolvedValue(null);
  const r = await shamV1Reply("ابحث", null, true);
  expect(r.text).toContain("web_search");
  expect(r.said).toBe(true);
});

it("its picture is the answer", async () => {
  generate.mockResolvedValue({ type: "image", b64: "aGk=", text: "ناتجي كما هو" });
  const r = await shamV1Reply("صورة", null, false);
  expect(r.media?.type).toBe("image");
});

it("only says a plain line when nothing at all came back", async () => {
  generate.mockResolvedValue(null);
  chat.mockResolvedValue(null);
  const r = await shamV1Reply("مرحبا", null, false);
  expect(r).toEqual({ text: SHAM_NO_ANSWER_USER, said: false });
});
