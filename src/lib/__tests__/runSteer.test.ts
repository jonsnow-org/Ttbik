import { addRunNote, isStopMessage, runningShamRun, takeRunNotes } from "@/lib/runSteer";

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
  it("in the Mini App a message joins only the task of its own thread: another thread is another agent", async () => {
    const db = { exec: async () => {}, query: async () => [{ run_id: "sham-b", thread_id: "t2" }, { run_id: "sham-a", thread_id: "t1" }] } as never;
    expect(await runningShamRun(1, "v2", db, "t1")).toBe("sham-a");
    expect(await runningShamRun(1, "v2", db, "t3")).toBeNull();
    expect(await runningShamRun(1, "v2", db)).toBe("sham-b");
  });
});
