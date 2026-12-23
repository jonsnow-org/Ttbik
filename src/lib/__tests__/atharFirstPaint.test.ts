import fs from "fs";
import path from "path";

// 2026-12-23: the Athar Mini App stayed on Telegram's loading squares. Measured with the font host hanging: first paint 20 s (0.8 s normally).
// A normal <link rel="stylesheet"> to an outside host blocks the first paint, so the font is added after the page is interactive.
describe("Athar first paint does not wait for an outside host", () => {
  const layout = fs.readFileSync(path.join(__dirname, "../../../athar/web/app/layout.tsx"), "utf8");
  it("has no render-blocking stylesheet link to Google Fonts", () => {
    expect(layout).not.toMatch(/<link[^>]*rel="stylesheet"[^>]*fonts\.googleapis\.com|<link[^>]*fonts\.googleapis\.com[^>]*rel="stylesheet"/);
  });
  it("still loads the Tajawal font, after the page is interactive", () => {
    expect(layout).toMatch(/strategy="afterInteractive"/);
    expect(layout).toContain("family=Tajawal");
  });
  it("keeps a system Arabic fallback so text is readable before the font arrives", () => {
    const css = fs.readFileSync(path.join(__dirname, "../../../athar/web/app/globals.css"), "utf8");
    expect(css).toMatch(/font-family: "Tajawal", system-ui/);
  });
  it("loads Telegram's WebApp script from its own address, not from telegram.org", () => {
    expect(layout).toContain('src="/telegram-web-app.js"');
    expect(layout).not.toContain("https://telegram.org/js/telegram-web-app.js");
    const copy = fs.readFileSync(path.join(__dirname, "../../../athar/web/public/telegram-web-app.js"), "utf8");
    expect(copy).toContain("Telegram.WebApp");
    expect(() => new Function(copy)).not.toThrow();
  });
});
