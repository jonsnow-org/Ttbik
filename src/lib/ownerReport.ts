// The owner's ONE report (owner 2026-12-08: "instead of all these panel pages, one comprehensive report on Telegram, in the bot, for every model").
// Bot command /report (owner only) sends it: a short summary, then one message per model (Sham 1, Sham Pro, Qalam). Read-only; every section fails alone,
// so one unreadable source never hides the rest. The Mini App panel keeps only the controls (who sees which model, device sharing, T-LDM deny list, bot settings, prices).
import { prismaDb, type Db } from "@/lib/coderAuth";

type F = typeof fetch;
const trt = (v?: string | number | null): string => {
  if (v == null) return "—";
  const d = new Date(typeof v === "number" ? v * 1000 : v);
  return Number.isNaN(d.getTime()) ? "—" : new Date(d.getTime() + 3 * 3600000).toISOString().slice(5, 16).replace("T", " ") + " TRT";
};
const DECISION: Record<string, string> = { "no-change": "بلا تغيير (لم يتحسن القياس)", candidate: "مرشَّح اجتاز كل الفحوص", "rolled-back": "أُرجعت النسخة", error: "توقفت بخطأ" };
const safe = async <T>(p: Promise<T>): Promise<T | null> => p.catch(() => null);

type Served = { id: string; label: string; phase: string; heartbeatAgeS: number | null; alive: boolean; startedAt: string | null };
const servedLine = (s: Served | undefined): string => !s ? "الخدمة: لا سجل" : `الخدمة: ${s.alive ? "✅ جاهز" : s.phase === "booting" ? "⏳ يقلع" : `❌ ${s.phase}`}${s.heartbeatAgeS != null ? ` · نبضة قبل ${Math.round(s.heartbeatAgeS / 60)} د` : ""}${s.startedAt ? ` · بدأ ${trt(s.startedAt)}` : ""}`;

