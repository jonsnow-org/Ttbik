// One designed image per free tool for the public channel (public/promo/tools/<slug>.jpg + manifest.json):
// the tool's name and promise on the right, the real page (live screenshot, ads hidden) in a phone on the left.
// Before 2026-12-16 every tool post showed the same generic site preview. Run from promo/remotion:
//   node scripts/tool-cards.mjs <site> <outDir>
import { chromium, devices } from "playwright";
import fs from "node:fs";
import path from "node:path";
import { cleanPage } from "./clean-page.mjs";

const [site = "https://ttbik-gate.jonsnowx1r.workers.dev", out = "../../public/promo/tools"] = process.argv.slice(2);
fs.mkdirSync(out, { recursive: true });

// The tool list is the site's own (src/lib/freeTools.ts): href, title, desc.
const src = fs.readFileSync(new URL("../../../src/lib/freeTools.ts", import.meta.url), "utf8");
const tools = [...src.matchAll(/href:\s*"([^"]+)",\s*\n\s*cat:\s*"[^"]*",\s*\n\s*title:\s*"([^"]+)",\s*\n\s*desc:\s*"([^"]+)"/g)]
  .map(([, href, title, desc]) => ({ href, title, desc }))
  .filter((t) => !t.href.startsWith("/bashar"));
if (tools.length < 10) throw new Error(`parsed only ${tools.length} tools from freeTools.ts`);
const only = (process.env.ONLY || "").split(",").map((s) => s.trim()).filter(Boolean);

