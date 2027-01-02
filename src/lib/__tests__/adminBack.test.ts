import fs from "fs";
import path from "path";
import { ADMIN_BACK, adminBackKeyboard, isAdminCancel } from "@/lib/adminBack";

const read = (f: string) => fs.readFileSync(path.join(__dirname, "..", f), "utf8");

describe("the owner's typed-input steps have a way back", () => {
  it("the keyboard keeps the action and adds «رجوع»; only an open admin step is cancelled", () => {
    expect((adminBackKeyboard("⏭ تخطّي") as any).keyboard.flat().map((b: any) => b.text || b)).toEqual(["⏭ تخطّي", ADMIN_BACK]);
    expect(isAdminCancel({ mode: "admin_channel" }, ADMIN_BACK)).toBe(true);
    expect(isAdminCancel({ mode: "admin_broadcast" }, "/cancel")).toBe(true);
    expect(isAdminCancel(null, ADMIN_BACK)).toBe(false);
    expect(isAdminCancel({ mode: "contact_admin_compose" }, ADMIN_BACK)).toBe(false);
  });
  it.each(["prayer", "capsule", "quiz", "nameCompat", "streak", "confession", "jobs", "match"])("%s bot cancels before it reads the typed value", (bot) => {
    const src = read(`${bot}BotLogic.ts`);
    const cancel = src.indexOf("if (isAdminCancel(");
    expect(cancel).toBeGreaterThan(-1);
    expect(cancel).toBeLessThan(src.search(/\.mode === "admin_broadcast"/));
  });
});
