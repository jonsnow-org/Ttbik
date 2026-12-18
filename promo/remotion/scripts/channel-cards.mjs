// Renders the two fixed image cards of the public channel (public/promo/literium-card.png, athar-card.png) with a real browser,
// so Arabic is shaped correctly. Run from promo/remotion: node scripts/channel-cards.mjs <outDir>
// 2026-12-16 redesign: a clear headline, a visual that says what the product is, one honest line, brand and address. No promise of any return.
import { chromium } from "playwright";
import fs from "node:fs";
import path from "node:path";

const out = process.argv[2] || "out/cards";
fs.mkdirSync(out, { recursive: true });
const font = "data:font/ttf;base64," + fs.readFileSync(new URL("../public/Cairo.ttf", import.meta.url)).toString("base64");

const base = `
@font-face { font-family: Cairo; src: url(${font}); font-weight: 200 1000; }
* { box-sizing: border-box; margin: 0; padding: 0; }
html, body { width: 1080px; height: 1080px; }
body { font-family: Cairo, sans-serif; direction: rtl; color: #fff; overflow: hidden; }
.card { position: relative; width: 1080px; height: 1080px; overflow: hidden; }
.glow { position: absolute; border-radius: 50%; filter: blur(120px); }
`;

const literium = `
<style>${base}
.card { background: radial-gradient(110% 90% at 85% 0%, #3a2a5c 0%, #1b1630 45%, #0d0c18 100%); }
.top { position: absolute; top: 64px; right: 72px; left: 72px; display: flex; justify-content: space-between; align-items: center; }
.logo { display: flex; align-items: center; gap: 18px; direction: ltr; }
.logo .l { width: 76px; height: 76px; border-radius: 20px; background: linear-gradient(135deg,#ffd27a,#e0a73c); color: #2a1a05; font: 900 50px Georgia, serif; display: flex; align-items: center; justify-content: center; box-shadow: 0 10px 30px rgba(224,167,60,.4); }
.logo .w { font: 700 34px Georgia, serif; letter-spacing: 8px; color: #f3d9a4; }
.pill { font-weight: 800; font-size: 26px; color: #f3d9a4; border: 2px solid rgba(243,217,164,.35); padding: 6px 22px 10px; border-radius: 999px; }
h1 { position: absolute; top: 196px; right: 72px; left: 72px; font-weight: 1000; font-size: 92px; line-height: 1.15; }
h1 em { font-style: normal; color: #ffc861; }
.sub { position: absolute; top: 432px; right: 72px; width: 560px; font-weight: 600; font-size: 33px; line-height: 1.6; color: rgba(255,255,255,.82); }
.paper { position: absolute; left: 70px; top: 420px; width: 360px; height: 430px; border-radius: 26px; background: #fbf6ec; color: #2b2118; padding: 30px 30px; transform: rotate(-5deg);
  box-shadow: 0 40px 80px rgba(0,0,0,.5); }
.paper .k { font-size: 20px; font-weight: 800; color: #b0782a; }
.paper .t { font-size: 32px; font-weight: 900; line-height: 1.3; margin: 8px 0 16px; }
.paper .ln { height: 14px; border-radius: 8px; background: #e7dcc8; margin: 12px 0; }
.paper .ln.s { width: 70%; }
.paper .by { position: absolute; bottom: 26px; right: 30px; left: 30px; display: flex; align-items: center; gap: 12px; font-size: 20px; font-weight: 700; color: #6e5a44; }
.paper .av { width: 40px; height: 40px; border-radius: 50%; background: linear-gradient(135deg,#e0a73c,#8a5a1c); }
.chips { position: absolute; top: 700px; right: 72px; display: flex; gap: 18px; }
.chip { display: flex; align-items: center; gap: 10px; font-size: 32px; font-weight: 800; background: rgba(255,255,255,.08); border: 2px solid rgba(255,255,255,.18); padding: 8px 26px 14px; border-radius: 999px; }
.chip svg { width: 30px; height: 30px; }
.foot { position: absolute; bottom: 64px; right: 72px; left: 72px; display: flex; justify-content: space-between; align-items: center; }
.url { direction: ltr; font-weight: 900; font-size: 38px; color: #7fe3ff; }
.free { font-weight: 800; font-size: 28px; color: #2a1a05; background: #ffc861; padding: 6px 26px 12px; border-radius: 999px; }
</style>
<div class="card">
  <div class="glow" style="width:620px;height:620px;background:rgba(255,200,97,.18);left:-200px;top:-160px"></div>
  <div class="glow" style="width:620px;height:620px;background:rgba(56,189,248,.14);right:-240px;bottom:-240px"></div>
  <div class="top"><div class="pill">منصة الأدب العربي</div><div class="logo"><div class="l">L</div><div class="w">LITERIUM</div></div></div>
  <h1>حيث تلتقي <em>الكلمة</em><br/>بالقرّاء</h1>
  <div class="sub">اقرأ كل يوم نصوصاً ومقالات جديدة بالعربية، وانشر مقالاتك وخواطرك، وتابع كتّابك المفضلين.</div>
  <div class="paper">
    <div class="k">مقال اليوم</div>
    <div class="t">عن المدن التي تسكننا</div>
    <div class="ln"></div><div class="ln"></div><div class="ln s"></div><div class="ln"></div><div class="ln s"></div>
    <div class="by"><div class="av"></div>بقلم كاتبة من ليتيريوم</div>
  </div>
  <div class="chips">
    <div class="chip"><svg viewBox="0 0 24 24" fill="none" stroke="#ffc861" stroke-width="2"><path d="M4 5h7a3 3 0 0 1 3 3v11a2 2 0 0 0-2-2H4z"/><path d="M20 5h-5a3 3 0 0 0-3 3v11a2 2 0 0 1 2-2h6z"/></svg>اقرأ</div>
    <div class="chip"><svg viewBox="0 0 24 24" fill="none" stroke="#ffc861" stroke-width="2"><path d="M4 20h4L19 9l-4-4L4 16z"/></svg>اكتب</div>
    <div class="chip"><svg viewBox="0 0 24 24" fill="none" stroke="#ffc861" stroke-width="2"><circle cx="6" cy="12" r="2.5"/><circle cx="18" cy="6" r="2.5"/><circle cx="18" cy="18" r="2.5"/><path d="M8.2 11 15.8 7M8.2 13l7.6 4"/></svg>شارك</div>
  </div>
  <div class="foot"><div class="free">مجاناً · عربي بالكامل</div><div class="url">literium.ai.studio</div></div>
</div>`;

