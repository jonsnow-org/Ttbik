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
  const vp = /viewport:\s*\{\s*width:\s*(\d+),\s*height:\s*(\d+)/.exec(src);
  const rv = /recordVideo:\s*\{[^}]*size:\s*\{\s*width:\s*(\d+),\s*height:\s*(\d+)/.exec(src);
  assert.ok(vp && rv);
  assert.deepEqual(rv.slice(1), vp.slice(1));
});
