import { shamToolConversation } from "@/lib/shamTools";

describe("web results in the prompt", () => {
  const messages = [
    { role: "user", content: "ابحث" },
    { role: "tool", name: "fetch_page", content: "p".repeat(9000) },
    { role: "tool", name: "github_read_files", content: "g".repeat(9000) },
  ] as never[];
  it("bounds pages and searches, and leaves code reading at its own limit", () => {
    const out = shamToolConversation(messages, [], { turns: 40, turnChars: 4000, maxChars: 48000, toolChars: 6000, webChars: 3000, clock: false });
    expect(out.match(/p+/g)!.reduce((a, b) => Math.max(a, b.length), 0)).toBe(3000);
    expect(out.match(/g{100,}/)![0].length).toBe(6000);
  });
});
