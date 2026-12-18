import test from "node:test";
import assert from "node:assert/strict";
import { splitInputValues } from "./input-values.mjs";
import { readFileSync } from "node:fs";

test("keeps legacy one-field episode input unchanged", () => {
  assert.deepEqual(splitInputValues("963900000000"), ["963900000000"]);
});

test("maps newline-separated values to consecutive form fields", () => {
  assert.deepEqual(splitInputValues("عنوان البطاقة\nالسطر الأول\nالسطر الثاني"), [
    "عنوان البطاقة",
    "السطر الأول",
    "السطر الثاني",
  ]);
});

test("accepts Windows and classic Mac line endings", () => {
  assert.deepEqual(splitInputValues("one\r\ntwo\rthree"), ["one", "two", "three"]);
});

test("does not invent input for an empty script value", () => {
  assert.deepEqual(splitInputValues(""), []);
  assert.deepEqual(splitInputValues(null), []);
});

test("preserves all eleven invoice demo fields in recorder order", () => {
  const values = ["INV-2026-01","2026-11-27","مؤسسة النور الرقمية","الرياض، السعودية | seller@example.com","متجر الندى","جدة، السعودية | buyer@example.com","تصميم متجر إلكتروني","1","1500","15","بيانات تجريبية — الدفع خلال 7 أيام"];
  assert.deepEqual(splitInputValues(values.join("\n")), values);
});

test("preserves the two logo generator fields in recorder order", () => {
  const values = ["مقهى الساحة","قهوة مختصة من قلب المدينة"];
  assert.deepEqual(splitInputValues(values.join("\n")), values);
});

test("preserves the four profit-margin calculator inputs in recorder order", () => {
  const values = ["40", "100", "1200", "50"];
  assert.deepEqual(splitInputValues(values.join("\n")), values);
});

