// Owner's decision 2026-12-25: the search card's «💬 رسالة» (WhatsApp number or Telegram handle) shows only after both liked each other.
import fs from "fs";
import path from "path";

describe("match bot search card: contact only after a mutual like", () => {
  const src = fs.readFileSync(path.join(__dirname, "..", "matchBotLogic.ts"), "utf8");
  const card = src.slice(src.indexOf("async function buildSearchCard"), src.indexOf("async function buildSearchCard") + 6000);
  it("reads both likes and guards the contact button with them", () => {
    expect(card).toMatch(/fromUserId: viewerId, toUserId: targetUserId/);
    expect(card).toMatch(/fromUserId: targetUserId, toUserId: viewerId/);
    expect(card).toMatch(/if \(likedByViewer && likedViewer && profile\.contactValue\) \{[\s\S]{0,300}kb\.url\("💬 رسالة", contactUrl\)/);
  });
  it("never adds the contact button outside that guard", () => {
    expect((card.match(/kb\.url\("💬 رسالة"/g) || []).length).toBe(1);
  });
});
