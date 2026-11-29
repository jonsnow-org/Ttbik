import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import { resolveRemotionPublishPolicy } from "../promo/remotion-publish-policy.mjs";

test("scheduled queue run publishes only when the existing switch is present", () => {
  assert.deepEqual(
    resolveRemotionPublishPolicy({ publishSwitchExists: true }),
    { enabled: true, reason: "publish-switch-enabled" },
  );
  assert.deepEqual(
    resolveRemotionPublishPolicy({ publishSwitchExists: false }),
    { enabled: false, reason: "publish-switch-missing" },
  );
});

test("forced episode rerender is render-only unless publication is explicitly requested", () => {
  assert.deepEqual(
    resolveRemotionPublishPolicy({ forcedEpisode: "20", publishSwitchExists: true }),
    { enabled: false, reason: "forced-rerender-requires-explicit-publish" },
  );
  assert.deepEqual(
    resolveRemotionPublishPolicy({ forcedEpisode: "20", publish: "1", publishSwitchExists: true }),
    { enabled: true, reason: "explicit-publish" },
  );
});

test("explicit publish=0 always prevents Telegram and YouTube side effects", () => {
  assert.deepEqual(
    resolveRemotionPublishPolicy({ forcedEpisode: "20", publish: "0", publishSwitchExists: true }),
    { enabled: false, reason: "explicit-render-only" },
  );
  assert.deepEqual(
    resolveRemotionPublishPolicy({ publish: "0", publishSwitchExists: true }),
    { enabled: false, reason: "explicit-render-only" },
  );
});

test("invalid publish input fails closed", () => {
  assert.throws(
    () => resolveRemotionPublishPolicy({ publish: "yes", publishSwitchExists: true }),
    /publish must be empty, 0, or 1/,
  );
});

test("Remotion workflow gates Telegram and YouTube behind the tested publish policy", () => {
  const workflow = fs.readFileSync(".github/workflows/promo-remotion.yml", "utf8");
  assert.match(workflow, /id: publish-policy/);
  assert.match(workflow, /FORCE_EPISODE: \\?\$\\{\\{ inputs\\.episode \\}\\}/);
  assert.match(workflow, /remotion-publish-policy\\.mjs/);
  assert.equal((workflow.match(/steps\\.publish-policy\\.outputs\\.enabled == 'true'/g) || []).length, 2);
});
