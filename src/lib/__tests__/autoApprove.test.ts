// Automatic approvals (owner 2026-12-17): the pure decision rules behind every bot that used to wait for the owner.
jest.mock("@/lib/prisma", () => ({ prisma: {} }));
import { moderateFields, moderateAdTarget, dupKey } from "@/lib/autoApprove/textRules";
import { judgeTrc20Receipt, tronHexToBase58, MIN_CONFIRMATIONS } from "@/lib/usdtVerify";
import { nsfwVerdict, faceVerdict } from "@/lib/autoApprove/imageSafety";
import { decideWithdrawal, AUDIT_HOLD_MS } from "@/lib/autoApprove/withdrawAuto";
import { verifyPrechecks } from "@/lib/autoApprove/matchAuto";
import { moderateJobPosting, moderateListingText } from "@/lib/autoApprove/jobsAuto";
import { mediaTitleSignals, mediaVerdict } from "@/lib/autoApprove/mediaAuto";

describe("TRON addresses", () => {
  it("encodes the USDT contract to its public base58 address", () => {
    expect(tronHexToBase58("41a614f803b6fd780986a42c78ec9c7f77e6ded13c")).toBe("TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t");
    expect(tronHexToBase58("a614f803b6fd780986a42c78ec9c7f77e6ded13c")).toBe("TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t");
    expect(tronHexToBase58("zz")).toBe("");
  });
});

describe("judgeTrc20Receipt (USDT-TRC20 by transaction id)", () => {
  const toHex = "1111111111111111111111111111111111111111";
  const fromHex = "2222222222222222222222222222222222222222";
  const to = tronHexToBase58(toHex);
  const pad = (h: string) => "0".repeat(24) + h;
  const receipt = (over: Record<string, unknown> = {}, atomic = 10_000_123) => ({
    id: "ab".repeat(32), blockNumber: 1000, blockTimeStamp: 1_800_000_000_000, contract_address: "41a614f803b6fd780986a42c78ec9c7f77e6ded13c",
    receipt: { result: "SUCCESS" },
    log: [{ address: "a614f803b6fd780986a42c78ec9c7f77e6ded13c", topics: ["ddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef", pad(fromHex), pad(toHex)], data: atomic.toString(16).padStart(64, "0") }],
    ...over,
  });
  it("approves a confirmed transfer to our address that covers the amount", () => {
    const r = judgeTrc20Receipt(receipt(), false, 1000 + MIN_CONFIRMATIONS, to, 10);
    expect(r.status).toBe("ok");
    expect(r.amount).toBeCloseTo(10.000123);
    expect(r.from).toBe(tronHexToBase58(fromHex));
  });
  it("waits (never rejects) while confirmations are missing; solidified counts as final", () => {
    expect(judgeTrc20Receipt(receipt(), false, 1005, to, 10)).toMatchObject({ status: "pending", found: true, confirmations: 6 });
    expect(judgeTrc20Receipt(receipt(), true, 1005, to, 10).status).toBe("ok");
  });
  it("not found yet is pending, not a rejection", () => {
    expect(judgeTrc20Receipt({}, false, 1, to, 10)).toMatchObject({ status: "pending", found: false });
  });
  it("rejects a failed contract call, another token, another recipient, too little money", () => {
    expect(judgeTrc20Receipt(receipt({ receipt: { result: "REVERT" } }), true, 2000, to, 10).status).toBe("invalid");
    expect(judgeTrc20Receipt(receipt({ contract_address: "41" + "3".repeat(40) }), true, 2000, to, 10).reason).toMatch(/not a USDT/);
    expect(judgeTrc20Receipt(receipt(), true, 2000, tronHexToBase58("4".repeat(40)), 10).reason).toMatch(/recipient/);
    expect(judgeTrc20Receipt(receipt(), true, 2000, to, 10.5).reason).toMatch(/too low/);
  });
  it("unique-amount mode needs the exact atomic amount; old transfers are refused", () => {
    expect(judgeTrc20Receipt(receipt(), true, 2000, to, 0, { exactAtomic: 10_000_123 }).status).toBe("ok");
    expect(judgeTrc20Receipt(receipt(), true, 2000, to, 0, { exactAtomic: 10_000_124 }).reason).toMatch(/exactly/);
    expect(judgeTrc20Receipt(receipt(), true, 2000, to, 10, { notBeforeMs: 1_800_000_000_000 + 3_600_000 }).reason).toMatch(/older/);
  });
});

