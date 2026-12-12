import { readFileSync } from "node:fs";
import { join } from "node:path";

// The store listing wizard offers the AI-improved description (project "store") exactly like the job posting flow does. The bot file is too large to run
// end to end here, so this pins the wiring: the pending mode, the two buttons, the callback that resumes the wizard, and the typed-text guard.
const src = readFileSync(join(process.cwd(), "src/lib/jobsBotLogic.ts"), "utf8");

describe("jobs bot: store listing AI description review", () => {
  it("has a pending mode that remembers the step, the draft and the suggestion", () => {
    expect(src).toMatch(/mode: "store_listing_description_review"; step: StoreListingStep; data: StoreListingDraft; editingId\?: string; suggested: string/);
  });
  it("asks the bridge for the store project only when it is switched on, and offers both versions", () => {
    expect(src).toMatch(/novaAssistConfigured\("store"\)[\s\S]{0,400}improveListingText\(userId, `وصف منتج للبيع/);
    expect(src).toMatch(/"sli_use\|orig"/);
    expect(src).toMatch(/"sli_use\|ai"/);
  });
  it("the callback resumes the wizard through the shared advance step with the chosen text", () => {
    const cb = src.slice(src.indexOf('data.startsWith("sli_use|")'));
    expect(cb).toMatch(/store_listing_description_review/);
    expect(cb).toMatch(/if \(choice === "ai"\) draft\.description = pending\.suggested/);
    expect(cb).toMatch(/advanceStoreListingStep\(bot, chatId, tgUserId, pending\.step, draft, pending\.editingId\)/);
  });
  it("a typed message during the review does not leak into the next wizard step", () => {
    expect(src).toMatch(/pending\?\.mode === "store_listing_description_review"\) \{\s+await bot\.api\.sendMessage\(chatId, "اختر إحدى النسختين/);
  });
  it("saving still goes through the shared rule (saveListingCore) in the single advance function", () => {
    expect(src.match(/saveListingCore\(userId, data, editingId\)/g)?.length).toBe(1);
  });
});
