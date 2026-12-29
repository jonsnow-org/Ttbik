import { imgResponse } from "../../../athar/web/lib/handlers";
import { validateSvg } from "../../../athar/web/lib/mediaQueue";
import { SEASON_1, specialIndex } from "../../../athar/web/lib/seasons";

// Pictures can come from anyone; an SVG opened as a page must never be able to run script on Athar's origin.
describe("Athar pictures cannot run script", () => {
  const evil = '<svg xmlns="http://www.w3.org/2000/svg"><script>x</script></svg>';

  it("a stored file passed in ?p= is served under a policy that blocks scripts", async () => {
    global.fetch = jest.fn(async () => ({ ok: true, text: async () => evil })) as any;
    const day = specialIndex(SEASON_1.specials[0]);
    const r = await imgResponse(`${day}.svg`, `https://x.test/api/img/${day}.svg?p=${"A".repeat(43)}`, { isHiddenRef: () => false });
    const csp = r.headers.get("content-security-policy") || "";
    expect(csp).toContain("default-src 'none'");
    expect(csp).toContain("sandbox");
    expect(csp).not.toContain("allow-scripts");
    expect(r.headers.get("x-content-type-options")).toBe("nosniff");
  });

  it.each([
    evil,
    '<svg xmlns="http://www.w3.org/2000/svg" xmlns:a="http://www.w3.org/2000/svg"><a:script>x</a:script></svg>',
    "<svg><image href='https://evil.test/a.png'/></svg>",
    '<svg><!DOCTYPE x [<!ENTITY a "b">]></svg>',
  ])("the upload check refuses %s", (svg) => expect(validateSvg(svg)).not.toBeNull());

  it("our own shapes still pass", () => {
    expect(validateSvg('<svg viewBox="0 0 8 8"><use href="#a"/><image xlink:href="data:image/png;base64,AAAA"/></svg>')).toBeNull();
  });
});
