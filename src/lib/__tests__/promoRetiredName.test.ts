import { dropRetiredName } from "@/lib/promoSupervisor";

it("takes the retired name out of a saved pitch and nothing else", () => {
  expect(dropRetiredName("NOVA AI: a free assistant")).toBe("a free assistant");
  expect(dropRetiredName("مساعد شام (NOVA AI) مجاني")).toBe("مساعد شام مجاني");
  expect(dropRetiredName("Sham AI · NOVA AI")).toBe("Sham AI");
  expect(dropRetiredName("join https://t.me/NovaAI_sy_bot now")).toBe("join https://t.me/NovaAI_sy_bot now");
  expect(dropRetiredName("SHAM AI, unchanged — text")).toBe("SHAM AI, unchanged — text");
});