describe("text rules", () => {
  it("accepts a normal post", () => {
    expect(moderateFields([{ label: "العنوان", value: "مطلوب محاسب بخبرة سنتين", required: true }, { label: "التواصل", value: "@company_hr", allowContact: true }]).ok).toBe(true);
  });
  it("gives fixable reasons: missing, too long, contact in the wrong field, scam, link spam", () => {
    const r = moderateFields([
      { label: "العنوان", value: "", required: true },
      { label: "الوصف", value: "x".repeat(30) + " تواصل 0555 123 4567 رسوم تسجيل مقدمة https://a.com https://b.com https://c.com", max: 50 },
    ]);
    expect(r.ok).toBe(false);
    expect(r.reasons.join(" ")).toMatch(/مطلوب/);
    expect(r.reasons.join(" ")).toMatch(/أطول/);
    expect(r.reasons.join(" ")).toMatch(/وسيلة تواصل/);
    expect(r.reasons.join(" ")).toMatch(/احتيال/);
    expect(r.reasons.join(" ")).toMatch(/روابط كثيرة/);
  });
  it("flags floods and shorteners", () => {
    expect(moderateFields([{ label: "الوصف", value: "!!!!!!!!!!!!!!!!" }]).ok).toBe(false);
    expect(moderateFields([{ label: "الوصف", value: "see bit.ly/abc" }]).reasons.join()).toMatch(/مختصر/);
  });
  it("duplicate keys ignore case, diacritics and punctuation", () => {
    expect(dupKey("مطلوبٌ محاسب!", "خبرة")).toBe(dupKey("مطلوب   محاسب", "خبرة."));
    expect(dupKey("a")).not.toBe(dupKey("b"));
  });
  it("ad targets", () => {
    expect(moderateAdTarget("LINK", "https://example.com/page").ok).toBe(true);
    expect(moderateAdTarget("LINK", "ftp://x").ok).toBe(false);
    expect(moderateAdTarget("LINK", "https://example.com/app.apk").ok).toBe(false);
    expect(moderateAdTarget("TELEGRAM", "@my_channel").ok).toBe(true);
    expect(moderateAdTarget("TELEGRAM", "my channel").ok).toBe(false);
  });
});

describe("image verdicts", () => {
  const base = { Porn: 0, Hentai: 0, Sexy: 0, Neutral: 1, Drawing: 0 };
  it("strict (dating) refuses porn and immodest photos, public refuses only explicit ones", () => {
    expect(nsfwVerdict(base).ok).toBe(true);
    expect(nsfwVerdict({ ...base, Porn: 0.9 }).ok).toBe(false);
    expect(nsfwVerdict({ ...base, Sexy: 0.7 }, "strict").ok).toBe(false);
    expect(nsfwVerdict({ ...base, Sexy: 0.7 }, "public").ok).toBe(true);
    expect(nsfwVerdict({ ...base, Sexy: 0.9 }, "public").ok).toBe(false);
  });
  it("a badge selfie needs exactly one clear, big enough face", () => {
    expect(faceVerdict([{ prob: 0.99, areaRatio: 0.2 }]).ok).toBe(true);
    expect(faceVerdict([]).ok).toBe(false);
    expect(faceVerdict([{ prob: 0.99, areaRatio: 0.2 }, { prob: 0.95, areaRatio: 0.1 }]).reasons[0]).toMatch(/أكثر من وجه/);
    expect(faceVerdict([{ prob: 0.99, areaRatio: 0.01 }]).reasons[0]).toMatch(/صغير/);
    expect(faceVerdict([{ prob: 0.5, areaRatio: 0.3 }]).ok).toBe(false);
  });
  it("badge prechecks: forwarded, reused by someone else, same as the profile photo", () => {
    expect(verifyPrechecks({ userId: "1", fileId: "f", fileUniqueId: "u", forwarded: false }, null)).toEqual([]);
    expect(verifyPrechecks({ userId: "1", fileId: "f", fileUniqueId: "u", forwarded: true }, null)[0]).toMatch(/توجيه/);
    expect(verifyPrechecks({ userId: "1", fileId: "f", fileUniqueId: "u", forwarded: false }, "2")[0]).toMatch(/حساب آخر/);
    expect(verifyPrechecks({ userId: "1", fileId: "f", fileUniqueId: "u", forwarded: false }, "1")).toEqual([]);
    expect(verifyPrechecks({ userId: "1", fileId: "f", fileUniqueId: "u", forwarded: false, profilePhotoUniqueIds: ["u"] }, null)[0]).toMatch(/صورة ملفك/);
  });
});

