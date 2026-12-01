import path from "node:path";
import { fileURLToPath } from "node:url";

export function resolveRemotionPublishPolicy({
  publish = "",
  forcedEpisode = "",
  publishSwitchExists = false,
} = {}) {
  const value = String(publish ?? "").trim();
  const forced = String(forcedEpisode ?? "").trim();

  if (!["", "0", "1"].includes(value)) {
    throw new Error("publish must be empty, 0, or 1");
  }
  if (value === "0") return { enabled: false, reason: "explicit-render-only" };
  if (forced && value !== "1") {
    return { enabled: false, reason: "forced-rerender-requires-explicit-publish" };
  }
  if (value === "1") return { enabled: true, reason: "explicit-publish" };
  if (publishSwitchExists) return { enabled: true, reason: "publish-switch-enabled" };
  return { enabled: false, reason: "publish-switch-missing" };
}

const invokedPath = process.argv[1] ? path.resolve(process.argv[1]) : "";
if (invokedPath && fileURLToPath(import.meta.url) === invokedPath) {
  try {
    const result = resolveRemotionPublishPolicy({
      publish: process.env.PUBLISH,
      forcedEpisode: process.env.FORCE_EPISODE,
      publishSwitchExists: process.env.PUBLISH_SWITCH_EXISTS === "1",
    });
    process.stdout.write(`enabled=${result.enabled}\nreason=${result.reason}\n`);
  } catch (error) {
    process.stderr.write(`${error.message}\n`);
    process.exitCode = 2;
  }
}
