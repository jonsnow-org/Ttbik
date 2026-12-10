"use client";
// Qalam's test screen in the Mini App (owner 2026-12-10: "Qalam is in the app but I cannot connect to it or pick it to test it"). UI only: it sends the message to the op `qalam_chat`
// and shows Qalam's words exactly as they come, with the step of the checkpoint that wrote them and how long it took. Qalam's own server (qalam/serve/server.py) decides everything else.
// Qalam is a base model still in pre-training: it CONTINUES the text, it does not follow instructions yet, and early checkpoints produce repeated words. The screen says so; it never dresses an answer up.
import { useCallback, useEffect, useRef, useState } from "react";
import { haptic } from "../_tma/sdk";
import { api } from "./parts";

type Host = { reachable: boolean; phase: "idle" | "loading" | "ready" | "busy" | "error" | "down"; loaded: boolean; step: number | null; sha: string | null; error: string | null };
type Published = { started: boolean; step: number | null; held_loss: number | null; decision: string | null; at: number | null } | null;
type Turn = { id: number; me: string; reply?: string; error?: string; step?: number | null; totalMs?: number; loadMs?: number; newTokens?: number; pending?: boolean };

export const hostLine = (h: Host | null, ar: boolean): { dot: string; text: string } => {
  if (!h) return { dot: "#9ca3af", text: ar ? "جارٍ فحص خادم قلم…" : "Checking Qalam's host…" };
  if (!h.reachable) return { dot: "#ef4444", text: ar ? "خادم قلم غير متاح الآن (لم يصل إليه الموقع). أعد المحاولة بعد قليل." : "Qalam's host is not reachable right now. Try again shortly." };
  if (h.phase === "error") return { dot: "#ef4444", text: (ar ? "تعذّر تحميل قلم: " : "Qalam could not load: ") + (h.error || "") };
  if (h.phase === "loading") return { dot: "#eab308", text: ar ? "قلم يحمّل آخر نقطة تدريب… قد يستغرق دقيقة." : "Qalam is loading the newest checkpoint… up to a minute." };
  if (h.phase === "busy") return { dot: "#eab308", text: ar ? "قلم يجيب شخصًا آخر الآن." : "Qalam is answering someone else." };
  if (h.loaded) return { dot: "#22c55e", text: ar ? `قلم جاهز (الخطوة ${h.step ?? "?"}).` : `Qalam is ready (step ${h.step ?? "?"}).` };
  return { dot: "#22c55e", text: ar ? "الخادم يعمل. قلم يُحمَّل عند أول رسالة (نحو 10 ثوانٍ، وأطول في المرة الأولى بعد تدريب جديد)." : "The host is up. Qalam loads at your first message (about 10 s, longer right after a new training round)." };
};