export const slugOf = (href) => href.replace(/^\/+/, "").replace(/\//g, "-");
const font = "data:font/ttf;base64," + fs.readFileSync(new URL("../public/Cairo.ttf", import.meta.url)).toString("base64");
const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
const split = (title) => {
  const m = title.match(/^(\p{Extended_Pictographic}️?)\s*(.*)$/u);
  const [name, tag] = (m ? m[2] : title).split(/\s+—\s+/);
  return { emoji: m ? m[1] : "🛠", name: name.trim(), tag: (tag || "").trim() };
};

const card = ({ emoji, name, tag, desc, shot }) => `<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><style>
@font-face { font-family: Cairo; src: url(${font}); font-weight: 200 1000; }
* { box-sizing: border-box; margin: 0; padding: 0; }
html, body { width: 1080px; height: 1080px; overflow: hidden; }
body { font-family: Cairo, "Noto Color Emoji", sans-serif; color: #fff; direction: rtl; }
.card { position: relative; width: 1080px; height: 1080px; overflow: hidden; background: radial-gradient(120% 90% at 90% 0%, #17406f 0%, #0b2140 48%, #061224 100%); }
.glow { position: absolute; border-radius: 50%; filter: blur(120px); }
.brand { position: absolute; top: 60px; right: 64px; display: flex; align-items: center; gap: 14px; font-weight: 900; font-size: 38px; }
.brand i { width: 50px; height: 50px; border-radius: 15px; background: linear-gradient(135deg,#0ea5e9,#0284c7); display: inline-flex; align-items: center; justify-content: center; }
.free { position: absolute; top: 64px; left: 64px; font-weight: 800; font-size: 26px; color: #071426; background: #FFC83D; padding: 4px 24px 10px; border-radius: 999px; }
.text { position: absolute; top: 190px; right: 64px; width: 560px; }
.emo { width: 118px; height: 118px; border-radius: 32px; background: rgba(255,255,255,.08); border: 2px solid rgba(255,255,255,.16); display: flex; align-items: center; justify-content: center; font-size: 66px; }
h1 { margin-top: 30px; font-weight: 1000; font-size: ${name.length > 22 ? 56 : name.length > 14 ? 64 : 74}px; line-height: 1.18; display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
.tag { margin-top: 10px; font-weight: 800; font-size: 34px; color: #FFC83D; }
p { margin-top: 22px; font-weight: 600; font-size: 31px; line-height: 1.6; color: rgba(255,255,255,.82); display: -webkit-box; -webkit-line-clamp: 4; -webkit-box-orient: vertical; overflow: hidden; }
.chips { position: absolute; bottom: 70px; right: 64px; display: flex; gap: 14px; }
.chip { font-weight: 800; font-size: 26px; background: rgba(255,255,255,.08); border: 2px solid rgba(255,255,255,.18); padding: 4px 20px 10px; border-radius: 999px; }
.phone { position: absolute; left: 64px; top: 170px; width: 360px; height: 760px; border-radius: 48px; padding: 12px; background: linear-gradient(160deg,#2b3446,#0b0f18 60%,#1d2433);
  box-shadow: 0 40px 90px rgba(0,0,0,.6); transform: rotate(-4deg); }
.phone .s { width: 100%; height: 100%; border-radius: 38px; overflow: hidden; background: #fff url(${shot}) top center / 100% auto no-repeat; }
.phone .n { position: absolute; top: 22px; left: 50%; margin-left: -45px; width: 90px; height: 20px; border-radius: 12px; background: #0b0f18; }
</style></head><body><div class="card">
<div class="glow" style="width:560px;height:560px;background:rgba(255,200,61,.16);left:-180px;bottom:-200px"></div>
<div class="glow" style="width:560px;height:560px;background:rgba(16,185,150,.14);right:-200px;top:-220px"></div>
<div class="brand"><i><svg viewBox="0 0 24 24" width="34" height="34" fill="none"><path d="M8 15.5 14.8 8.7a1.6 1.6 0 0 1 2.3 2.3L10.3 17.8a1.9 1.9 0 0 1-1.3.55H7v-2a1.9 1.9 0 0 1 .55-1.33Z" stroke="white" stroke-width="1.6" stroke-linejoin="round"/><path d="M13 10.5l2.3 2.3" stroke="white" stroke-width="1.6" stroke-linecap="round"/></svg></i>شام AI</div>
<div class="free">أداة مجانية</div>
<div class="text"><div class="emo">${emoji}</div><h1>${esc(name)}</h1>${tag ? `<div class="tag">${esc(tag)}</div>` : ""}<p>${esc(desc)}</p></div>
<div class="chips"><div class="chip">مجانية</div><div class="chip">بلا تسجيل</div><div class="chip">تعمل من الهاتف</div></div>
<div class="phone"><div class="s"></div><div class="n"></div></div>
</div></body></html>`;

const browser = await chromium.launch();
const shotCtx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, locale: "ar", userAgent: devices["Pixel 7"].userAgent });
await shotCtx.addInitScript(cleanPage);
const shotPage = await shotCtx.newPage();
const cardPage = await browser.newPage({ viewport: { width: 1080, height: 1080 } });
const manifest = {};
for (const t of tools) {
  const slug = slugOf(t.href);
  if (only.length && !only.includes(slug)) continue;
  try {
    await shotPage.goto(site + t.href, { waitUntil: "domcontentloaded", timeout: 45000 });
    await shotPage.waitForLoadState("networkidle", { timeout: 12000 }).catch(() => {});
    await shotPage.waitForTimeout(1500);
    await shotPage.evaluate(() => window.scrollTo(0, 0));
    const shot = "data:image/jpeg;base64," + (await shotPage.screenshot({ type: "jpeg", quality: 85 })).toString("base64");
    await cardPage.setContent(card({ ...split(t.title), desc: t.desc, shot }), { waitUntil: "load" });
    await cardPage.evaluate(() => document.fonts.ready);
    await cardPage.waitForTimeout(250);
    await cardPage.screenshot({ path: path.join(out, `${slug}.jpg`), type: "jpeg", quality: 86 });
    manifest[t.href] = `/promo/tools/${slug}.jpg`;
    console.log("card", slug);
  } catch (e) {
    console.warn(`::warning::tool card skipped for ${t.href}: ${String(e.message || e).split("\n")[0]}`);
  }
}
await browser.close();
// Merge with cards made earlier, so a run that skipped a page keeps that page's older card.
const mf = path.join(out, "manifest.json");
const prev = fs.existsSync(mf) ? JSON.parse(fs.readFileSync(mf, "utf8")) : {};
fs.writeFileSync(mf, JSON.stringify({ ...prev, ...manifest }, null, 2) + "\n");
console.log(`tool cards: ${Object.keys(manifest).length} of ${tools.length}`);
