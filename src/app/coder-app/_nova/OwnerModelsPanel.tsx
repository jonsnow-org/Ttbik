"use client";
// Owner panel, Models tab: WHO can use each model (one switch per model, wired to the same access check the bot and the model picker use, src/lib/coderModels.ts modelUsableBy),
// the device-sharing switch and the T-LDM deny list. Controls only (media engines and Studio health moved to the owner report, src/lib/ownerReport.ts). Server decides; the owner is checked on every call.
import { useCallback, useEffect, useState } from "react";
import { MESH_URL, MODEL_MESH } from "@/lib/meshNode";
import { Button, Cell, Input, Section, Switch } from "@telegram-apps/telegram-ui";

type Api = <T = any>(op: string, body?: Record<string, unknown>) => Promise<T>;
type OwnerModel = { id: string; name: { ar: string; en: string }; price_stars: number | null; visible: boolean; isDefault: boolean; ready: boolean; access?: "everyone" | "owner_only" | "on_but_not_ready" };

const MESH_LABEL: Record<string, string> = { sham: "Sham 1", sham_v2: "Sham Pro" };

export function accessText(m: OwnerModel, ar: boolean): string {
  const a = m.access || (m.visible ? (m.ready ? "everyone" : "on_but_not_ready") : "owner_only");
  if (a === "everyone") return ar ? "✅ متاح لجميع المستخدمين في البوت وفي التطبيق" : "✅ Visible to all users in the bot and the app";
  if (a === "on_but_not_ready") return ar ? "⚠️ مفعّل للجميع لكنه غير جاهز بعد (لا يوجد توكن الاستوديو)، لذلك لا يراه غيرك" : "⚠️ Switched on for everyone but not ready (no Studio token), so only you see it";
  return ar ? "🔒 مخفي: للمالك فقط الآن. غيرك لا يراه ولا يستطيع استخدامه" : "🔒 Owner only right now. Nobody else can see or pick it";
}

