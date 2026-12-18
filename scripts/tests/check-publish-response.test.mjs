import test from "node:test";
import assert from "node:assert/strict";
import { classifyPublishResponse } from "../check-publish-response.mjs";

test("accepts only an explicit successful Telegram post", () => {
  assert.deepEqual(classifyPublishResponse({ ok: true, topic: "Example" }), { status: "posted" });
});

test("treats the cadence guard as an intentional no-post skip", () => {
  assert.deepEqual(
    classifyPublishResponse({ ok: false, slot: 3, reason: "too-soon" }),
    { status: "skipped", reason: "too-soon" }
  );
});

test("keeps unrelated publishing failures fatal", () => {
  assert.throws(
    () => classifyPublishResponse({ ok: false, reason: "upstream-unavailable" }),
    /publish-not-confirmed:upstream-unavailable/
  );
});

test("does not confuse the disabled optional launch feed with a cadence skip", () => {
  assert.deepEqual(
    classifyPublishResponse({ ok: false, reason: "too-soon", launch: { ok: false, reason: "feed-off" } }),
    { status: "skipped", reason: "too-soon" }
  );
});

test("treats quiet hours as an intentional skip, not a published post", () => {
  assert.deepEqual(
    classifyPublishResponse({ ok: true, skipped: "quiet-hours", hourIstanbul: 5 }),
    { status: "skipped", reason: "quiet-hours" }
  );
});

test("labels an explicit dry run without claiming a public post", () => {
  assert.deepEqual(
    classifyPublishResponse({ ok: true, reason: "dry-run", topic: "Preview" }, { dry: true }),
    { status: "dry-run" }
  );
});

test("does not confuse a disabled optional launch feed with a failed main post", () => {
  assert.deepEqual(
    classifyPublishResponse({ ok: true, topic: "The Caravan Board", launch: { ok: false, reason: "feed-off" } }),
    { status: "posted" }
  );
});

test("rejects malformed and non-object responses", () => {
  assert.throws(() => classifyPublishResponse("{"), /publish-response-invalid-json/);
  assert.throws(() => classifyPublishResponse("[]"), /publish-response-invalid-shape/);
});
