import { ENV_MAP } from "@/lib/modelEndpointsEnv";

describe("endpoint env sync", () => {
  test("every model maps to url and token variables the routes read", () => {
    expect(ENV_MAP.nova[0]).toContain("NOVA_STUDIO_URLS");
    expect(ENV_MAP.shampro[1]).toContain("SHAM_V2_LIGHTNING_TOKEN");
    expect(ENV_MAP.sham1[0]).toContain("SHAM_V1_LIGHTNING_URLS");
    expect(ENV_MAP.media[0]).toEqual(expect.arrayContaining(["NOVA_MEDIA_STUDIO_URL", "NOVA_IMAGE_STUDIO_URL"]));
    expect(ENV_MAP.computer[1]).toContain("NOVA_COMPUTER_LIGHTNING_TOKEN");
  });
});
