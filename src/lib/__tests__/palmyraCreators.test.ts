import fs from "fs";
import path from "path";
import { Script } from "node:vm";

const html = fs.readFileSync(path.join(__dirname, "../../../public/zenobia/creators.html"), "utf8");
const script = fs.readFileSync(path.join(__dirname, "../../../public/zenobia/znbt/creators.js"), "utf8");

describe("Palmyra public creator collections", () => {
  it("parses the browser script as valid JavaScript", () => {
    expect(() => new Script(script)).not.toThrow();
  });

  it("publishes a searchable creator directory and shareable profile route", () => {
    expect(html).toContain('id="creatorSearch"');
    expect(html).toContain('id="creatorDirectory"');
    expect(script).toContain("/zenobia/creators.html?address=");
    expect(script).toContain("Share collection");
    expect(script).toContain("Copy profile link");
  });

  it("builds public profiles only from the read-only coin index", () => {
    expect(script).toContain("fetch('/api/zenobia/coins/index'");
    expect(script).toContain("function buildCreators(rows)");
    expect(script).toContain("function renderProfile(c)");
    expect(script).not.toContain("sendTransaction");
    expect(script).not.toContain("TonConnectUI");
  });

  it("distinguishes curve trading volume from creator income", () => {
    expect(script).toContain("Raised on curves is trading activity, not creator earnings");
    expect(script).toContain("Curve capital · GRAM");
    expect(script).toContain("Raised on curves");
  });

  it("does not inject indexed coin or wallet values as HTML", () => {
    expect(script).toContain("textContent");
    expect(script).not.toContain("innerHTML");
    expect(script).toContain("encodeURIComponent(c.address)");
  });
});
