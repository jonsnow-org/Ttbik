// MEDICAL_BOT round 2026-12-25: a cancelled booking can't be confirmed, the patient's cancel reaches the facility,
// patients can update their location, a stale role-picker tap doesn't restart registration, unmatched text gets the menu.
const db = {
  users: new Map<string, any>(),
  profiles: new Map<string, any>(),
  facilities: new Map<string, any>(),
  appts: new Map<string, any>(),
};
const doctor = { id: "doc1", name: "سامر", specialty: "عظمية", facility: { id: "f1", ownerId: "500", name: "عيادة", type: "CLINIC", isDuty: false }, department: null };

jest.mock("@/lib/prisma", () => ({
  prisma: {
    medUser: {
      upsert: jest.fn(async ({ where, create }: any) => {
        if (!db.users.has(where.id)) db.users.set(where.id, { role: "PATIENT", isBanned: false, pendingAction: null, fullName: null, ...create });
        return { ...db.users.get(where.id) };
      }),
      update: jest.fn(async ({ where, data }: any) => { const u = db.users.get(where.id); Object.assign(u, data); return { ...u }; }),
      findUnique: jest.fn(async ({ where }: any) => (db.users.has(where.id) ? { ...db.users.get(where.id) } : null)),
    },
    medPatientProfile: {
      findUnique: jest.fn(async ({ where }: any) => db.profiles.get(where.userId) || null),
      upsert: jest.fn(async ({ where, update, create }: any) => {
        const cur = db.profiles.get(where.userId);
        const next = cur ? { ...cur, ...update } : { ...create };
        db.profiles.set(where.userId, next);
        return next;
      }),
      create: jest.fn(async () => { throw Object.assign(new Error("Unique constraint"), { code: "P2002" }); }),
      updateMany: jest.fn(async ({ where, data }: any) => {
        const cur = db.profiles.get(where.userId);
        if (!cur) return { count: 0 };
        Object.assign(cur, data);
        return { count: 1 };
      }),
    },
    medFacility: {
      findUnique: jest.fn(async ({ where }: any) => db.facilities.get(where.ownerId) || null),
    },
    medAppointment: {
      findUnique: jest.fn(async ({ where }: any) => (db.appts.has(where.id) ? { ...db.appts.get(where.id), doctor } : null)),
      updateMany: jest.fn(async ({ where, data }: any) => {
        const a = db.appts.get(where.id);
        if (!a) return { count: 0 };
        if (where.patientId && a.patientId !== where.patientId) return { count: 0 };
        const ok = typeof where.status === "string" ? a.status === where.status : where.status?.in ? where.status.in.includes(a.status) : true;
        if (!ok) return { count: 0 };
        Object.assign(a, data);
        return { count: 1 };
      }),
      update: jest.fn(async () => { throw new Error("unconditional update must not be used"); }),
    },
    botVisit: { upsert: jest.fn(async () => ({})) },
  },
}));

import { handleMedicalBotUpdate } from "@/lib/medicalBotLogic";

const sent: { chatId: number; text: string; opts?: any }[] = [];
const answers: { id: string; opts?: any }[] = [];
const bot: any = {
  api: {
    sendMessage: jest.fn(async (chatId: number, text: string, opts?: any) => { sent.push({ chatId, text, opts }); return {}; }),
    answerCallbackQuery: jest.fn(async (id: string, opts?: any) => { answers.push({ id, opts }); return true; }),
    sendVenue: jest.fn(async () => ({})),
    getMe: jest.fn(async () => ({ username: "MedBot" })),
  },
};
const botRow: any = { id: "bot-med", token: "1:x", template: "MEDICAL_BOT" };
const cb = (from: string, data: string) => ({ callback_query: { id: `cq-${data}`, from: { id: Number(from) }, data, message: { chat: { id: Number(from) } } } });
const text = (from: string, t: string) => ({ message: { from: { id: Number(from) }, chat: { id: Number(from), type: "private" }, text: t } });
const loc = (from: string, latitude: number, longitude: number) => ({ message: { from: { id: Number(from) }, chat: { id: Number(from), type: "private" }, location: { latitude, longitude } } });
const keyboardTexts = (opts: any): string[] => (opts?.reply_markup?.keyboard || []).flat().map((b: any) => (typeof b === "string" ? b : b.text));

beforeEach(() => {
  db.users.clear(); db.profiles.clear(); db.facilities.clear(); db.appts.clear();
  sent.length = 0; answers.length = 0;
});

