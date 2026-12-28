import { APP_TEMPLATES, buildFromDescription } from "@/lib/hub/appConfig";

describe("app maker: a description always yields a usable config", () => {
  it.each(["متجر اسمه م مع توصيل", "متجر اسمه <> مع توصيل", "مطعم باسم x بلون أحمر"])("%s", (text) => {
    const c = buildFromDescription(text);
    expect(c).toBeDefined();
    expect(c.template in APP_TEMPLATES).toBe(true);
    expect(c.title.length).toBeGreaterThanOrEqual(2);
  });
});
