// Sharp mobile screen recording of the live site for promo videos (free, Playwright + Chrome DevTools screencast).
// Usage: node record.mjs <site> <path> <input> <outDir> [lang] [home] [rec] [interact] [action] [upload] [minSec]
//
// 2026-12-16 (the owner called the videos poor):
// - frames come from the DevTools screencast at the device pixel ratio (1080x1920 JPEG), not Playwright's 540x960 VP8 video, so text is sharp;
// - recording-only clean-up hides ads, price tickers, sponsored banners, sticky bars and pop-ups, so the video shows the tool and nothing else;
// - the camera stays on the tool: it never scrolls into "other tools", the embed code or the FAQ, and it holds on the result;
// - the recording lasts at least minSec (the narration length), so the screen never runs out before the voice.
// Playwright's own video is still recorded as a fallback when the screencast yields too few frames.
import { chromium, devices } from "playwright";
import fs from "node:fs";
import pathLib from "node:path";
import { splitInputValues } from "./input-values.mjs";

const [site, path, input, out, lang = "ar", home = "1", rec = "0", interact = "1", action = "", upload = "", minSecArg = "0"] = process.argv.slice(2);
const minSec = Math.max(0, Number(minSecArg) || 0);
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

// Recording-only clean-up: runs in every page before its own scripts and keeps running, because ads arrive late.
await ctx.addInitScript(() => {
  const STOP_HEADINGS = /(ضمّن هذه الأداة|ضمن هذه الأداة|أدوات مجانية أخرى|استكشف أيضاً|استكشف أيضا|أسئلة شائعة|شارك الصفحة|More free tools|Embed this tool|Frequently asked)/;
  const css = `
    iframe, ins, [rel~="sponsored"], a[href$="/advertise"], a[href*="/advertise?"], [aria-label*="شريط أسعار"],
    [id*="adsterra" i], [class*="adsterra" i], [data-ad], [data-ads] { display: none !important; }
    html { scroll-behavior: auto !important; }
    *::-webkit-scrollbar { display: none !important; }
  `;
  const hide = (el) => { if (el && el.style && el !== document.body && el.tagName !== "MAIN") el.style.setProperty("display", "none", "important"); };
  const clean = () => {
    if (!document.head || !document.body) return;
    if (!document.getElementById("__rec_css")) {
      const s = document.createElement("style"); s.id = "__rec_css"; s.textContent = css; document.head.appendChild(s);
    }
    // The ticker block under the header (advertise strip + gold/currency prices) and paid banners.
    document.querySelectorAll('a[href$="/advertise"], a[href$="/markets"][aria-label], a[href$="/en/markets"][aria-label]').forEach((a) => {
      const box = a.closest("div.relative") || a.parentElement;
      if (box && !box.querySelector("main, h1, form, input")) hide(box); else hide(a);
    });
    // Ad slots: the "Advertisement · إعلان" label and its slot.
    document.querySelectorAll("p, span").forEach((el) => {
      if (el.children.length === 0 && /^\s*(Advertisement\s*·\s*إعلان|إعلان\s*·\s*Advertisement)\s*$/.test(el.textContent || "")) {
        hide(el.parentElement && el.parentElement.parentElement ? el.parentElement.parentElement : el.parentElement);
      }
    });
    // Every fixed bar at the bottom (sticky ad, "open in the bot" bar, cookie notices) and every full-screen pop-up.
    for (const el of document.body.querySelectorAll("*")) {
      const cs = getComputedStyle(el);
      if (cs.position !== "fixed") continue;
      const r = el.getBoundingClientRect();
      if (r.height <= 0) continue;
      const bottomBar = r.bottom >= window.innerHeight - 2 && r.top > window.innerHeight * 0.5;
      const overlay = r.width >= window.innerWidth * 0.9 && r.height >= window.innerHeight * 0.8;
      if (bottomBar || overlay) hide(el);
    }
    // The furthest the camera may go: the first "more tools / embed / FAQ / share" heading.
    let stop = 0;
    for (const h of document.querySelectorAll("h2, h3, h4, summary")) {
      if (STOP_HEADINGS.test(h.textContent || "")) { const y = h.getBoundingClientRect().top + window.scrollY; if (!stop || y < stop) stop = y; }
    }
    window.__recStop = stop;
  };
  document.addEventListener("DOMContentLoaded", clean);
  setInterval(clean, 400);
});

