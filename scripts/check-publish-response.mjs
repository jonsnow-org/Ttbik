import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

export function classifyPublishResponse(raw, { dry = false } = {}) {
  let payload;
  try {
    payload = typeof raw === "string" ? JSON.parse(raw) : raw;
  } catch {
    throw new Error("publish-response-invalid-json");
  }
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
    throw new Error("publish-response-invalid-shape");
  }
  if (payload.ok === true && payload.skipped === "quiet-hours") {
    return { status: "skipped", reason: "quiet-hours" };
  }
  // The cadence guard intentionally sends nothing when a recent post is still inside the minimum interval.
  if (payload.reason === "too-soon") {
    return { status: "skipped", reason: "too-soon" };
  }
  if (dry && payload.ok === true && payload.reason === "dry-run") {
    return { status: "dry-run" };
  }
  if (payload.ok !== true) {
    const reason =
      typeof payload.reason === "string" ? payload.reason :
      typeof payload.error === "string" ? payload.error :
      "missing-ok-true";
    throw new Error(`publish-not-confirmed:${reason}`);
  }
  if (dry) throw new Error("dry-run-response-not-explicit");
  return { status: "posted" };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const file = process.argv[2];
  const dry = process.argv[3] === "1";
  if (!file) {
    console.error("usage: node scripts/check-publish-response.mjs <response.json> [dry=1]");
    process.exitCode = 2;
  } else {
    try {
      const result = classifyPublishResponse(readFileSync(file, "utf8"), { dry });
      console.log(result.status === "posted" ? "POST_CONFIRMED" :
        result.status === "skipped" ? `POST_SKIPPED: ${result.reason}` : "DRY_RUN_ONLY");
    } catch (error) {
      console.error(error instanceof Error ? error.message : "publish-response-invalid");
      process.exitCode = 1;
    }
  }
}
