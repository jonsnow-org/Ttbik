import test from "node:test";
import assert from "node:assert/strict";
import { eventStatusLabel, isUpcomingDate } from "../../src/lib/enDesk.ts";
import { readFileSync } from "node:fs";

const today = "2026-12-17";

test("a completed single-day event is past", () => {
  const item = { date: "2026-12-10" };
  assert.equal(isUpcomingDate(item, today), false);
  assert.equal(eventStatusLabel(item, today), "Past");
});

test("a single-day event on the Istanbul calendar date is in progress", () => {
  const item = { date: today };
  assert.equal(isUpcomingDate(item, today), true);
  assert.equal(eventStatusLabel(item, today), "In progress");
});

test("a multi-day event ending today is still in progress", () => {
  const item = { date: "2026-12-10", endDate: today };
  assert.equal(isUpcomingDate(item, today), true);
  assert.equal(eventStatusLabel(item, today), "In progress");
});

test("a future event is upcoming", () => {
  const item = { date: "2026-12-20", endDate: "2026-12-22" };
  assert.equal(isUpcomingDate(item, today), true);
  assert.equal(eventStatusLabel(item, today), "Upcoming");
});

test("the English all-dates page renders date-based status labels and revalidates", () => {
  const page = readFileSync(new URL("../../src/app/en/events/page.tsx", import.meta.url), "utf8");
  assert.ok(page.includes("eventStatusLabel(item, today)"));
  assert.ok(page.includes("export const revalidate = 300;"));
  assert.ok(page.includes('timeZone: "Europe/Istanbul"'));
});