const page = await ctx.newPage();
const wait = (ms) => page.waitForTimeout(ms);
const warn = (msg) => console.warn("::warning::record.mjs: " + msg);

// The lowest scrollY the camera may reach: the stop heading minus 55% of the screen, so it never shows in the upper half.
const maxScroll = async () => page.evaluate(() => {
  const vh = window.innerHeight, doc = Math.max(0, document.documentElement.scrollHeight - vh);
  const stop = window.__recStop || 0;
  return Math.max(0, stop ? Math.min(doc, stop - vh * 0.55) : doc);
}).catch(() => 0);
// Eased scroll to an absolute position, clamped to the tool area.
const scrollTo = async (y, ms = 1100) => {
  const limit = await maxScroll();
  const target = Math.max(0, Math.min(y, limit));
  await page.evaluate(async ({ target, ms }) => {
    const from = window.scrollY, d = target - from, t0 = performance.now();
    if (Math.abs(d) < 2) return;
    await new Promise((res) => {
      const step = (now) => {
        const k = Math.min(1, (now - t0) / ms), e = k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2;
        window.scrollTo(0, from + d * e);
        if (k < 1) requestAnimationFrame(step); else res();
      };
      requestAnimationFrame(step);
    });
  }, { target, ms }).catch(() => {});
  await wait(120);
};
const scrollBy = async (dy, ms) => scrollTo((await page.evaluate(() => window.scrollY).catch(() => 0)) + dy, ms);
// Bring an element to a given height on the screen (0 = top), never past the tool area.
const focusOn = async (loc, at = 0.38, ms = 900) => {
  const y = await loc.evaluate((el, at) => el.getBoundingClientRect().top + window.scrollY - window.innerHeight * at, at).catch(() => null);
  if (y !== null) await scrollTo(y, ms);
};

// ---- 1. open the page (the home page first only for the old project episodes that asked for it) ----
if (home !== "0" && rec !== "1") {
  await page.goto(site + "/", { waitUntil: "domcontentloaded" }).catch(() => {});
  await wait(1500);
}
const q = (rec === "1" ? (path.includes("?") ? "&" : "?") + "rec=1&lang=" + (lang === "en" ? "en" : "ar") : "");
await page.goto(site + path + q, { waitUntil: "domcontentloaded" });
await page.waitForLoadState("networkidle", { timeout: 12000 }).catch(() => {});
await wait(rec === "1" ? 5000 : 1800);
await page.evaluate(() => window.scrollTo(0, 0)).catch(() => {});
await wait(500);
await page.screenshot({ path: pathLib.join(out, "first.png") }).catch(() => {});

// ---- 2. start the sharp screencast ----
const framesDir = pathLib.join(out, "frames");
fs.mkdirSync(framesDir, { recursive: true });
const frames = [];
let cdp = null;
try {
  cdp = await ctx.newCDPSession(page);
  cdp.on("Page.screencastFrame", ({ data, metadata, sessionId }) => {
    const file = pathLib.join(framesDir, `f${String(frames.length).padStart(5, "0")}.jpg`);
    fs.writeFileSync(file, Buffer.from(data, "base64"));
    frames.push({ file, t: Number(metadata.timestamp) || Date.now() / 1000 });
    cdp.send("Page.screencastFrameAck", { sessionId }).catch(() => {});
  });
  await cdp.send("Page.startScreencast", { format: "jpeg", quality: 90, maxWidth: 1080, maxHeight: 1920, everyNthFrame: 1 });
} catch (e) {
  warn("screencast unavailable, using the Playwright video: " + String(e.message || e).split("\n")[0]);
  cdp = null;
}
const t0 = Date.now();

// ---- 3. show the tool: title, then the form, typing, the action, the result ----
const fieldSelector = "main input:visible:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=file]), main textarea:visible";
const anyFieldSelector = "input:visible:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=file]), textarea:visible";
const values = splitInputValues(input);

