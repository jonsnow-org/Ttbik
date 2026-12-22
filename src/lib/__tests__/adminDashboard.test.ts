import fs from "fs";

describe("owner admin dashboard navigation and request state", () => {
  const ui = fs.readFileSync(require.resolve("../../app/admin/AdminDashboard.tsx"), "utf8");

  it("preserves every existing admin destination while grouping them into clear sections", () => {
    for (const path of ["/admin-tools", "/bots", "/admin/nova", "/admin/auto-decisions", "/admin/promo", "/admin/analytics", "/admin/platform", "/admin/telegram-grok"]) {
      expect(ui).toContain(path);
    }
    expect(ui).toContain("الإدارة والأدوات");
    expect(ui).toContain("الإعلانات");
    expect(ui).not.toContain("/admin/revenue"); // money lives in the treasury of the platform bot
    expect(ui).toContain("المراقبة والتحليل");
  });

  it("does not present an empty queue as zero when the request fails", () => {
    expect(ui).toContain("loadError");
    expect(ui).toContain('cache: "no-store"');
    expect(ui).toContain("نعرض آخر بيانات ناجحة");
    expect(ui).toContain("تعذّر تحديث الطلبات");
  });

  it("keeps the existing eight-second refresh and approve/reject API", () => {
    expect(ui).toContain("setInterval(() => void load(), 8000)");
    expect(ui).toContain("/api/admin/orders/");
    expect(ui).toContain('JSON.stringify({ action })');
  });
});
