import { lessonsOf, saveLesson, teachCommand, type Db } from "@/lib/modelLessons";

describe("a model learns from a picture or a sound only when the owner teaches it", () => {
  test("the lesson command names the model; an ordinary caption is not a lesson", () => {
    expect(teachCommand("/علّم قطة بيضاء على الكرسي")).toEqual({ model: "sham", caption: "قطة بيضاء على الكرسي" });
    expect(teachCommand("/علم قلم صوت المطر")).toEqual({ model: "qalam", caption: "صوت المطر" });
    expect(teachCommand("ما هذه الصورة؟")).toBeNull();
    expect(teachCommand("علّم قطة")).toBeNull();
    expect(teachCommand("/علّم قط")).toBeNull();
  });
  test("Qalam's lessons are kept in its own store, within the size limit", async () => {
    const rows: unknown[][] = [];
    const db: Db = { exec: async (sql, ...a) => { if (/^INSERT/.test(sql)) rows.push(a); }, query: async <T,>() => rows.map((r) => ({ kind: r[2], b64: r[3], caption: r[4] })) as never as T[] };
    expect(await saveLesson("qalam", { kind: "image", b64: "aGk=", caption: "قطة بيضاء" }, db)).toBe(true);
    expect(await saveLesson("sham", { kind: "image", b64: "aGk=", caption: "قطة بيضاء" }, db)).toBe(false);
    expect(await saveLesson("qalam", { kind: "image", b64: "a".repeat(1_600_000), caption: "كبيرة جدا" }, db)).toBe(false);
    expect((await lessonsOf("qalam", db)).length).toBe(1);
  });
});
