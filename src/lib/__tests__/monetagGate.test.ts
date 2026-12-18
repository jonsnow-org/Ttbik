import { inPagePushZone, GATE_HOST } from "../monetagGate";

describe("inPagePushZone", () => {
  it("loads each address's own zone and never on private pages", () => {
    expect(inPagePushZone("ttbik.vercel.app", "/")).toBe("11710148");
    expect(inPagePushZone("ttbik.vercel.app", "/admin")).toBeNull();
    expect(inPagePushZone("ttbik.vercel.app", "/zenobia/x.html")).toBeNull();
    expect(inPagePushZone("ttbik-git-x.vercel.app", "/")).toBeNull();
    expect(inPagePushZone("3000-x.instabox.tech", "/")).toBeNull();
    expect(inPagePushZone(GATE_HOST, "/")).toBe("12062586");
    expect(inPagePushZone(GATE_HOST, "/mini-app")).toBe("12062586");
    for (const p of ["/admin", "/admin/bots", "/match-app/x", "/pay/1", "/order/A", "/service/media-bot-premium", "/zenobia/x.html", "/api/x", "/fadaa"]) expect(inPagePushZone(GATE_HOST, p)).toBeNull();
    expect(inPagePushZone(GATE_HOST, "/payments-guide")).toBe("12062586");   // a prefix must be a whole path segment
  });
});
