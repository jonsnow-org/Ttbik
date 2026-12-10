import { buildHostEnv, hashCode, newCode, parseModels } from "@/lib/modelHostBootstrap";

jest.mock("@/lib/prisma", () => ({ prisma: {} }));
jest.mock("@/lib/hostedSecrets", () => ({ getSecret: async () => "" }));

describe("model host bootstrap", () => {
  const env = { CRON_SECRET: "unit-test-secret" };
  it("derives one token per model and never exposes CRON_SECRET", () => {
    const out = buildHostEnv(["sham1", "shampro"], { githubToken: "ghp_x", kaggleToken: "k_y" }, env);
    expect(out).toMatch(/^HOST_TOKEN_SHAM1=[0-9a-f]{64}$/m);
    expect(out).toMatch(/^HOST_TOKEN_SHAMPRO=[0-9a-f]{64}$/m);
    expect(out).toContain("GITHUB_TOKEN=ghp_x");
    expect(out).toContain("KAGGLE_API_TOKEN=k_y");
    expect(out).not.toContain("unit-test-secret");
  });
  it("gives Sham Pro the derived release key, and nobody else", () => {
    const pro = buildHostEnv(["shampro"], {}, env);
    expect(pro).toMatch(/^RELEASE_KEY_SHAMPRO=[0-9a-f]{64}$/m);
    expect(buildHostEnv(["sham1"], {}, env)).not.toContain("RELEASE_KEY");
  });
  it("never hands GitHub or Kaggle tokens to the computer hub (it runs model-written commands)", () => {
    const out = buildHostEnv(["computer"], { githubToken: "ghp_x", kaggleToken: "k_y" }, env);
    expect(out).toMatch(/^HOST_TOKEN_COMPUTER=[0-9a-f]{64}$/m);
    expect(out).not.toContain("GITHUB_TOKEN");
    expect(out).not.toContain("KAGGLE");
    expect(buildHostEnv(["shampro"], { githubToken: "ghp_x", kaggleToken: "k_y" }, env)).toContain("KAGGLE_API_TOKEN=k_y");
  });
  it("leaves out secrets that are not stored", () => {
    const out = buildHostEnv(["sham1"], {}, env);
    expect(out).not.toContain("GITHUB_TOKEN");
    expect(out).not.toContain("KAGGLE");
  });
  it("accepts only real model names", () => {
    expect(parseModels("sham1, nova ,bogus,sham1")).toEqual(["sham1", "nova"]);
    expect(parseModels(["media", "x"])).toEqual(["media"]);
  });
  it("codes are long, unique and hashed", () => {
    const a = newCode(), b = newCode();
    expect(a).toMatch(/^[A-Za-z0-9_-]{24}$/);
    expect(a).not.toBe(b);
    expect(hashCode(a)).toMatch(/^[0-9a-f]{64}$/);
    expect(hashCode(a)).not.toContain(a);
  });
});

import { modelHostAllowed } from "@/lib/modelHosts";
describe("model hosts", () => {
  it("accepts Sprites addresses (Nova's computer hub) and still rejects look-alikes", () => {
    expect(modelHostAllowed("https://nova-computer-test-b7knh.sprites.app")).toBe(true);
    expect(modelHostAllowed("https://sprites.app.evil.com")).toBe(false);
    expect(modelHostAllowed("https://evilsprites.app")).toBe(false);
  });
  it("accepts the Oracle box's own public name (Sham Pro at /sham-pro) and rejects look-alikes", () => {
    expect(modelHostAllowed("https://89-168-89-15.sslip.io/sham-pro")).toBe(true);
    expect(modelHostAllowed("https://sslip.io.evil.com/sham-pro")).toBe(false);
    expect(modelHostAllowed("https://evilsslip.io")).toBe(false);
  });
});
