import { addRunNote, isStopMessage, takeRunNotes } from "@/lib/shamSteer";

const fake = () => {
  const rows: Array<{ id: number; run_id: string; text: string }> = [];
  let n = 0;
  return {
    exec: async (sql: string, ...a: unknown[]) => { if (/^INSERT/.test(sql)) rows.push({ id: ++n, run_id: String(a[0]), text: String(a[1]) }); },
    query: async (_sql: string, runId: string) => {
      const mine = rows.filter((r) => r.run_id === runId);
      for (const r of mine) rows.splice(rows.indexOf(r), 1);
      return mine.reverse();
    },
  } as never;
};

describe("messages sent while a Sham task works", () => {
  it("are kept per run and given to the model once, oldest first", async () => {
    const db = fake();
    await addRunNote("sham-1", "أضف اختبارات", db);
    await addRunNote("sham-1", "ولا تغيّر README", db);
    await addRunNote("sham-2", "غيره", db);
    expect(await takeRunNotes("sham-1", db)).toEqual(["أضف اختبارات", "ولا تغيّر README"]);
    expect(await takeRunNotes("sham-1", db)).toEqual([]);
    expect(await takeRunNotes("sham-2", db)).toEqual(["غيره"]);
  });
  it("a short stop word stops the task, a sentence that merely contains it is a note", () => {
    for (const t of ["توقف", "أوقف المهمة", "stop", "/stop", "إلغاء."]) expect(isStopMessage(t)).toBe(true);
    for (const t of ["لا تتوقف حتى تنتهي", "أضف زر إيقاف للتطبيق", "stop the server after the tests"]) expect(isStopMessage(t)).toBe(false);
  });
});