const safeClick = async (loc, label, timeout = 4000) => {
  await focusOn(loc, 0.45, 600);
  try {
    await loc.click({ timeout });
    return true;
  } catch (pointerError) {
    const enabled = await loc.isEnabled().catch(() => false);
    if (enabled) {
      const activated = await loc.evaluate((el) => { el.click(); return true; }).catch(() => false);
      if (activated) { warn(label + ": pointer click was blocked; activated the control directly"); return true; }
    }
    warn(label + ": click skipped (" + String(pointerError.message || pointerError).split("\n")[0] + ")");
    return false;
  }
};
const clickAction = async () => {
  if (action) {
    const btn = page.getByRole("button", { name: action, exact: true }).first();
    try { await btn.waitFor({ state: "visible", timeout: 10000 }); }
    catch { warn("action button not visible after hydration, skipping click: " + action + " | url=" + page.url()); return false; }
    return safeClick(btn, "action button \"" + action + "\"", 5000);
  }
  const btn = page.locator("main button:visible").first();
  if (await btn.count()) return safeClick(btn, "first main button", 3000);
  return false;
};

await wait(1300); // hold on the title: the first thing people see
try {
  if (interact !== "0") {
    if (upload) {
      const fileInput = page.locator('input[type="file"]').first();
      if (await fileInput.count()) await fileInput.setInputFiles(upload);
      else warn("file input not found, skipping upload: " + upload);
      await wait(900);
    }
    let fields = page.locator(fieldSelector);
    if (!(await fields.count())) fields = page.locator(anyFieldSelector);
    const fieldCount = await fields.count();
    const typed = Math.min(values.length, fieldCount);
    if (fieldCount) { await focusOn(fields.first(), 0.3, 1000); await wait(400); }
    for (let index = 0; index < typed; index++) {
      const target = fields.nth(index);
      await focusOn(target, 0.36, 500);
      const type = await target.getAttribute("type");
      if (type === "date") {
        await target.fill(values[index]);
      } else {
        await target.click({ timeout: 3000 }).catch(() => target.focus().catch(() => {}));
        await target.fill("");
        await target.pressSequentially(values[index], { delay: 85 });
      }
      await wait(420);
    }
    if (fieldCount || action) {
      await wait(450);
      await clickAction();
    } else if (!values.length) {
      await clickAction();
    }
    await wait(1500);
    // Follow the result: put the last edited field near the top so what appeared under it fills the screen.
    if (typed > 0) await focusOn(fields.nth(typed - 1), 0.16, 1300);
    else await scrollBy(380, 1300);
  } else {
    // Project pages: the first button there is usually "Connect Wallet", so the camera only glides.
    await scrollBy(420, 1600);
  }
} catch (e) {
  warn("interaction skipped: " + String(e.message || e).split("\n")[0]);
}

// ---- 4. hold on the result; drift slowly inside the tool area until the narration is covered ----
await wait(2200);
let dir = 1;
while ((Date.now() - t0) / 1000 < minSec + 0.5) {
  await scrollBy(dir * 140, 2200);
  await wait(1600);
  dir = -dir;
}

// ---- 5. stop and write the frame list ----
const endTs = Date.now() / 1000;
if (cdp) await cdp.send("Page.stopScreencast").catch(() => {});
await wait(300);
const v = page.video();
await ctx.close(); await browser.close();
fs.renameSync(await v.path(), `${out}/screen.webm`);
if (frames.length >= 20) {
  const lines = ["ffconcat version 1.0"];
  for (let i = 0; i < frames.length; i++) {
    const next = i + 1 < frames.length ? frames[i + 1].t : Math.max(frames[i].t + 0.05, endTs);
    lines.push(`file '${pathLib.basename(frames[i].file)}'`);
    lines.push(`duration ${Math.max(0.01, Math.min(6, next - frames[i].t)).toFixed(3)}`);
  }
  // the concat demuxer needs the last file listed twice for its duration to count
  lines.push(`file '${pathLib.basename(frames[frames.length - 1].file)}'`);
  fs.writeFileSync(pathLib.join(framesDir, "list.ffconcat"), lines.join("\n") + "\n");
  console.log(`recorded ${frames.length} sharp frames over ${((Date.now() - t0) / 1000).toFixed(1)}s`);
} else {
  warn(`screencast gave only ${frames.length} frames; the Playwright video will be used`);
  console.log("recorded (fallback video)");
}