describe("bookings", () => {
  it("the facility cannot confirm a booking the patient already cancelled", async () => {
    db.users.set("100", { id: "100", role: "PATIENT", isBanned: false, pendingAction: null, fullName: "مريض" });
    db.users.set("500", { id: "500", role: "CLINIC", isBanned: false, pendingAction: null });
    db.appts.set("a1", { id: "a1", patientId: "100", doctorId: "doc1", appointmentAt: new Date("2026-12-26T10:00:00Z"), status: "PENDING" });

    await handleMedicalBotUpdate(bot, botRow, cb("100", "medapptcancel|a1"));
    expect(db.appts.get("a1").status).toBe("CANCELLED");
    // the facility owner is told
    expect(sent.some((m) => m.chatId === 500 && m.text.includes("ألغى المريض حجزه"))).toBe(true);

    sent.length = 0;
    await handleMedicalBotUpdate(bot, botRow, cb("500", "medapptok|a1"));
    expect(db.appts.get("a1").status).toBe("CANCELLED");
    expect(answers.at(-1)?.opts?.text).toBe("هذا الحجز لم يعد قائمًا");
    expect(sent.some((m) => m.chatId === 100)).toBe(false); // no false "confirmed" to the patient
  });

  it("a pending booking is confirmed once; a second press is refused", async () => {
    db.users.set("500", { id: "500", role: "CLINIC", isBanned: false, pendingAction: null });
    db.appts.set("a2", { id: "a2", patientId: "100", doctorId: "doc1", appointmentAt: new Date("2026-12-26T10:00:00Z"), status: "PENDING" });
    await handleMedicalBotUpdate(bot, botRow, cb("500", "medapptok|a2"));
    expect(db.appts.get("a2").status).toBe("CONFIRMED");
    expect(sent.filter((m) => m.chatId === 100)).toHaveLength(1);
    await handleMedicalBotUpdate(bot, botRow, cb("500", "medapptno|a2"));
    expect(db.appts.get("a2").status).toBe("CONFIRMED");
    expect(sent.filter((m) => m.chatId === 100)).toHaveLength(1);
  });

  it("only the facility owner may decide", async () => {
    db.appts.set("a3", { id: "a3", patientId: "100", doctorId: "doc1", appointmentAt: new Date(), status: "PENDING" });
    await handleMedicalBotUpdate(bot, botRow, cb("777", "medapptok|a3"));
    expect(db.appts.get("a3").status).toBe("PENDING");
  });
});

describe("patient location and menus", () => {
  const registered = () => {
    db.users.set("100", { id: "100", role: "PATIENT", isBanned: false, pendingAction: null });
    db.profiles.set("100", { userId: "100", gender: "ذكر", country: "س", province: "ح", city: "ح", area: "أ", latitude: 1, longitude: 1 });
  };

  it("the patient menu has the location button and a shared location updates the profile", async () => {
    registered();
    await handleMedicalBotUpdate(bot, botRow, text("100", "/start"));
    expect(keyboardTexts(sent.at(-1)?.opts)).toContain("📍 تحديث موقعي");
    await handleMedicalBotUpdate(bot, botRow, text("100", "📍 تحديث موقعي"));
    expect(db.users.get("100").pendingAction).toEqual({ mode: "patient_edit_location" });
    await handleMedicalBotUpdate(bot, botRow, loc("100", 36.2, 37.1));
    expect(db.profiles.get("100")).toMatchObject({ latitude: 36.2, longitude: 37.1, city: "ح" });
    expect(db.users.get("100").pendingAction).toBeNull();
    expect(sent.at(-1)?.text).toContain("تم تحديث موقعك");
  });

  it("text instead of a location while updating re-asks for the location", async () => {
    registered();
    db.users.get("100").pendingAction = { mode: "patient_edit_location" };
    await handleMedicalBotUpdate(bot, botRow, text("100", "مرحبا"));
    expect(sent.at(-1)?.text).toContain("مشاركة الموقع");
  });

  it("unmatched text gets the menu instead of silence", async () => {
    registered();
    await handleMedicalBotUpdate(bot, botRow, text("100", "كلام عشوائي"));
    expect(sent.at(-1)?.text).toBe("اختر من القائمة 👇");
    expect(keyboardTexts(sent.at(-1)?.opts)).toContain("📅 حجوزاتي");
  });

  it("a stale role-picker tap from a registered patient shows the menu, not a new registration", async () => {
    registered();
    await handleMedicalBotUpdate(bot, botRow, cb("100", "medrole|PATIENT"));
    expect(db.users.get("100").pendingAction).toBeNull();
    expect(sent.at(-1)?.text).toContain("حسابك مسجّل مسبقاً");
  });

  it("registration's last step upserts (no P2002 crash for an existing profile)", async () => {
    registered();
    db.users.get("100").pendingAction = { mode: "patient_reg", step: "location", data: { gender: "أنثى", country: "س", province: "ح", city: "ح", area: "ب" } };
    await handleMedicalBotUpdate(bot, botRow, loc("100", 5, 6));
    expect(db.profiles.get("100")).toMatchObject({ gender: "أنثى", latitude: 5, longitude: 6 });
  });

  it("a facility account with no facility row is told to finish registration", async () => {
    db.users.set("600", { id: "600", role: "PHARMACY", isBanned: false, pendingAction: null });
    await handleMedicalBotUpdate(bot, botRow, text("600", "🟢 تفعيل المناوبة"));
    expect(sent.at(-1)?.text).toContain("لم يكتمل تسجيل حسابك");
    expect(db.users.get("600").pendingAction).toMatchObject({ mode: "facility_reg", step: "name", data: { targetRole: "PHARMACY" } });
  });

  it("a registered facility pressing a stale role button gets its own menu", async () => {
    db.users.set("500", { id: "500", role: "CLINIC", isBanned: false, pendingAction: null });
    db.facilities.set("500", { id: "f1", ownerId: "500", type: "CLINIC", isDuty: false, name: "عيادة" });
    await handleMedicalBotUpdate(bot, botRow, cb("500", "medrole|CLINIC"));
    expect(db.users.get("500").pendingAction).toBeNull();
    expect(keyboardTexts(sent.at(-1)?.opts)).toContain("📅 حجوزات اليوم");
  });
});