describe("withdrawal rules", () => {
  const f = { amount: 10, destination: "TSVES7iRYHCrGbJ9UzJzxypDXQY65KTgsn", isTon: false, multiAccountFlag: false, requestAgeMs: 0, userPaid24h: 0, platformPaid24h: 0, tonConfigured: true };
  it("TRC20 within limits: approved by the rules (transfer needs a TRON signer)", () => expect(decideWithdrawal(f).action).toBe("approve_manual_trc20"));
  it("TON within limits with a configured hot wallet: paid automatically", () => expect(decideWithdrawal({ ...f, destination: "UQ-ton", isTon: true }).action).toBe("pay_ton"));
  it("bad address or flagged account: rejected (refund) with a reason", () => {
    expect(decideWithdrawal({ ...f, destination: "hello" })).toMatchObject({ action: "reject" });
    expect(decideWithdrawal({ ...f, multiAccountFlag: true })).toMatchObject({ action: "reject" });
  });
  it("big amounts rest 24 h, then go; caps make it wait, never ask the owner", () => {
    expect(decideWithdrawal({ ...f, amount: 50 }).action).toBe("wait");
    expect(decideWithdrawal({ ...f, amount: 50, requestAgeMs: AUDIT_HOLD_MS + 1 }).action).toBe("approve_manual_trc20");
    expect(decideWithdrawal({ ...f, userPaid24h: 95 }).action).toBe("wait");
    expect(decideWithdrawal({ ...f, platformPaid24h: 295 }).action).toBe("wait");
  });
});

describe("jobs and media", () => {
  it("job post rules", () => {
    const ok = { title: "مطلوب سائق", keywords: "سائق نقل", governorate: "دمشق", city: "المزة", description: "دوام كامل", contactValue: "@hr_team", workersCount: 2 };
    expect(moderateJobPosting(ok).ok).toBe(true);
    expect(moderateJobPosting({ ...ok, description: "اربح 500$ يومياً ادفع أولاً رسوم تسجيل مقدمة" }).ok).toBe(false);
    expect(moderateJobPosting({ ...ok, title: "" }).ok).toBe(false);
    expect(moderateJobPosting({ ...ok, workersCount: 0 }).ok).toBe(false);
    expect(moderateListingText({ title: "هاتف مستعمل", description: "بحالة ممتازة" }).ok).toBe(true);
  });
  it("media posts: hard title rules hide, an adult title needs the image to agree", () => {
    expect(mediaVerdict(mediaTitleSignals("funny cats"), { ok: true, reasons: [], sexy: 0.1 }).hidden).toBe(false);
    expect(mediaVerdict(mediaTitleSignals("stolen cards cvv shop"), null).hidden).toBe(true);
    expect(mediaVerdict(mediaTitleSignals("sexy dance"), { ok: true, reasons: [], sexy: 0.1 }).hidden).toBe(false);
    expect(mediaVerdict(mediaTitleSignals("sexy dance"), { ok: true, reasons: [], sexy: 0.6 }).hidden).toBe(true);
    expect(mediaVerdict(mediaTitleSignals("x"), { ok: false, reasons: ["صورة إباحية أو جنسية"], sexy: 0 }).hidden).toBe(true);
  });
});
