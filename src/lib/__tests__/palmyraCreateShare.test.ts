import fs from "fs";
import path from "path";

const html = fs.readFileSync(path.join(__dirname, "../../../public/zenobia/create.html"), "utf8");

describe("Palmyra Launch creator sharing", () => {
  it("offers Telegram sharing and copy-link actions after a launch", () => {
    expect(html).toContain('id="shareLaunch"');
    expect(html).toContain('id="copyCoinLink"');
    expect(html).toContain("https://t.me/share/url?url=");
    expect(html).toContain("navigator.clipboard.writeText(url)");
  });

  it("builds the share URL from the actual result link, not a guessed token address", () => {
    expect(html).toContain('const url = resultLink && resultLink.href;');
    expect(html).toContain("encodeURIComponent(url)");
    expect(html).toContain('new MutationObserver(sync)');
  });

  it("adds a share action to each live coin card in the discovery list", () => {
    const coinsPage = fs.readFileSync(path.join(__dirname, "../../../public/zenobia/coins.html"), "utf8");
    expect(coinsPage).toContain("share-coin");
    expect(coinsPage).toContain('querySelectorAll("a.coin")');
    expect(coinsPage).toContain("https://t.me/share/url?url=");
  });

  it("keeps the launch transaction and contract controls out of the share enhancement", () => {
    expect(html).toContain('<script src="/zenobia/znbt/create.js"></script>');
    expect(html).toContain('href="/zenobia/terms.html"');
    expect(html).not.toMatch(/sendTransaction\\(.*shareLaunch/);
  });
});
