import fs from "fs";
import path from "path";

describe("owner admin dashboard: only sections that are still used", () => {
  const ui = fs.readFileSync(require.resolve("../../app/admin/AdminDashboard.tsx"), "utf8");

  it("keeps the live destinations", () => {
    for (const p of ["/admin-tools", "/bots", "/admin/platform", "/admin/promo", "/admin/auto-decisions", "/admin/analytics"]) expect(ui).toContain(p);
  });
  it("has no deleted or money sections: Nova (deleted), Grok linking, revenue, manual service orders", () => {
    for (const p of ["/admin/nova", "/admin/telegram-grok", "/admin/revenue", "/api/admin/orders", "طلبات الخدمات"]) expect(ui).not.toContain(p);
    for (const d of ["nova", "telegram-grok", "revenue"]) expect(fs.existsSync(path.join(__dirname, "../../app/admin", d))).toBe(false);
  });
  it("points the owner to the treasury in the platform bot for money", () => {
    expect(ui).toContain("@Admen10bot");
  });
});
