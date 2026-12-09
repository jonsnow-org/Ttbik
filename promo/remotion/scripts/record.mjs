// Mobile-viewport screen recording of the live site (free, Playwright). Usage: node record.mjs <site> <path> <input> <outDir>
import { chromium, devices } from "playwright";
import fs from "node:fs";
import { splitInputValues } from "./input-values.mjs";
const [site, path, input, out, lang = "ar", home = "1", rec = "0", interact = "1", action = "", upload = ""] = process.argv.slice(2);
const browser = await chromium.launch();
const ctx = await browser.newContext({
  viewport: { width: 540, height: 960 },
  deviceScaleFactor: 2,
  // Playwright never upscales: the video size MUST equal the viewport, otherwise the page is drawn in the top-left corner of a bigger black frame (picture-in-picture).
  recordVideo: { dir: out, size: { width: 540, height: 960 } },
  locale: lang === "en" ? "en-US" : "ar",
  isMobile: true,
  hasTouch: true,
  userAgent: devices["Pixel 7"].userAgent,
});
const page = await ctx.newPage();
const wait = (ms) => page.waitForTimeout(ms);
const smooth = async (dy, steps = 30) => { for (let i = 0; i < steps; i++) { await page.mouse.wheel(0, dy / steps); await wait(40); } };
if (home !== "0") {
  await page.goto(site + "/", { waitUntil: "domcontentloaded" });
  await wait(2500);
  await smooth(900); await wait(600); await smooth(-900, 15);
}
const q = (rec === "1" ? (path.includes("?") ? "&" : "?") + "rec=1&lang=" + (lang === "en" ? "en" : "ar") : "");
await page.goto(site + path + q, { waitUntil: "domcontentloaded" });
await wait(rec === "1" ? 7000 : 2500);
await smooth(250, 15);
const fieldSelector = "input:visible:not([type=hidden]):not([type=checkbox]):not([type=radio]), textarea:visible";
const values = splitInputValues(input);
const clickAction = async () => {
  if (action) {
    const btn = page.getByRole("button", { name: action, exact: true }).first();
    try {
      // Conditional tool controls can appear only after client hydration and input state updates.
      // Wait for the real accessible control instead of checking count immediately.
      await btn.waitFor({ state: "visible", timeout: 10000 });
    } catch {
      const context = (await page.locator("body").innerText().catch(() => "")).slice(0, 500);
      throw new Error(
        "Required action button not visible after hydration: " + action +
        " | url=" + page.url() + " | page=" + context.replace(/\\s+/g, " ")
      );
    }
    await btn.click({ timeout: 5000 });
    return;
  }
  const btn = page.locator("main button:visible").first();
  if (await btn.count()) await btn.click({ timeout: 3000 }).catch(() => {});
};
try {
  if (interact === "0") {
    // Project videos only scroll; the first button on those pages is usually "Connect Wallet".
  } else {
    if (upload) {
      const fileInput = page.locator('input[type="file"]:visible').first();
      if (!(await fileInput.count())) throw new Error("Required file input not found");
      await fileInput.setInputFiles(upload);
      await wait(1000);
    }
    if (values.length) {
      const fields = page.locator(fieldSelector);
      const fieldCount = await fields.count();
      for (let index = 0; index < Math.min(values.length, fieldCount); index++) {
        const target = fields.nth(index);
        await target.scrollIntoViewIfNeeded();
        const type = await target.getAttribute("type");
        if (type === "date") {
          // Native date inputs require ISO fill; pressSequentially does not reliably dispatch a valid date value.
          await target.fill(values[index]);
        } else {
          await target.click();
          await target.fill("");
          await target.pressSequentially(values[index], { delay: 90 });
        }
        await wait(400);
      }
      if (fieldCount || action) {
        await wait(800);
        await clickAction();
      }
    } else {
      await clickAction();
    }
  }
} catch (e) {
  if (action) throw e;
  console.log("interaction skipped:", e.message);
}
await wait(2000);
await smooth(700); await wait(1600); await smooth(500); await wait(1400);
const v = page.video();
await ctx.close(); await browser.close();
fs.renameSync(await v.path(), `${out}/screen.webm`);
console.log("recorded");
