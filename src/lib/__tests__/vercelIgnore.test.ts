import fs from "fs";
import path from "path";

// 2026-12-22: `media-bot/` (unanchored) in .vercelignore also matched src/app/api/media-bot/, so the media bot webhook was missing from
// production (404) and the bot stopped answering. Every pattern must be anchored to the repository root.
describe(".vercelignore", () => {
  const lines = fs.readFileSync(path.join(__dirname, "../../../.vercelignore"), "utf8").split("\n").map((l) => l.trim()).filter((l) => l && !l.startsWith("#"));
  it("anchors every pattern to the repository root", () => {
    expect(lines.length).toBeGreaterThan(0);
    for (const l of lines) expect(l.startsWith("/")).toBe(true);
  });
  it("never ignores the media bot's web routes", () => {
    expect(fs.existsSync(path.join(__dirname, "../../app/api/media-bot/webhook/route.ts"))).toBe(true);
    expect(lines.some((l) => l.replace(/\/$/, "") === "media-bot")).toBe(false);
  });
});