export default function QalamScreen({ ar }: { ar: boolean }) {
  const [host, setHost] = useState<Host | null>(null);
  const [pub, setPub] = useState<Published>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const seq = useRef(0);
  const refresh = useCallback(async () => {
    try { const r = await api<{ host: Host; published: Published }>("qalam_host", {}, 20000); setHost(r.host); setPub(r.published); }
    catch { setHost({ reachable: false, phase: "down", loaded: false, step: null, sha: null, error: null }); }
  }, []);
  useEffect(() => {
    void refresh();
    const iv = setInterval(() => { if (document.visibilityState === "visible" && !busy) void refresh(); }, 15000);
    return () => clearInterval(iv);
  }, [refresh, busy]);
  const send = async () => {
    const q = text.trim();
    if (!q || busy) return;
    haptic("medium");
    const id = ++seq.current;
    setTurns((t) => [...t, { id, me: q, pending: true }]);
    setText("");
    setBusy(true);
    setHost((h) => (h ? { ...h, phase: h.loaded ? "busy" : "loading" } : h));
    try {
      const r = await api<{ ok: boolean; reply?: string; error?: string; step?: number | null; totalMs?: number; loadMs?: number; newTokens?: number }>("qalam_chat", { text: q }, 120000);
      setTurns((t) => t.map((x) => (x.id === id ? { id, me: q, ...(r.ok ? { reply: r.reply ?? "", step: r.step, totalMs: r.totalMs, loadMs: r.loadMs, newTokens: r.newTokens } : { error: r.error || "?" }) } : x)));
      haptic(r.ok ? "success" : "error");
    } catch (e: any) {
      setTurns((t) => t.map((x) => (x.id === id ? { id, me: q, error: String(e?.message || e) } : x)));
      haptic("error");
    } finally { setBusy(false); void refresh(); }
  };
  const st = hostLine(host, ar);
  return (
    <div style={{ paddingTop: 8 }}>
      <div className="n-card" style={{ padding: 14 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <span aria-hidden="true" style={{ width: 10, height: 10, borderRadius: "50%", background: st.dot, boxShadow: `0 0 6px ${st.dot}`, flex: "none" }} />
          <span className="n-s" role="status" dir="auto">{st.text}</span>
        </div>
        <p className="n-s" dir="auto" style={{ marginTop: 8 }}>
          {ar
            ? "قلم نموذج أساسي ما زال في التدريب الأولي: يُكمل ما تكتبه ولا يتبع التعليمات بعد، وقد تكون كلماته مكررة أو غير مفهومة في هذه المرحلة. هذه حالته الحقيقية كما هي."
            : "Qalam is a base model still in early training: it continues what you type and does not follow instructions yet, so its words may repeat or make no sense at this stage. This is its real state, shown as is."}
        </p>
        {pub?.started && <p className="n-s" dir="auto" style={{ marginTop: 4 }}>
          {ar ? `آخر نقطة تدريب منشورة: الخطوة ${pub.step ?? "?"}، خسارة البيانات المحجوزة ${pub.held_loss != null ? pub.held_loss.toFixed(2) : "?"}.` : `Newest published checkpoint: step ${pub.step ?? "?"}, held-out loss ${pub.held_loss != null ? pub.held_loss.toFixed(2) : "?"}.`}
        </p>}
      </div>
      {!turns.length && <div className="n-empty" dir="auto">{ar ? "اكتب بداية جملة (مثل «القاهرة هي» أو «The capital of France is») وسيكمّلها قلم." : "Type the start of a sentence (e.g. “The capital of France is”) and Qalam will continue it."}</div>}
      {turns.map((x) => (
        <div key={x.id}>
          <div className="n-bubble n-me" dir="auto">{x.me.slice(0, 4000)}</div>
          {x.pending ? <div className="n-meta" aria-live="polite" style={{ padding: "4px 8px" }}>{ar ? "… قلم يكتب" : "… Qalam is writing"}</div>
            : x.error ? <div className="n-meta" role="alert" dir="auto" style={{ color: "var(--c-danger)" }}>⚠️ {x.error}</div>
            : <>
              <div className="n-bubble n-bot" dir="auto" style={{ whiteSpace: "pre-wrap" }}>{(x.reply || "").trim() ? x.reply : (ar ? "(لم يُخرج قلم كلمات)" : "(Qalam produced no words)")}</div>
              <div className="n-meta" dir="auto" style={{ padding: "0 8px 8px" }}>{ar ? `قلم · الخطوة ${x.step ?? "?"} · ${((x.totalMs || 0) / 1000).toFixed(1)} ث${x.loadMs ? ` (منها ${(x.loadMs / 1000).toFixed(1)} ث تحميل)` : ""} · ${x.newTokens ?? 0} رمزًا` : `Qalam · step ${x.step ?? "?"} · ${((x.totalMs || 0) / 1000).toFixed(1)} s${x.loadMs ? ` (${(x.loadMs / 1000).toFixed(1)} s loading)` : ""} · ${x.newTokens ?? 0} tokens`}</div>
            </>}
        </div>
      ))}
      <div style={{ display: "flex", gap: 8, alignItems: "flex-end", padding: "8px 0 96px" }}>
        <textarea value={text} onChange={(e) => setText(e.target.value)} rows={2} maxLength={4000} dir="auto" disabled={busy}
          placeholder={ar ? "اكتب لقلم…" : "Write to Qalam…"} aria-label={ar ? "رسالة إلى قلم" : "Message to Qalam"}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void send(); } }}
          style={{ flex: 1, resize: "none", font: "inherit", padding: "10px 12px", borderRadius: 14, border: "1px solid var(--n-border)", background: "var(--n-surface)", color: "inherit" }} />
        <button type="button" className="n-btn" disabled={busy || !text.trim()} onClick={() => void send()}>{busy ? "…" : ar ? "إرسال" : "Send"}</button>
      </div>
    </div>
  );
}
