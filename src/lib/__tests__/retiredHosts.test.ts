import { firstLive, isRetiredUrl } from "@/lib/retiredHosts";
import { qalamBases } from "@/lib/qalamHost";

describe("retired hosts (the deleted Oracle VM)", () => {
  it("knows the old address in every form, and only that", () => {
    expect(isRetiredUrl("https://89-168-89-15.sslip.io/coder-sbx", {})).toBe(true);
    expect(isRetiredUrl("https://athar.89-168-89-15.sslip.io", {})).toBe(true);
    expect(isRetiredUrl("http://89.168.89.15:8800", {})).toBe(true);
    expect(isRetiredUrl("https://ttbik.vercel.app", {})).toBe(false);
    expect(isRetiredUrl("https://89-168-89-16.sslip.io", {})).toBe(false);
    expect(isRetiredUrl("", {})).toBe(false);
    expect(isRetiredUrl("not a url", {})).toBe(false);
    expect(isRetiredUrl("https://x.old.example", { RETIRED_HOSTS: "old.example" })).toBe(true);
  });
  it("picks the first live address, else the fallback", () => {
    expect(firstLive(["https://athar.89-168-89-15.sslip.io", undefined], "https://front", {})).toBe("https://front");
    expect(firstLive(["", "https://live.example"], "https://front", {})).toBe("https://live.example");
  });
  it("Qalam never waits on the retired address", () => {
    expect(qalamBases({ QALAM_URL: "https://89-168-89-15.sslip.io/qalam-srv" })).toEqual(["http://qalam:8800"]);
  });
});
