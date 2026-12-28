import { sendOnce } from "@/lib/botAppSend";

describe("bot Mini App double taps", () => {
  it("sends one request for two overlapping taps, and a new one afterwards", async () => {
    const running = new Map<string, Promise<unknown>>();
    let calls = 0;
    const send = () => new Promise<number>((r) => setTimeout(() => r(++calls), 5));
    const [a, b] = await Promise.all([sendOnce(running, "offer_accept", { id: "1" }, send), sendOnce(running, "offer_accept", { id: "1" }, send)]);
    expect([a, b, calls]).toEqual([1, 1, 1]);
    expect(await sendOnce(running, "offer_accept", { id: "1" }, send)).toBe(2);
  });

  it("never merges reads or different requests", async () => {
    const running = new Map<string, Promise<unknown>>();
    let calls = 0;
    const send = async () => ++calls;
    await Promise.all([sendOnce(running, "offers", {}, send), sendOnce(running, "offers", {}, send), sendOnce(running, "offer_accept", { id: "1" }, send), sendOnce(running, "offer_accept", { id: "2" }, send)]);
    expect(calls).toBe(4);
  });
});