export default function OwnerModelsPanel({ ar, api, haptic, models, reload }: { ar: boolean; api: Api; haptic: (k: "success" | "error") => void; models: OwnerModel[]; reload: () => void | Promise<void> }) {
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState("");
  const [meshOn, setMeshOn] = useState<boolean | null>(null);
  const [meshNodes, setMeshNodes] = useState<Record<string, number>>({});
  const [denyText, setDenyText] = useState("");
  const [denySaved, setDenySaved] = useState("");
  // the AI supply of the projects (src/lib/aiSupply.ts): one switch per project and the engine order (Groq first, Sham Pro as the backup)
  type AiSupplyState = { projects: Record<string, boolean>; engine: string };
  type AiStats = Record<string, { ok: boolean; ms: number; at: number; error?: string }>;
  const engineLabel = (k: string) => ({ groq: "Groq", sham_pro: "Sham Pro", gemini: "Gemini", openrouter: "OpenRouter", cerebras: "Cerebras", custom: "Custom" } as Record<string, string>)[k] || k;
  const [aiSupply, setAiSupply] = useState<AiSupplyState | null>(null);
  const [aiStats, setAiStats] = useState<AiStats>({});
  const [aiPing, setAiPing] = useState<Record<string, { configured: boolean; ok: boolean; ms: number; error?: string }> | null>(null);
  useEffect(() => { void api<{ supply?: AiSupplyState; stats?: AiStats }>("ai_supply").then((r) => { if (r.supply) setAiSupply(r.supply); setAiStats(r.stats || {}); }).catch(() => null); }, [api]);
  const saveAi = async (patch: { projects?: Record<string, boolean>; engine?: string }) => {
    setBusy("ai"); setErr("");
    try { const r = await api<{ supply?: AiSupplyState; stats?: AiStats }>("ai_supply", patch); if (r.supply) setAiSupply(r.supply); setAiStats(r.stats || {}); haptic("success"); }
    catch (e: any) { setErr(String(e?.message || e)); haptic("error"); }
    setBusy("");
  };
  const testAi = async () => {
    setBusy("ai-test"); setErr(""); setAiPing(null);
    try { const r = await api<{ ping?: Record<string, { configured: boolean; ok: boolean; ms: number; error?: string }> }>("ai_supply_test"); setAiPing(r.ping || null); haptic("success"); }
    catch (e: any) { setErr(String(e?.message || e)); haptic("error"); }
    setBusy("");
  };
  const name = (m: { id: string; name?: { ar: string; en: string } }) => (m.name && (ar ? m.name.ar : m.name.en)) || m.id;
  useEffect(() => { void api<{ policy?: { deny?: string[] } }>("tldm_policy", { for: "all" }).then((r) => {
    const d = (r.policy?.deny || []).join("\n");
    setDenyText(d); setDenySaved(d);
  }).catch(() => null); }, [api]);
  // the owner's ONE switch for users' devices in the terminal mesh (src/lib/meshPolicy.ts); users never see anything about it
  const loadMesh = useCallback(async () => {
    try { setMeshOn(Boolean((await api<{ on?: boolean }>("mesh_devices")).on)); } catch { setMeshOn(null); }
    const out: Record<string, number> = {};
    await Promise.all(Object.entries(MODEL_MESH).filter(([model]) => model !== "coder").map(async ([, mesh]) => {
      try { const r = await fetch(`${MESH_URL}/m/${mesh}/health`, { cache: "no-store" }); out[mesh] = Number((await r.json()).nodes_online) || 0; } catch { out[mesh] = -1; }
    }));
    setMeshNodes(out);
  }, [api]);
  useEffect(() => { void loadMesh(); const id = setInterval(() => void loadMesh(), 20000); return () => clearInterval(id); }, [loadMesh]);
  const setVisible = async (m: OwnerModel, visible: boolean) => {
    setBusy("vis-" + m.id);
    try { await api("model_update", { id: m.id, visible }); haptic("success"); await reload(); } catch (e: any) { setErr(String(e?.message || e)); haptic("error"); }
    setBusy("");
  };
  const access = true;
  return (
    <>
      {access && <>
      <Section
        header={ar ? "👁 من يستطيع استخدام كل نموذج؟" : "👁 Who can use each model?"}
        footer={ar
          ? "المفتاح يتحكم في ظهور النموذج لجميع المستخدمين في البوت وفي قائمة النماذج بالتطبيق معًا. أنت المالك تستخدم كل النماذج دائمًا حتى المخفية. النموذج غير الجاهز لا يظهر لغيرك حتى لو فعّلته. الأسعار في تبويب «التسعير»."
          : "The switch shows or hides the model for all users in the bot and in the app's model list together. You, the owner, always see every model. A model that is not ready stays hidden from others even when switched on. Prices are in the Pricing tab."}
      >
        {models.map((m) => (
          <div key={m.id}>
            <Cell Component="label" multiline subtitle={accessText(m, ar)}
              after={<Switch checked={Boolean(m.visible)} disabled={busy === "vis-" + m.id} onChange={(e) => void setVisible(m, e.currentTarget.checked)} />}>
              {ar ? `${name(m)}: ${m.visible ? "متاح لجميع المستخدمين" : "مخفي"}` : `${name(m)}: ${m.visible ? "available to all users" : "hidden"}`}
            </Cell>
          </div>
        ))}
      </Section>
      <Section
        header={ar ? "🕸 شبكة الأجهزة" : "🕸 Device mesh"}
        footer={ar
          ? "مفتاح واحد لكل المستخدمين، مطفأ افتراضيًا. عند تشغيله ينضم جهاز كل مستخدم أثناء فتح التطبيق إلى شبكة النموذج الذي اختاره فقط، بصمت ودون أي إشعار. الجهاز لا ينفّذ أوامر لأحد، يقدّم حوسبة قابلة للتحقق ودروسًا موثّقة فقط، ولا يشارك بيانات شخصية، وقائمة المنع تنطبق. عند إطفائه تغادر الأجهزة خلال نصف دقيقة."
          : "One switch for all users, off by default. When on, each user's device joins the mesh of the model they selected while the app is open, silently with no notice. A device never runs commands for anyone, offers only verifiable compute and verified lessons, shares no personal data, and the deny list applies. When off, devices leave within half a minute."}
      >
        <Cell Component="label" multiline
          subtitle={Object.entries(MODEL_MESH).filter(([model]) => model !== "coder").map(([model, mesh]) => `${MESH_LABEL[model]}: ${meshNodes[mesh] === undefined ? "…" : meshNodes[mesh] < 0 ? "?" : meshNodes[mesh]}`).join(" · ")}
          after={<Switch checked={Boolean(meshOn)} disabled={meshOn === null || busy === "mesh"} onChange={async (e) => {
            const on = e.currentTarget.checked; setBusy("mesh"); setErr("");
            try { const r = await api<{ on?: boolean }>("mesh_devices", { on }); setMeshOn(Boolean(r.on)); haptic("success"); }
            catch (err: any) { setErr(String(err?.message || err)); haptic("error"); }
            setBusy(""); void loadMesh();
          }} />}>
          {ar ? (meshOn ? "أجهزة المستخدمين: مشاركة" : "أجهزة المستخدمين: متوقفة") : (meshOn ? "Users' devices: sharing" : "Users' devices: off")}
        </Cell>
      </Section>
      <Section
        header={ar ? "🛡 قائمة منع المالك (T-LDM)" : "🛡 Owner deny list (T-LDM)"}
        footer={ar
          ? "T-LDM يعمل تلقائيًا لجميع المستخدمين على شام برو، برأسه المستقل، دون أي مفتاح. هذه القائمة هي الضمانة الوحيدة: كل أمر يطابق نمطًا فيها يُرفض عند الجميع ولا يمكن تجاوزه، وتنطبق كذلك على شبكة الأجهزة."
          : "T-LDM runs automatically for every user on Sham Pro, with its own head, with no switch. This list is the one guarantee: any command matching a pattern here is refused for everybody and cannot be overridden; it also applies to the device mesh."}
      >
        <Input header={ar ? "قائمة منع المالك (سطر لكل نمط، أو re:تعبير). لا يمكن لأي مستخدم تجاوزها." : "Owner deny list (one pattern per line, or re:regex). Users cannot override it."}
          value={denyText} onChange={(e) => setDenyText(e.currentTarget.value)}
          after={<Button size="s" mode="bezeled" loading={busy === "tldm-deny"} disabled={denyText === denySaved} onClick={async () => {
            setBusy("tldm-deny"); setErr("");
            try { const r = await api<{ policy?: { deny?: string[] } }>("tldm_policy", { for: "all", deny: denyText }); const d = (r.policy?.deny || []).join("\n"); setDenyText(d); setDenySaved(d); haptic("success"); }
            catch (err: any) { setErr(String(err?.message || err)); haptic("error"); }
            setBusy("");
          }}>{ar ? "حفظ المنع" : "Save list"}</Button>} />
      </Section>
      <Section
        header={ar ? "🤖 إمداد المشاريع بالذكاء" : "🤖 AI supply for the projects"}
        footer={ar
          ? "مفتاح لكل مشروع: يوقف أو يشغّل أزرار الذكاء (المساعد وتحسين النص) في بوتاته وتطبيقاته. المحرك: Groq أولًا وشام برو احتياطًا (الافتراضي)، أو Groq فقط، أو شام برو فقط (أبطأ لكن على خادمنا)."
          : "One switch per project turns the AI buttons (assistant, improve my text) in its bots and apps on or off. Engine: Groq first with Sham Pro as the backup (default), Groq only, or Sham Pro only (slower, on our server)."}
      >
        {([["match", ar ? "💞 التعارف" : "💞 Dating"], ["ads", ar ? "📢 الإعلانات" : "📢 Ads"], ["media", ar ? "🎬 الوسائط" : "🎬 Media"], ["store", ar ? "🛒 المتجر والوظائف" : "🛒 Store & jobs"], ["tools", ar ? "🧰 أدوات الموقع" : "🧰 Site tools"], ["hub", ar ? "🧩 بوتات صنّاع المحتوى" : "🧩 Creator-hub bots"], ["faq", ar ? "📚 بوتات المعرفة (أسئلة العملاء)" : "📚 Knowledge bots (customer questions)"]] as const).map(([id, label]) => (
          <Cell key={id} Component="label" after={<Switch checked={aiSupply ? aiSupply.projects[id] !== false : true} disabled={!aiSupply || busy === "ai"}
            onChange={(e) => void saveAi({ projects: { [id]: e.currentTarget.checked } })} />}>{label}</Cell>
        ))}
        <Cell multiline subtitle={ar ? "اختر ما يُسأل أولًا" : "Choose what is asked first"}>
          {([["groq_first", ar ? "Groq ثم شام برو" : "Groq, then Sham Pro"], ["groq_only", ar ? "Groq فقط" : "Groq only"], ["sham_only", ar ? "شام برو فقط" : "Sham Pro only"]] as const).map(([id, label]) => (
            <Button key={id} size="s" mode={aiSupply?.engine === id ? "filled" : "bezeled"} disabled={!aiSupply || busy === "ai"} style={{ margin: 2 }} onClick={() => void saveAi({ engine: id })}>{label}</Button>
          ))}
        </Cell>
        <Cell multiline subtitle={aiPing
          ? Object.entries(aiPing).map(([k, v]) => `${engineLabel(k)}: ${!v.configured ? (ar ? "غير مهيأ" : "not set up") : v.ok ? `✅ ${v.ms} ms` : `❌ ${v.error || ""}`}`).join("  ·  ")
          : Object.entries(aiStats).map(([k, v]) => `${engineLabel(k)}: ${v.ok ? "✅" : "❌"} ${v.ms} ms`).join("  ·  ") || (ar ? "لا استدعاءات بعد على هذا الخادم" : "No calls yet on this server")}
          after={<Button size="s" mode="bezeled" loading={busy === "ai-test"} onClick={() => void testAi()}>{ar ? "اختبار" : "Test"}</Button>}>
          {ar ? "حالة المحركات" : "Engine status"}
        </Cell>
      </Section>
      </>}
    </>
  );
}