// Playwright never upscales a recording: a video size different from the viewport draws the page in a corner of a bigger frame.
test("record.mjs: recordVideo size equals the viewport (no picture-in-picture)", () => {
  const src = readFileSync(new URL("./record.mjs", import.meta.url), "utf8");
  const vp = /viewport:\s*\{\s*width:\s*(\w+),\s*height:\s*(\w+)/.exec(src);
  const rv = /recordVideo:\s*\{[^}]*size:\s*\{\s*width:\s*(\w+),\s*height:\s*(\w+)/.exec(src);
  assert.ok(vp && rv);
  assert.deepEqual(rv.slice(1), vp.slice(1));
});

test("record.mjs supports an explicit accessible action button and skips it with a warning if it is missing", () => {
  const src = readFileSync(new URL("./record.mjs", import.meta.url), "utf8");
  const build = readFileSync(new URL("./build-episode.sh", import.meta.url), "utf8");
  const policy = readFileSync(new URL("../../README.md", import.meta.url), "utf8");
  assert.ok(src.includes('action = ""'));
  assert.ok(src.includes('page.getByRole("button", { name: action, exact: true })'));
  assert.ok(src.includes('btn.waitFor({ state: "visible", timeout: 10000 })'));
  assert.ok(src.includes("action button not visible after hydration, skipping click"));
  assert.ok(!src.includes("if (action) throw e;"));
  assert.ok(src.includes("interaction skipped: "));
  assert.ok(build.includes('"$INTV" "$ACTION"'));
  assert.ok(policy.includes("action"));
});

test("preserves all eight percentage calculator inputs in recorder order", () => {
  const values = ["15", "200", "30", "120", "100", "130", "250", "20"];
  assert.deepEqual(splitInputValues(values.join("\n")), values);
});

test("preserves all fifteen CV generator demo fields in recorder order", () => {
  const values = [
    "مريم أحمد",
    "مصممة واجهات",
    "+90 555 000 0000",
    "mariam@example.com",
    "إسطنبول، تركيا",
    "مصممة واجهات تركز على تجربة المستخدم وتصميم واجهات واضحة ومتجاوبة.",
    "جامعة إسطنبول",
    "بكالوريوس تصميم",
    "2021",
    "استوديو الندى",
    "مصممة واجهات",
    "2022–2026",
    "صممت شاشات متجاوبة وتعاونت مع فرق التطوير لتحسين سهولة الاستخدام.",
    "Figma، HTML، CSS، إدارة المشاريع",
    "العربية، الإنجليزية",
  ];
  assert.equal(values.length, 15);
  assert.deepEqual(splitInputValues(values.join("\n")), values);
});

test("keeps the life-counter birth date as one ISO date field", () => {
  assert.deepEqual(splitInputValues("1992-05-18"), ["1992-05-18"]);
});

test("record.mjs uploads a local image fixture before invoking the required action", () => {
  const src = readFileSync(new URL("./record.mjs", import.meta.url), "utf8");
  const build = readFileSync(new URL("./build-episode.sh", import.meta.url), "utf8");
  assert.ok(src.includes('upload = ""'));
  assert.ok(src.includes('input[type="file"]'));
  assert.ok(src.includes("setInputFiles(upload)"));
  assert.ok(src.includes("file input not found, skipping upload"));
  assert.ok(build.includes("UPLOAD=$(ep upload)"));
  assert.ok(build.includes('"$ACTION" "$UPLOAD"'));
});

test("fills native date inputs directly instead of typing into segmented controls", () => {
  const src = readFileSync(new URL("./record.mjs", import.meta.url), "utf8");
  assert.ok(src.includes('const type = await target.getAttribute("type")'));
  assert.ok(src.includes('if (type === "date")'));
  assert.ok(src.includes("await target.fill(values[index])"));
  assert.ok(src.includes("pressSequentially(values[index], { delay: 85 })"));
});

test("record.mjs hides ads and fixed bars, stays on the tool and still clicks through overlays", () => {
  const src = readFileSync(new URL("./record.mjs", import.meta.url), "utf8") + readFileSync(new URL("./clean-page.mjs", import.meta.url), "utf8");
  assert.ok(src.includes("addInitScript(cleanPage)"));
  assert.ok(src.includes('[rel~="sponsored"]'));
  assert.ok(src.includes("const bottomBar ="));
  assert.ok(src.includes("window.__recStop"));
  assert.ok(src.includes("const maxScroll"));
  assert.ok(src.includes("return safeClick(btn,"));
  assert.ok(src.includes("el.click()"));
});

test("record.mjs records sharp DevTools frames and covers the whole narration", () => {
  const src = readFileSync(new URL("./record.mjs", import.meta.url), "utf8");
  const build = readFileSync(new URL("./build-episode.sh", import.meta.url), "utf8");
  assert.ok(src.includes('"Page.startScreencast"'));
  assert.ok(src.includes("maxWidth: 1080, maxHeight: 1920"));
  assert.ok(src.includes("list.ffconcat"));
  assert.ok(src.includes("minSec"));
  // the narration is made first so its length sets the recording length
  assert.ok(build.indexOf("scripts/tts.py") < build.indexOf("scripts/record.mjs"));
  assert.ok(build.includes('"$UPLOAD" "$NEED" "$KEYS"'));
  assert.ok(build.includes("tpad=stop_mode=clone"));
  assert.ok(build.includes("remotion still Cover"));
});


test("record.mjs replays an Arabic keyboard guess and never silently skips required keys", () => {
  const src = readFileSync(new URL("./record.mjs", import.meta.url), "utf8");
  const build = readFileSync(new URL("./build-episode.sh", import.meta.url), "utf8");
  assert.ok(src.includes('keys = ""'));
  assert.ok(src.includes('if (action === "none") return false;'));
  assert.ok(src.includes('for (const letter of [...keys])'));
  assert.ok(src.includes('page.getByRole("button", { name: letter, exact: true })'));
  assert.ok(src.includes('page.getByRole("button", { name: "تأكيد", exact: true })'));
  assert.ok(src.includes("::error::required keyboard replay failed: "));
  assert.ok(src.includes("process.exitCode = 1;"));
  assert.ok(build.includes("KEYS=$(ep keys)"));
  assert.ok(build.includes('"$NEED" "$KEYS"'));
});
