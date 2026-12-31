import { forgetUserWords, learnableWords, recordUserWords, type Db } from "@/lib/modelReading";

const fake = () => {
  const calls: { sql: string; args: unknown[] }[] = [];
  const db: Db = { exec: async (sql, ...args) => { calls.push({ sql, args }); }, query: async () => [] };
  return { db, calls };
};

describe("learning from what people write", () => {
  it("keeps a person's sentence, without their address or number", () => {
    const w = learnableWords("أخبرني عن تاريخ مدينة تدمر وكيف كانت تجارتها، وبريدي a@b.com ورقمي +963 944 123 456");
    expect(w).toContain("تدمر");
    expect(w).not.toContain("a@b.com");
    expect(w).not.toContain("944");
  });
  it("never keeps a message that speaks of a password or a key", () => {
    for (const t of ["كلمة السر لحسابي هي qwerty12345 فاحفظها عندك من فضلك", "my password is hunter2 please remember it for me later", "استعمل هذا التوكن لرفع الملفات إلى المستودع abcdef", "here: ghp_abcdefgh12345678 use it to push the branch now"]) {
      expect(learnableWords(t)).toBe("");
    }
    expect(learnableWords("مرحبا")).toBe("");
  });
  it("stores the words with who wrote them and removes them on forget", async () => {
    const { db, calls } = fake();
    await recordUserWords("sham", "chat-1", "اشرح لي كيف تعمل الخلايا الشمسية بالتفصيل من فضلك", db);
    const insert = calls.find((c) => c.sql.startsWith("INSERT"))!;
    expect(insert.args[0]).toBe("sham");
    calls.length = 0;
    await forgetUserWords("chat-1", db);
    expect(calls.find((c) => c.sql.startsWith("DELETE"))!.args[0]).toBe(insert.args[3]);
  });
});
