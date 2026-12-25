// Remittance office (site bot), round 2026-12-25: a saved recipient («📤 name» → ro:to:<addr>) or «تخطّي» on a draft with no coin/amount
// (none yet, or expired) used to throw inside showConfirm and the user saw nothing. Now the address is kept and the first missing step is asked.
const ADDR = "TSVES7iRYHCrGbJ9UzJzxypDXQY65KTgsn";
let draft: any = null;
const db: any = {
  $executeRawUnsafe: jest.fn(async () => 0),
  $queryRaw: jest.fn(async (strings: TemplateStringsArray) => {
    const q = strings.join("?");
    if (q.includes("remit_office_state")) return draft ? [{ state: draft }] : [];
    if (q.includes("remit_recipients")) return [{ address: ADDR, name: "أمي" }];
    return [];
  }),
  $executeRaw: jest.fn(async (strings: TemplateStringsArray, ...v: unknown[]) => {
    const q = strings.join("?");
    if (q.includes("INSERT INTO remit_office_state")) draft = JSON.parse(String(v[1]));
    if (q.includes("DELETE FROM remit_office_state")) draft = null;
    return 1;
  }),
};
jest.mock("@/lib/prisma", () => ({ prisma: db }));
const sent: any[] = [];
(global as any).fetch = jest.fn(async (url: string, init?: any) => {
  if (String(url).includes("api.telegram.org")) sent.push(JSON.parse(init.body));
  return { ok: true, text: async () => "{}", json: async () => ({}) };
});

import { officeCallback } from "@/lib/remit/office";

const ctx = { token: "t", site: "https://x.dev" };
const buttons = (m: any) => (m.reply_markup?.inline_keyboard || []).flat().map((b: any) => b.callback_data);

beforeEach(() => { draft = null; sent.length = 0; process.env.CHANGENOW_API_KEY = "K"; });

describe("remittance office: saved recipient without a draft", () => {
  it("ro:to:<addr> with no draft keeps the address and the name, and asks the destination", async () => {
    await officeCallback(ctx, "7", `ro:to:${ADDR}`);
    expect(sent).toHaveLength(1);
    expect(sent[0].text).toContain("إلى أي بلد");
    expect(buttons(sent[0])).toContain("ro:dst:sy");
    expect(draft).toMatchObject({ step: "to", addr: ADDR, name: "أمي" });
  });
  it("then the normal steps follow and keep the address", async () => {
    await officeCallback(ctx, "7", `ro:to:${ADDR}`);
    await officeCallback(ctx, "7", "ro:dst:sy");
    await officeCallback(ctx, "7", "ro:src:tr");
    expect(draft).toMatchObject({ step: "coin", addr: ADDR, to: "sy", from: "tr" });
    expect(sent.at(-1).text).toContain("بماذا ستدفع");
  });
  it("«تخطّي» on an expired draft asks the destination instead of failing silently", async () => {
    await officeCallback(ctx, "7", "ro:noname");
    expect(sent).toHaveLength(1);
    expect(sent[0].text).toContain("إلى أي بلد");
  });
  it("«تخطّي» on a draft that has countries but no coin asks the coin", async () => {
    draft = { step: "name", to: "sy", from: "tr", addr: ADDR };
    await officeCallback(ctx, "7", "ro:noname");
    expect(sent[0].text).toContain("بماذا ستدفع");
  });
  it("a complete draft still goes straight to the confirmation", async () => {
    draft = { step: "name", to: "sy", from: "tr", coin: "usdtbsc", amount: 100, quote: 98, addr: ADDR };
    await officeCallback(ctx, "7", "ro:noname");
    expect(sent[0].text).toContain("راجع الحوالة");
    expect(buttons(sent[0])).toContain("ro:ok");
  });
});
