import test from "node:test";
import assert from "node:assert/strict";
import { EVENT_EXTRAS } from "../../src/lib/eventsExtra.ts";
import { EN_EVENTS } from "../../src/lib/enDesk.ts";

test("public events have unique slugs and matching Arabic/English sources and paragraphs", () => {
  const arSlugs = EVENT_EXTRAS.map((event) => event.slug);
  const enSlugs = EN_EVENTS.map((event) => event.slug);
  assert.equal(new Set(arSlugs).size, arSlugs.length);
  assert.equal(new Set(enSlugs).size, enSlugs.length);
  assert.deepEqual([...arSlugs].sort(), [...enSlugs].sort());
  for (const ar of EVENT_EXTRAS) {
    const en = EN_EVENTS.find((event) => event.slug === ar.slug);
    assert.ok(en, "missing English event: " + ar.slug);
    assert.equal(ar.paragraphs.length, en.body.length, ar.slug + " paragraph parity");
    assert.deepEqual(ar.sources.map((source) => source.href).sort(), (en.sources || []).map((source) => source.href).sort(), ar.slug + " source parity");
    assert.ok(ar.sources.length > 0, ar.slug + " needs a source");
  }
});

test("OPEC+ 43rd meeting is listed as a qualified upcoming event", () => {
  const slug = "opec-plus-43rd-ministerial-meeting-2027-06-06";
  const ar = EVENT_EXTRAS.find((event) => event.slug === slug);
  const en = EN_EVENTS.find((event) => event.slug === slug);
  assert.ok(ar);
  assert.ok(en);
  assert.equal(ar.dateIso, "2027-06-06");
  assert.equal(en.date, "2027-06-06");
  assert.equal(ar.endDateIso, undefined);
  assert.equal(en.endDate, undefined);
  assert.match(ar.paragraphs.join(" "), /قد يُعقد.*أبكر/);
  assert.match(en.body.join(" "), /may be held earlier/i);
  assert.match(ar.paragraphs.join(" "), /المكان والساعة: غير معلنين/);
  assert.match(en.body.join(" "), /Venue and time: not announced/i);
});

test("event statuses and end dates reflect 29 November 2026", () => {
  const findAr = (slug) => EVENT_EXTRAS.find((event) => event.slug === slug);
  const findEn = (slug) => EN_EVENTS.find((event) => event.slug === slug);
  const campaign = "sixteen-days-activism-gender-based-violence-2026";
  assert.equal(findAr(campaign)?.endDateIso, "2026-12-10");
  assert.equal(findEn(campaign)?.endDate, "2026-12-10");
  assert.match(findAr(campaign).paragraphs[3], /الحالة بتاريخ 29 نوفمبر 2026: جارية/);
  assert.match(findEn(campaign).body[3], /Status as of 29 November 2026: ongoing/i);

  const film = "iffi-goa-2026";
  assert.equal(findAr(film)?.endDateIso, "2026-11-28");
  assert.equal(findEn(film)?.endDate, "2026-11-28");
  assert.match(findAr(film).paragraphs[3], /الحالة بتاريخ 29 نوفمبر: منتهٍ/);
  assert.match(findEn(film).body[3], /Status as of 29 November: concluded/i);

  const climate = "cop31-antalya-2026";
  assert.equal(findAr(climate)?.endDateIso, "2026-11-22");
  assert.equal(findEn(climate)?.endDate, "2026-11-22");
  assert.match(findAr(climate)?.dateLabel || "", /الجلسة الختامية 22 نوفمبر/);
  assert.match(findEn(climate)?.dateLabel || "", /closing plenary 22 November/i);
});