const tile = (day, month, year, cls) => `<div class="tile ${cls}"><div class="m">${month}</div><div class="d">${day}</div><div class="y">${year}</div></div>`;
const athar = `
<style>${base}
.card { background: radial-gradient(100% 80% at 20% 0%, #3b2370 0%, #1a1238 45%, #090718 100%); }
.top { position: absolute; top: 64px; right: 72px; left: 72px; display: flex; justify-content: space-between; align-items: center; }
.brand { font-weight: 1000; font-size: 64px; background: linear-gradient(90deg,#f5d0ff,#c4b5fd); -webkit-background-clip: text; color: transparent; }
.ton { direction: ltr; display: flex; align-items: center; gap: 10px; font-weight: 900; font-size: 28px; color: #9bdcff; border: 2px solid rgba(155,220,255,.35); padding: 6px 22px 10px; border-radius: 999px; }
.ton i { width: 26px; height: 26px; border-radius: 50%; background: #0098ea; display: inline-block; }
h1 { position: absolute; top: 176px; right: 72px; left: 72px; font-weight: 1000; font-size: 96px; line-height: 1.12; }
h1 em { font-style: normal; color: #ffd36b; }
.sub { position: absolute; top: 400px; right: 72px; left: 72px; font-weight: 600; font-size: 34px; line-height: 1.55; color: rgba(255,255,255,.8); }
.tiles { position: absolute; top: 560px; left: 0; right: 0; height: 330px; }
.tile { position: absolute; width: 250px; height: 300px; border-radius: 34px; background: linear-gradient(160deg,#2a1d55,#120c2a); border: 2px solid rgba(196,181,253,.35);
  display: flex; flex-direction: column; align-items: center; justify-content: center; box-shadow: 0 30px 70px rgba(0,0,0,.55); }
.tile .m { font-weight: 800; font-size: 30px; color: #c4b5fd; }
.tile .d { font-weight: 1000; font-size: 128px; line-height: 1.05; color: #fff; }
.tile .y { font-weight: 900; font-size: 34px; color: #ffd36b; direction: ltr; }
.tile.a { left: 120px; top: 40px; transform: rotate(-9deg); opacity: .85; }
.tile.b { left: 415px; top: 0; width: 270px; height: 320px; border-color: #ffd36b; box-shadow: 0 0 80px rgba(255,211,107,.35), 0 30px 70px rgba(0,0,0,.55); }
.tile.c { left: 710px; top: 40px; transform: rotate(9deg); opacity: .85; }
.foot { position: absolute; bottom: 60px; right: 72px; left: 72px; display: flex; justify-content: space-between; align-items: center; }
.note { font-weight: 700; font-size: 28px; color: rgba(255,255,255,.7); }
.gg { direction: ltr; font-weight: 900; font-size: 34px; color: #2a1a05; background: #ffd36b; padding: 6px 26px 12px; border-radius: 999px; }
</style>
<div class="card">
  <div class="glow" style="width:620px;height:620px;background:rgba(196,181,253,.20);right:-200px;top:-200px"></div>
  <div class="glow" style="width:620px;height:620px;background:rgba(255,211,107,.12);left:-260px;bottom:-260px"></div>
  <div class="top"><div class="brand">أثر</div><div class="ton"><i></i>TON</div></div>
  <h1>ليومك <em>رمز</em><br/>لا يتكرر</h1>
  <div class="sub">لكل يوم في التقويم من 1950 إلى 2049 رمز واحد فقط: يوم ميلادك، يوم زواجك، أو يوم لا تنساه.</div>
  <div class="tiles">${tile("12", "مارس", "1995", "a")}${tile("16", "ديسمبر", "2026", "b")}${tile("7", "يوليو", "2010", "c")}</div>
  <div class="foot"><div class="note">للذكرى والاقتناء فقط</div><div class="gg">Getgems</div></div>
</div>`;

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1080, height: 1080 }, deviceScaleFactor: 1 });
for (const [name, html] of [["literium-card", literium], ["athar-card", athar]]) {
  await page.setContent(`<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"></head><body>${html}</body></html>`, { waitUntil: "load" });
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(300);
  await page.screenshot({ path: path.join(out, `${name}.png`) });
  console.log("card", name);
}
await browser.close();
