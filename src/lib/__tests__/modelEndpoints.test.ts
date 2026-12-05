import { createHmac } from "crypto";
import { derivedToken, REGISTRY_NAMES } from "@/lib/modelEndpoints";

describe("model endpoints registry", () => {
  test("the token is the HMAC the runner host derives (hosting/gh-runner/host.py), never empty without CRON_SECRET", () => {
    const env = { CRON_SECRET: "s3cret" };
    expect(derivedToken("sham1", env)).toBe(createHmac("sha256", "s3cret").update("model-token:sham1").digest("hex"));
    expect(derivedToken("nova", env)).not.toBe(derivedToken("shampro", env));
    expect(derivedToken("nova", {})).toBe("");
  });
  test("every route name maps to exactly one model", () => {
    expect(REGISTRY_NAMES.AI_SHAM_V2_LIGHTNING_URL[0]).toBe("shampro");
    expect(REGISTRY_NAMES.AI_NOVA_LIGHTNING_TOKEN).toEqual(["nova", "token"]);
  });
});
