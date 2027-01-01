import fs from "fs";
import path from "path";

const findUnique = jest.fn();
const updateMany = jest.fn();
jest.mock("@/lib/prisma", () => ({ prisma: { siteBannerAd: { findUnique: (...a: unknown[]) => findUnique(...a), updateMany: (...a: unknown[]) => updateMany(...a) } } }));

import { activateAd } from "@/lib/siteAds";
const rd = (rel: string) => fs.readFileSync(path.join(__dirname, rel), "utf8");

// 2026-12-23 (owner): an advertiser's banner ran its 7 paid days and ended; approving it again (in the old admin panel and in a bot) put it back
// live for another week with no new payment. A banner that has started once never starts again.
describe("a banner runs once for the days that were paid", () => {
  beforeEach(() => { findUnique.mockReset(); updateMany.mockReset(); updateMany.mockResolvedValue({ count: 1 }); });
  it("an expired banner is not restarted by an approval", async () => {
    findUnique.mockResolvedValue({ reservationCode: "ADV-2026-X", paymentStatus: "PAID", adStatus: "EXPIRED", startsAt: new Date("2026-12-15"), endsAt: new Date("2026-12-22"), durationDays: 7 });
    const r = await activateAd("ADV-2026-X");
    expect(updateMany).not.toHaveBeenCalled();
    expect(r?.adStatus).toBe("EXPIRED");
  });
  it("a live banner is not given a new window either", async () => {
    findUnique.mockResolvedValue({ reservationCode: "ADV-2026-X", paymentStatus: "PAID", adStatus: "ACTIVE", startsAt: new Date(), endsAt: new Date(Date.now() + 86400000), durationDays: 7 });
    await activateAd("ADV-2026-X");
    expect(updateMany).not.toHaveBeenCalled();
  });
  it("a paid banner that never ran starts normally", async () => {
    const pending = { reservationCode: "ADV-2026-Y", paymentStatus: "PAID", adStatus: "PENDING_APPROVAL", startsAt: null, endsAt: null, durationDays: 7 };
    const active = { ...pending, adStatus: "ACTIVE", startsAt: new Date(), endsAt: new Date(Date.now() + 7 * 86400000) };
    findUnique.mockResolvedValueOnce(pending).mockResolvedValueOnce(active);
    await activateAd("ADV-2026-Y");
    expect(updateMany).toHaveBeenCalledTimes(1);
    expect(updateMany.mock.calls[0][0]).toMatchObject({
      where: { reservationCode: "ADV-2026-Y", paymentStatus: "PAID", startsAt: null },
      data: { adStatus: "ACTIVE" },
    });
  });
  it("an unpaid banner never starts", async () => {
    findUnique.mockResolvedValue({ reservationCode: "ADV-2026-Z", paymentStatus: "PENDING", adStatus: "PENDING_PAYMENT", startsAt: null, durationDays: 7 });
    await activateAd("ADV-2026-Z");
    expect(updateMany).not.toHaveBeenCalled();
  });
  it("the site admin page has no action buttons any more: decisions are made in the platform bot", () => {
    const page = rd("../../app/admin/promo/page.tsx");
    for (const a of ['"activate"', '"reject"', '"confirm_paid"', '"owner_free"']) expect(page).not.toContain(a);
  });
});
