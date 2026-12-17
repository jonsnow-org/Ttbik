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

  it("explains creator and partner fee distribution and calculates illustrative scenarios", () => {
    const createPage = fs.readFileSync(path.join(__dirname, "../../../public/zenobia/create.html"), "utf8");
    expect(createPage).toContain('id="volume"');
    expect(createPage).toContain('id="feeEstimate"');
    expect(createPage).toContain("const creator = v * bps / 10000");
    expect(createPage).toContain("const platform = v * 150 / 10000");
    expect(createPage).toContain("Actual fees require real completed trades");
    expect(createPage).toContain("Creator fee is distributed among the creator/partner wallets");
  });

  it("shows transparent referral earnings and live payout status in the journey", () => {
    const journey = fs.readFileSync(path.join(__dirname, "../../../public/zenobia/znbt/journey.js"), "utf8");
    expect(journey).toContain("Paid to your wallet");
    expect(journey).toContain("In payout / awaiting confirmation");
    expect(journey).toContain("Available for payout");
    expect(journey).toContain("payoutsEnabled === true");
    expect(journey).toContain("payoutsEnabled === false");
    expect(journey).toContain("Payout status could not be checked");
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
    const shareScriptStart = html.indexOf("const shareLaunch");
    const shareScriptEnd = html.indexOf("</script>", shareScriptStart);
    expect(shareScriptStart).toBeGreaterThanOrEqual(0);
    expect(shareScriptEnd).toBeGreaterThan(shareScriptStart);
    expect(html.slice(shareScriptStart, shareScriptEnd)).not.toContain("sendTransaction");
  });
});
