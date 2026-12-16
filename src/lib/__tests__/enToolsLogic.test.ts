// The English free tools added in the 2026-12-16 round: number to words, Hijri conversion, settle-up.
import { wholeToWords } from "@/components/en/EnNumberWords";
import { fromHijri, hijriParts } from "@/components/en/EnHijri";
import { settle } from "@/components/en/EnSplitBill";

describe("English free tools", () => {
  it("spells numbers", () => {
    expect(wholeToWords("0")).toBe("zero");
    expect(wholeToWords("42")).toBe("forty-two");
    expect(wholeToWords("1250")).toBe("one thousand two hundred fifty");
    expect(wholeToWords("1000001")).toBe("one million one");
  });
  it("converts Hijri both ways (Umm al-Qura)", () => {
    const g = fromHijri(1447, 9, 1);
    expect(g).not.toBeNull();
    expect(hijriParts(g!)).toEqual([1447, 9, 1]);
    expect(fromHijri(1447, 1, 31)).toBeNull();
  });
  it("settles shared costs with the fewest payments", () => {
    const m = settle([{ name: "A", paid: 60 }, { name: "B", paid: 30 }, { name: "C", paid: 0 }]);
    expect(m).toEqual([{ from: "C", to: "A", amount: 30 }]);
  });
});