export async function ownerReports(db: Db = prismaDb, f: F = fetch, now = Date.now()): Promise<string[]> {
  const P = await import("@/lib/coderPanel");
  const [served, ov, qalam, users, models, meshOn] = await Promise.all([
    safe(P.modelsHealth(f, now)), safe(P.trainingOverview(f, now)), safe(P.qalamStatus(f)), safe(P.users(db)),
    safe(import("@/lib/coderModels").then((m) => m.listModels(db))), safe(import("@/lib/meshPolicy").then((m) => m.meshDevicesOn(db, true))),
  ]);
  const by = (id: string) => (served as Served[] | null)?.find((x) => x.id === id);
  const visible = (id: string) => { const m = (models || []).find((x) => x.id === id); return m ? (m.visible ? "متاح للجميع" : "للمالك فقط") : "—"; };
  const items = (m: "sham1" | "sham_pro") => (ov?.census.items || []).filter((i) => i.model === m);
  const waiting = (i: { health: string; note: string }) => i.health === "stopped" && /ينتظر دوره/.test(i.note);       // finished, queued for a Kaggle slot (5 at a time): normal, not a problem
  const isProblem = (i: { health: string; note: string }) => i.health !== "working" && !waiting(i);
  const trainLines = (m: "sham1" | "sham_pro"): string[] => {
    const list = items(m);
    if (!ov) return ["التدريب: تعذّرت القراءة الآن"];
    if (!list.length) return ["التدريب: لا دفتر ظاهر الآن"];
    const w = list.filter((i) => i.health === "working").length, q = list.filter(waiting).length, bad = list.filter(isProblem).length;
    return [`التدريب: ✅ ${w} يعمل${q ? ` · ⏳ ${q} ينتظر دوره` : ""}${bad ? ` · ⚠️ ${bad} يحتاج انتباهًا` : ""}`,
      ...list.slice(0, 14).map((i) => `${i.health === "working" ? "✅" : waiting(i) ? "⏳" : "⚠️"} ${i.name}: ${i.note}`)];
  };
  const out: string[] = [];

  // ---- summary
  const head = ["📋 تقرير المالك", `الوقت: ${trt(now / 1000)}`];
  if (users) head.push(`المستخدمون: ${users.chats} · نشطون 7 أيام: ${users.active7d} · اشتراكات: ${Object.entries(users.subscriptions).map(([k, v]) => `${k} ${v}`).join("، ") || "0"}`);
  if (ov?.gpu) head.push(`GPU هذا الأسبوع: الباقي ~${ov.gpu.leftHours} س من ${ov.gpu.quotaHours} (إعادة الضبط ${trt(ov.gpu.nextReset)})`);
  head.push(`مشاركة أجهزة المستخدمين: ${meshOn == null ? "—" : meshOn ? "تعمل" : "متوقفة"}`);
  const problems: string[] = [];
  for (const id of ["sham1", "shampro", "computer", "media"]) { const s = by(id); if (s && !s.alive) problems.push(`${s.label}: ${s.phase}`); }
  if (ov) for (const i of ov.census.items) if (isProblem(i) && i.model !== "nova") problems.push(`${i.name}: ${i.note}`);
  head.push(problems.length ? `⚠️ مشاكل (${problems.length}):\n${problems.slice(0, 12).map((p) => "• " + p).join("\n")}` : "✅ لا مشاكل ظاهرة الآن");
  out.push(head.join("\n"));

  // ---- Sham 1
  const s1 = ["🟢 شام 1 (المبني من الصفر)", `الظهور: ${visible("sham")}`, servedLine(by("sham1")), ...trainLines("sham1")];
  out.push(s1.join("\n").slice(0, 3900));

  // ---- Sham Pro
  const sp = ["🟣 شام برو", `الظهور: ${visible("sham_v2")}`, servedLine(by("shampro")), `الحاسوب: ${servedLine(by("computer")).replace("الخدمة: ", "")}`, `الوسائط (صورة/صوت/فيديو): ${servedLine(by("media")).replace("الخدمة: ", "")}`];
  const tools = await safe(import("@/lib/shamExec").then((m) => m.shamTools(true, true).length));
  sp.push(`الأدوات: ${tools ?? "—"} · T-LDM: تلقائي لكل المستخدمين برأسه المستقل`);
  const deny = await safe(import("@/lib/tldmPolicy").then(async (m) => (await m.refreshTldmPolicy(db, "sham_v2", true)).deny.length));
  sp.push(`قائمة منع المالك: ${deny ?? "—"} نمط`);
  const st = ov?.selfTrain?.sham_pro?.status;
  if (st) sp.push(`التدريب الذاتي: النسخة ${st.version} · جولات ${st.rounds} · دُمجت ${st.promoted} · أُرجعت ${st.rolled_back}${st.last_round ? `\nآخر جولة: ${DECISION[st.last_round.decision || ""] || st.last_round.decision || "—"} في ${trt(st.last_round.at)}` : ""}`);
  else sp.push(`التدريب الذاتي: ${ov?.selfTrain?.sham_pro?.why || "لا جولة منشورة بعد"}`);
  sp.push(...trainLines("sham_pro"));
  out.push(sp.join("\n").slice(0, 3900));

  // ---- Qalam
  const q = ["🪶 قلم (قيد التدريب، غير مخدوم)"];
  if (!qalam) q.push("تعذّرت قراءة حالة التدريب الآن");
  else if (!qalam.started) q.push("لم تُنفَّذ أي جولة تدريب بعد");
  else {
    const l = qalam.last as any;
    if (l.path === "decompose") {
      const DEC: Record<string, string> = { candidate: "دُمج الصالح", "no-change": "لم يتحسن القياس فلم يُدمج شيء", "rolled-back": "أُرجع الدمج لأن الفحص الحي ساء" };
      q.push(`المسار: النسخة تُدرَّب ثم تُفكَّك وتُقاس وتُصلَح ويُدمج الصالح · أدوات: ${l.tools}`);
      q.push(`الخطوة: ${l.end_step}`);
      q.push(`آخر جولة: ${DEC[l.decision] || l.decision} · مكوّنات مدموجة ${Array.isArray(l.merged_components) ? l.merged_components.length : 0} · مُصلَح ${Array.isArray(l.repaired) ? l.repaired.length : 0}`);
      const f = (o: any) => (o ? Object.entries(o).map(([k, v]) => `${k} ${Number(v).toFixed(2)}`).join(" · ") : "—");
      q.push(`الخسارة قبل: ${f(l.loss_before)}`);
      q.push(`الخسارة بعد: ${f(l.loss_after)}`);
      q.push(`اختيار الأداة الصحيحة: ${(Number(l.tool_choice_before) * 100).toFixed(0)}٪ ← ${(Number(l.tool_choice_after) * 100).toFixed(0)}٪`.replace("←", "إلى"));
    } else {
      q.push(`الخطوة: ${l.end_step} من ${l.total_steps} المخطَّطة`);
      q.push(`خسارة بيانات الاختبار: ${Number(l.held_after).toFixed(3)} (قبل الشريحة ${Number(l.held_before).toFixed(3)})`);
    }
    const REC: Record<string, string> = { continue: "استمر: ما زال يتحسن", plateau: "ثبات: غيّر البيانات لا الخطوات", investigate: "افحص: تراجع مقياس", candidate_to_stop: "مرشح للتوقف: القرار لك", measure: "يلزم مزيد من القياسات" };
    if (l.governor?.recommendation) q.push(`🧭 ${REC[l.governor.recommendation] || "توصية المراقب: " + l.governor.recommendation}`);
    const curve = qalam.curve as { held_loss: number }[];
    if (curve.length > 1) q.push(`آخر القياسات: ${curve.slice(-6).map((p) => p.held_loss.toFixed(2)).join(" ، ")}`);
    const n = Array.isArray((qalam.samples as any)?.samples) ? (qalam.samples as any).samples.length : 0;
    if (n) q.push(`عيّنات النص المولَّدة: ${n} (آخر شريحة)`);
  }
  q.push("الاختبار: مسار المالك فقط؛ لا يظهر لأي مستخدم");
  out.push(q.join("\n").slice(0, 3900));
  return out;
}
