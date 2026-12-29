/** TEMPORARY (branch only): how long one picture request really takes. */
import { syncEndpointEnv } from "@/lib/modelEndpointsEnv";
import { shamGenerateAny, shamLastFailure, shamVariant } from "@/lib/shamStudio";

jest.setTimeout(1_500_000);
(process.env as any).NODE_ENV = "production";

it("picture timing", async () => {
  await syncEndpointEnv();
  await shamVariant.run("v1", async () => {
    for (const q of ["اريد صورة ارنب", "اريد صورة ارنب", "عاصمة مصر هي", "اريد صورة ارنب"]) {
      const t0 = Date.now();
      const r = await shamGenerateAny(q, 60, 240_000, {}).catch(() => null);
      console.log(`S1EVAL | timing | ${q} | ${Math.round((Date.now() - t0) / 1000)}s | ${(r as any)?.type ?? "null " + (shamLastFailure?.() ?? "")}`);
    }
  });
});
