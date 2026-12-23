import fs from "fs";
import path from "path";
const rd = (rel: string) => fs.readFileSync(path.join(__dirname, rel), "utf8");

describe("client probe (/probe in the platform bot → public/probe-athar.html → /api/diag)", () => {
  const page = fs.readFileSync(path.join(__dirname, "../../../public/probe-athar.html"), "utf8");
  it("the page is valid HTML with parsable script and tests the things that can stop a Mini App", () => {
    const script = page.split("<script>")[1].split("</script>")[0];
    expect(() => new Function(script)).not.toThrow();
    for (const k of ["static{}", "0n", "config.ton.org", "fonts.googleapis.com", "telegram.org", "/api/diag"]) expect(page).toContain(k);
    expect(page).toContain("tg.ready");
  });
  it("only the owner gets the button, and it opens our own page", () => {
    const bot = rd("../../app/api/ads/telegram/route.ts");
    expect(bot).toMatch(/isOwner\(update\?\.message\?\.from\?\.id\) && \/\^\\\/probe/);
    expect(bot).toContain("/probe-athar.html");
  });
  it("the report endpoint is bounded and holds no secrets", () => {
    const api = rd("../../app/api/diag/route.ts");
    expect(api).toMatch(/24_000/);
    expect(api).toMatch(/rateLimit\(`diag:/);
    expect(api).not.toMatch(/process\.env\.(?!NEXT_PUBLIC_ATHAR_URL)/);
  });
});

describe("/athar A/B test in the platform bot", () => {
  it("is owner-only and opens Athar's pages as Mini Apps from the platform bot", () => {
    const bot = rd("../../app/api/ads/telegram/route.ts");
    expect(bot).toMatch(/isOwner\(update\?\.message\?\.from\?\.id\) && \/\^\\\/athar/);
    expect(bot).toContain("`${base}/?lang=ar`");
    expect(bot).toContain("`${base}/today?lang=ar`");
  });
});
