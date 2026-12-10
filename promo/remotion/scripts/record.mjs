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
const warn = (msg) => console.warn("::warning::record.mjs: " + msg);

// Fixed/sticky overlays (the mobile sticky bottom ad, the sticky header) can cover a control after Playwright
// scrolls it to the nearest viewport edge, so a normal pointer click times out ("intercepts pointer events").
// Recording-only: close the dismissible sticky bottom ad, centre the target in the free area between overlays,
// and if a pointer click is still blocked, activate the control directly in the page.
const dismissStickyBottomAd = async () => {
  for (const name of ["إغلاق الإعلان", "Close ad"]) {
    const close = page.getByRole("button", { name, exact: true }).first();
    if (await close.isVisible().catch(() => false)) {
      await close.click({ timeout: 2000 }).catch(() => {});
      await wait(300);
    }
  }
};
const overlayInsets = () => page.evaluate(() => {
  const vh = window.innerHeight;
  let top = 0, bottom = 0;
  for (const el of document.body.querySelectorAll("*")) {
    const cs = getComputedStyle(el);
    if (cs.position !== "fixed" && cs.position !== "sticky") continue;
    if (cs.visibility === "hidden" || cs.display === "none" || Number(cs.opacity) === 0) continue;
    const r = el.getBoundingClientRect();
    if (r.height <= 0 || r.width < window.innerWidth * 0.5) continue;
    if (r.top <= 1 && r.bottom > top && r.bottom < vh / 2) top = r.bottom;
    if (r.bottom >= vh - 1 && vh - r.top > bottom && r.top > vh / 2) bottom = vh - r.top;
  }
  return { top, bottom, vh };
}).catch(() => ({ top: 0, bottom: 0, vh: 960 }));
const centerInFreeArea = async (loc) => {
  const { top, bottom, vh } = await overlayInsets();
  await loc.evaluate((el, box) => {
    const r = el.getBoundingClientRect();
    const freeMiddle = box.top + (box.vh - box.top - box.bottom) / 2;
    window.scrollBy(0, r.top + r.height / 2 - freeMiddle);
  }, { top, bottom, vh }).catch(() => {});
  await wait(250);
};
const safeClick = async (loc, label, timeout = 4000) => {
  await dismissStickyBottomAd();
  await centerInFreeArea(loc);
  try {
    await loc.click({ timeout });
    return true;
  } catch (pointerError) {
    const enabled = await loc.isEnabled().catch(() => false);
    if (enabled) {
      const activated = await loc.evaluate((el) => { el.click(); return true; }).catch(() => false);
      if (activated) {
        warn(label + ": pointer click was blocked by an overlay; activated the control directly");
        return true;
      }
    }
    warn(label + ": click skipped (" + String(pointerError.message || pointerError).split("\n")[0] + ")");
    return false;
  }
};
const clickAction = async () => {
  if (action) {
    const btn = page.getByRole("button", { name: action, exact: true }).first();
    try {
      // Conditional tool controls can appear only after client hydration and input state updates.
      // Wait for the real accessible control instead of checking count immediately.
      await btn.waitFor({ state: "visible", timeout: 10000 });
    } catch {
      // A missing action button must not fail the whole video: skip this step with a warning.
      warn("action button not visible after hydration, skipping click: " + action + " | url=" + page.url());
      return;
    }
    await safeClick(btn, "action button \"" + action + "\"", 5000);
    return;
  }
  const btn = page.locator("main button:visible").first();
  if (await btn.count()) await safeClick(btn, "first main button", 3000);
};
try {
  if (interact === "0") {
    // Project videos only scroll; the first button on those pages is usually "Connect Wallet".
  } else {
    if (upload) {
      const fileInput = page.locator('input[type="file"]:visible').first();
      if (await fileInput.count()) {
        await fileInput.setInputFiles(upload);
      } else {
        warn("file input not found, skipping upload: " + upload);
      }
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
          await safeClick(target, "input field " + index);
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
  // Interaction problems never abort the recording; the episode still renders with the scroll footage.
  warn("interaction skipped: " + String(e.message || e).split("\n")[0]);
}
await wait(2000);
await smooth(700); await wait(1600); await smooth(500); await wait(1400);
const v = page.video();
await ctx.close(); await browser.close();
fs.renameSync(await v.path(), `${out}/screen.webm`);
console.log("recorded");
