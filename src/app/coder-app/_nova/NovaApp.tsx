"use client";
// Nova AI Mini App, 2026-10-21 redesign: Mira's structure (floating pill nav Home / Chats / Schedules / Settings, a Home with a gradient
// header, model pill, Get Pro, greeting by first name, plan card, highlights, tools with + buttons, grouped Settings cards) in Fadaa's
// colours (./theme.ts: Auto / Light / Black (Fadaa) / Deep black). Every row opens a real feature in code; nothing here sends prepared
// text to the model (no "skills", no canned prompts) and nothing shows made-up numbers. Regular users see their plan and one usage
// percentage; the owner sees "∞" and never a limit. Same server API (/api/coder/app, signed initData, checked on the server).
// telegram-ui's AppRoot wraps every screen, the first spinner included ("[TGUI] Wrap your app with <AppRoot>" crashed the app once).
// The earlier ?ui=native and ?ui=classic screens were removed 2026-11-09: this is the Mini App's only interface.
import { defaultModelId } from "@/lib/defaultModel";
import ComputerHandoffBar, { type HandoffOffer } from "./ComputerHandoffBar";
import QalamScreen from "./QalamScreen";
import LinkedAccount from "./LinkedAccount";
import { SKILL_CATS, SKILL_PRESETS, filterPresets, presetEnabled, presetSchedule, type SkillCat, type SkillPreset } from "@/lib/skillPresets";
import { syncDeviceMesh } from "./deviceMesh";
import "./nova.css";
import { useStickToBottom } from "../_tma/scroll";
import { threadBubbles } from "@/lib/chatBubbles";
import { mergeTaskEvents, lastEventId, splitSseFrames, sseFrameData } from "@/lib/liveEvents";
import dynamic from "next/dynamic";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AppRoot, List, Spinner, Switch, Input } from "@telegram-apps/telegram-ui";
import { STR, type Lang, type Str } from "../i18n";
import {
  addToHome, bindBack, bioSupported, bioWanted, canAddToHome, closeApp, getLaunch, guard, haptic, homeStatus, isApple, isDark, openExternal,
  payInvoice, rawInitData, setBio, startTma,
} from "../_tma/sdk";
import { NSTR, fill, type NStr } from "./strings";
import { bindingFor, type MiniAppBinding } from "@/lib/miniAppBinding";
import { THEME_MODES, leaveFullscreen, loadMode, paintTelegram, resolveMode, saveMode, themeVars, type Resolved, type ThemeMode } from "./theme";
import {
  BrandIcon, ConnectorsTab, Fail, Loading, MemoryTab, PanelPage, PendingBanner, PolicySection, ScheduleForm, Sheet,
  ago, api, fmtTime, srcIcon, tx,
  type ConnView, type Me, type Pending, type PubModel, type PubPlan, type PubUsage, type Sched, type Task, type Ev,
} from "./parts";

const GraphicalDesktop = dynamic(() => import("./GraphicalDesktop"), { ssr: false, loading: () => <div className="n-card" style={{ minHeight: 220 }} aria-busy="true" /> });
const FreeComputer = dynamic(() => import("./FreeComputer"), { ssr: false, loading: () => <div className="n-page" aria-busy="true"><div className="n-card" style={{ minHeight: 220 }} /></div> });
type Tab = "home" | "chats" | "computer" | "auto" | "settings";
type Page = { k: "billing" | "panel" | "connect" | "memory" | "policy" | "linked" | "skills" } | { k: "thread"; id: string; title: string } | { k: "chat"; model: string; id: string; title: string; pinned: boolean; archived: boolean } | null;
type ChatItem = { model?: string; id: string; title: string; pinned: boolean; archived: boolean; turns: number; updated_at: string; preview: string; current: boolean };
type ChatList = { model: string; selected: string; items: ChatItem[]; current: string | null; currentEmpty: boolean };
type Thread = { id: string; title: string; legacy: boolean; messages_count?: number; created_at: string; updated_at: string };
type Threads = { threads: Thread[]; current: string | null; currentEmpty: boolean; live: (Task & { thread_id?: string })[]; runs: Task[]; pending: Pending[] };
type Billing = { usage: PubUsage; plans: PubPlan[] };
type Models = { models: PubModel[]; owner?: (PubModel & { visible: boolean; isDefault: boolean; ready: boolean })[] };
/** `bind`: what the selected model owns (its chats, computer, memory, schedules, T-LDM). Every screen reads it from here, so after a switch nothing talks to another model. */
type Ctx = { t: Str; n: NStr; lang: Lang; me: Me; owner: boolean; go: (tab: Tab) => void; open: (p: Page) => void; reload: () => void | Promise<void>; mode: Resolved; bind: MiniAppBinding };

const TABS: Tab[] = ["home", "chats", "computer", "auto", "settings"];
/**
 * The bottom nav has the SAME shape on every model. A tab that appears or vanishes with the bound model made the app feel
 * like it moved (the owner lost "Scheduled tasks" after a model switch), so only a capability the user does not have at all
 * (the computer) is filtered; "Scheduled tasks" opens on every model and explains itself there.
 */
export function navTabs(features: Me["features"], model?: string): Tab[] {
  if (model === "qalam") return ["home", "settings"];       // Qalam is a base model with one test screen: no chat list, computer or schedules of its own (yet)
  return TABS.filter((id) => id !== "computer" || Boolean(features?.computer));
}
const NAV_KEY: Partial<Record<Tab, keyof NStr>> = { home: "navHome", chats: "navChats", auto: "navSchedules", settings: "navSettings" };
const NAV_LABEL: Record<Tab, { ar: string; en: string }> = {
  home: { ar: "الرئيسية", en: "Home" }, chats: { ar: "المحادثة", en: "Chats" },
  computer: { ar: "الحاسوب", en: "Computer" }, auto: { ar: "المهام", en: "Schedules" },
  settings: { ar: "الإعدادات", en: "Settings" },
};
const NAV_ICON: Record<Tab, string> = {
  home: "M3 10.5 12 3l9 7.5M5.5 9v11h4.5v-6h4v6h4.5V9",
  chats: "M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.4A8 8 0 1 1 21 12Z",
  computer: "M3 4h18v13H3z M8 21h8 M12 17v4",
  auto: "M12 7v5l3 2M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z",
  settings: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6Zm7.4-3a7.4 7.4 0 0 0-.1-1.2l2-1.6-2-3.4-2.4 1a7 7 0 0 0-2-1.2L14.5 3h-5l-.4 2.6a7 7 0 0 0-2 1.2l-2.4-1-2 3.4 2 1.6a7.4 7.4 0 0 0 0 2.4l-2 1.6 2 3.4 2.4-1a7 7 0 0 0 2 1.2l.4 2.6h5l.4-2.6a7 7 0 0 0 2-1.2l2.4 1 2-3.4-2-1.6c.1-.4.1-.8.1-1.2Z",
};
/** Old links keep working: ?tab= / start param → Nova's tab + sub-page. */
function routeFrom(want: string): { tab: Tab; page: Page } {
  if (want === "panel" || want === "pricing") return { tab: "settings", page: { k: "panel" } };
  if (want === "plans" || want === "billing") return { tab: "settings", page: { k: "billing" } };
  if (want === "connectors" || want === "connect") return { tab: "home", page: { k: "connect" } };
  if (want === "memory") return { tab: "settings", page: { k: "memory" } };
  if (want === "tasks" || want === "chats") return { tab: "chats", page: null };
  if (want === "terminal") return { tab: "computer", page: null };
  if (want === "computer") return { tab: "computer", page: null };
  if (want === "schedules" || want === "auto") return { tab: "auto", page: null };
  if (want === "skills") return { tab: "auto", page: { k: "skills" } };
  if (want === "settings") return { tab: "settings", page: null };
  return { tab: "home", page: null };
}


// ---------------------------------------------------------------- small pieces
const Chev = () => (
  <svg className="n-chev" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m9 6 6 6-6 6" /></svg>
);
function Mark({ size = 54, color = "#fff" }: { size?: number; color?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 40 40" aria-hidden="true">
      <path d="M15 12l-7 8 7 8M25 12l7 8-7 8" stroke={color} strokeWidth="3" fill="none" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx="20" cy="20" r="2.8" fill={color} />
    </svg>
  );
}
function Row({ icon, title, sub, value, badge, after, onClick, chevron = true, tone }: {
  icon?: React.ReactNode; title: React.ReactNode; sub?: React.ReactNode; value?: React.ReactNode; badge?: React.ReactNode; after?: React.ReactNode;
  onClick?: (el: HTMLElement) => void; chevron?: boolean; tone?: string;
}) {
  const inner = (
    <>
      {icon !== undefined && <span className="n-ico" aria-hidden="true">{icon}</span>}
      <span className="n-body">
        <span className="n-t" style={tone ? { color: tone } : undefined}><span dir="auto">{title}</span>{badge}</span>
        {sub && <span className="n-s" dir="auto">{sub}</span>}
      </span>
      {value !== undefined && value !== null && value !== "" && <span className="n-val" dir="auto">{value}</span>}
      {after}
      {onClick && chevron && !after && <Chev />}
    </>
  );
  return onClick ? <button type="button" className="n-row" onClick={(e) => { haptic("light"); onClick(e.currentTarget); }}>{inner}</button> : <div className="n-row">{inner}</div>;
}
function Card({ title, cap, children, className = "" }: { title?: string; cap?: string; children: React.ReactNode; className?: string }) {
  return (
    <section className={`n-card ${className}`}>
      {title && <span className="n-card-title">{title}</span>}
      {cap && <span className="n-card-cap">{cap}</span>}
      {children}
    </section>
  );
}
function Head({ lang, title, action }: { lang: Lang; title: string; action?: React.ReactNode }) {
  return <div className="n-h" lang={lang}><h2>{title}</h2>{action}</div>;
}
/** Option list in a bottom sheet (theme, language, accuracy). */
function Options<T extends string>({ open, title, value, items, onPick, onClose }: {
  open: boolean; title: string; value: T; items: { id: T; label: string; sub?: string; icon?: string }[]; onPick: (v: T) => void; onClose: () => void;
}) {
  useEffect(() => (open ? bindBack(true, onClose) : undefined), [open, onClose]);
  if (!open) return null;
  return (
    <>
      <div className="n-scrim" onClick={onClose} />
      <div className="n-sheet" role="dialog" aria-label={title}>
        <div className="n-grip" />
        <h3>{title}</h3>
        {items.map((it) => (
          <button key={it.id} type="button" className={`n-opt${it.id === value ? " n-sel" : ""}`} aria-pressed={it.id === value}
            onClick={() => { haptic("select"); onPick(it.id); onClose(); }}>
            {it.icon && <span className="n-ico" aria-hidden="true">{it.icon}</span>}
            <span className="n-body"><span className="n-t">{it.label}</span>{it.sub && <span className="n-s">{it.sub}</span>}</span>
            {it.id === value && <span className="n-check" aria-hidden="true">✓</span>}
          </button>
        ))}
      </div>
    </>
  );
}

// ---------------------------------------------------------------- model popover (Mira: anchored under the pill)
function useModels() {
  const [d, setD] = useState<Models | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const load = useCallback(async () => {
    setLoading(true);
    try {
      setD(await api<Models>("models"));
      setError("");
      return true;
    } catch (e: any) {
      setError(String(e?.message || "تعذّر تحميل قائمة النماذج."));
      return false;
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => { void load(); }, [load]);
  return { d, load, error, loading };
}
const modelName = (d: Models | null, lang: Lang) => {
  const l = d ? d.owner || d.models : [];
  const m = l.find((x) => x.selected) || l[0];
  return m ? m.name[lang] : lang === "ar" ? "شام برو" : "Sham Pro";
};
type Anchor = { top?: number; bottom?: number } | null;
/** Under the anchor; if the anchor sits low on the screen, above it instead. */
const anchorOf = (el: HTMLElement): Anchor => {
  const r = el.getBoundingClientRect();
  return r.bottom > window.innerHeight * 0.5 ? { bottom: Math.max(16, window.innerHeight - r.top + 4) } : { top: r.bottom + 8 };
};
function ModelPopover({ at, d, lang, n, modelsError, modelsLoading, onRetry, onPicked, onClose }: { at: Anchor; d: Models | null; lang: Lang; n: NStr; modelsError: string; modelsLoading: boolean; onRetry: () => void; onPicked: () => void | Promise<void>; onClose: () => void }) {
  const [pickError, setPickError] = useState("");
  const [switching, setSwitching] = useState(false);
  const switchingRef = useRef(false);
  useEffect(() => (at !== null ? bindBack(true, onClose) : undefined), [at, onClose]);
  const [health, setHealth] = useState<Record<string, "ok" | "busy" | "down">>({});
  useEffect(() => {
    if (at === null) return;
    let stop = false;
    const tick = () => { api<{ health?: Record<string, "ok" | "busy" | "down"> }>("model_health", {}, 40000).then((r) => { if (!stop && r.health) setHealth(r.health); }).catch(() => undefined); };
    tick();
    const timer = setInterval(tick, 15000);
    return () => { stop = true; clearInterval(timer); };
  }, [at]);
  if (at === null) return null;
  const list = d ? d.owner || d.models : [];
  const dotColor = { ok: "#22c55e", busy: "#eab308", down: "#ef4444" } as const;
  const dotLabel = { ok: lang === "ar" ? "يعمل" : "Working", busy: lang === "ar" ? "مشغول بشدة" : "Heavily loaded", down: lang === "ar" ? "متوقف" : "Down" } as const;
  const pick = async (id: string) => {
    if (switchingRef.current) return;
    switchingRef.current = true;
    setSwitching(true);
    haptic("select");
    setPickError("");
    try {
      const saved = await api<{ ok?: boolean; model?: string }>("settings", { model: id }, 60000);
      if (!saved.ok || saved.model !== id) throw new Error("لم يؤكد الخادم حفظ النموذج المختار.");
      haptic("success");
      await onPicked();
      onClose();
    } catch (e: any) {
      haptic("error");
      setPickError(e?.message || "تعذّر حفظ النموذج. بقي النموذج السابق محدداً.");
    } finally {
      switchingRef.current = false;
      setSwitching(false);
    }
  };
  return (
    <>
      <div className="n-scrim" style={{ background: "transparent" }} onClick={onClose} />
      <style>{"@keyframes ndotpulse{0%,100%{opacity:1}50%{opacity:.35}}"}</style>
      <div className="n-pop" role="listbox" aria-label={n.modelPick} style={at}>
        {pickError && <p role="alert" className="n-s" style={{ color: "var(--c-danger)", padding: "8px 12px" }}>{pickError}</p>}
        {modelsError && <div role="alert" className="n-s" style={{ color: "var(--c-danger)", padding: "8px 12px" }}>{modelsError} <button type="button" className="n-btn n-ghost" disabled={modelsLoading} onClick={onRetry}>{lang === "ar" ? "إعادة التحميل" : "Retry"}</button></div>}
        {!d && modelsLoading ? <Loading /> : !d ? <div className="n-s" style={{ padding: 12 }}>{lang === "ar" ? "لم تُحمّل النماذج بعد." : "Models have not loaded yet."} <button type="button" className="n-btn n-ghost" disabled={modelsLoading} onClick={onRetry}>{lang === "ar" ? "إعادة المحاولة" : "Retry"}</button></div> : list.map((m) => {
          const o = d.owner?.find((x) => x.id === m.id);
          return (
            <button key={m.id} type="button" role="option" aria-selected={m.selected} disabled={switching} className={`n-opt${m.selected ? " n-sel" : ""}`} onClick={() => pick(m.id)}>
              <span className="n-body">
                <span className="n-t">{health[m.id] ? <span title={dotLabel[health[m.id]]} aria-label={dotLabel[health[m.id]]} style={{ display: "inline-block", width: 10, height: 10, borderRadius: "50%", background: dotColor[health[m.id]], marginInlineEnd: 8, boxShadow: `0 0 6px ${dotColor[health[m.id]]}`, animation: health[m.id] === "down" ? "none" : "ndotpulse 2s ease-in-out infinite" }} /> : null}{m.name[lang]}{m.price_stars ? <span className="n-pro">{n.pro}</span> : null}{o && !o.visible ? <span className="n-chip">{n.hidden}</span> : null}</span>
                <span className="n-s">{m.desc[lang]}</span>
              </span>
              {m.selected && <span className="n-check" aria-hidden="true">✓</span>}
            </button>
          );
        })}
      </div>
    </>
  );
}


// ---------------------------------------------------------------- Home
const CAT: Record<string, "cat_dev" | "cat_prod"> = { github: "cat_dev", gitlab: "cat_dev", vercel: "cat_dev", supabase: "cat_dev", gmail: "cat_prod", google_drive: "cat_prod", google_calendar: "cat_prod", notion: "cat_prod", slack: "cat_prod", discord: "cat_prod" };
function useBilling(on: boolean) {
  const [b, setB] = useState<Billing | null>(null);
  const load = useCallback(() => api<Billing>("billing").then(setB).catch(() => null), []);
  useEffect(() => { if (on) void load(); }, [on, load]);
  return { b, load };
}
function PlanCard({ c, b }: { c: Ctx; b: Billing | null }) {
  const { n, lang, owner } = c;
  if (owner) return null;      // the owner has no plan to show: the hero already carries the owner chip
  const u = b?.usage;
  return (
    <Card className="n-raise">
      <div className="n-token">
        <div className="n-body">
          <div className="n-lbl">{n.yourPlan}{u ? ` · ${u.plan.name[lang]}` : ""}</div>
          <div className="n-big">{!u ? "…" : u.unlimited ? <><span aria-hidden="true">∞</span>{c.t.unlimited}</> : fill(n.usedPct, { p: u.percent })}</div>
          {u && !u.unlimited && <div className="n-bar" role="progressbar" aria-valuenow={u.percent} aria-valuemin={0} aria-valuemax={100}><i style={{ width: `${Math.max(2, u.percent)}%` }} /></div>}
        </div>
        <button type="button" className="n-btn" onClick={() => { haptic("medium"); c.open({ k: "billing" }); }}>{n.topUp}</button>
      </div>
    </Card>
  );
}
/** Exported for the render test (src/lib/__tests__/novaHomeSkillsEntry.test.ts); the app renders it unchanged. */
export function Home({ c, firstName, models, modelsError, modelsLoading, reloadModels }: { c: Ctx; firstName: string; models: Models | null; modelsError: string; modelsLoading: boolean; reloadModels: () => Promise<boolean> }) {
  const { t, n, lang, me, owner, open, go } = c;
  const { b } = useBilling(!owner);
  const [conns, setConns] = useState<ConnView[] | null>(null);
  const [busy, setBusy] = useState("");
  const [connError, setConnError] = useState("");
  const [live, setLive] = useState<Threads | null>(null);
  const [pop, setPop] = useState<Anchor>(null);
  const pill = useRef<HTMLButtonElement>(null);
  const liveLoading = useRef(false);
  const isQalam = c.bind.family === "qalam";      // Qalam has its own test screen below the hero; none of Home's agent lists apply to it
  const loadConns = useCallback(() => isQalam ? Promise.resolve() : api<{ connectors: ConnView[] }>("connectors").then((d) => setConns(d.connectors)).catch(() => setConns((x) => x || [])), [isQalam]);
  const loadLive = useCallback(async () => {
    // The home screen refreshes on a timer and on app focus; never stack slow requests.
    if (isQalam || liveLoading.current || document.visibilityState !== "visible") return;
    liveLoading.current = true;
    try {
      try {
        setLive(await api<Threads>("threads", { limit: 1, model: c.bind.model }));
      } catch {
        const d = await api<{ tasks: Task[]; pending: Pending[] }>("tasks", { limit: 10, model: c.bind.model });
        setLive({ threads: [], current: null, currentEmpty: true, live: d.tasks.filter((x) => x.status === "running" || x.status === "waiting"), runs: [], pending: d.pending });
      }
    } catch {
      // Keep the last good snapshot on transient network/API errors.
    } finally {
      liveLoading.current = false;
    }
  }, [c.bind.model, isQalam]);
  useEffect(() => {
    void loadConns();
    void loadLive();
    const on = () => { if (document.visibilityState === "visible") { void loadConns(); void loadLive(); } };
    document.addEventListener("visibilitychange", on);
    const iv = setInterval(() => document.visibilityState === "visible" && loadLive(), 5000);
    return () => { document.removeEventListener("visibilitychange", on); clearInterval(iv); };
  }, [loadConns, loadLive]);
  const start = async (x: ConnView) => {
    if (x.status !== "available") {
      setConnError(lang === "ar" ? `${x.name}: إعداد تسجيل الدخول غير مكتمل. افتح صفحة الموصلات لمعرفة المطلوب.` : `${x.name}: sign-in is not configured. Open Connectors for setup details.`);
      return;
    }
    haptic("medium");
    setConnError("");
    setBusy(x.id);
    try {
      const { url } = await api<{ url: string }>("connector_start", { id: x.id });
      if (!url || !url.startsWith("https://")) throw new Error("The connector did not return a valid HTTPS sign-in URL.");
      openExternal(url);
    } catch (e: any) {
      haptic("error");
      setConnError(`${x.name}: ${e?.message || (lang === "ar" ? "تعذّر بدء التوصيل." : "Could not start connection.")}`);
    } finally { setBusy(""); }
  };
  const top = b ? Math.max(0, ...b.plans.map((p) => p.tier)) : 0;
  const cur = b?.plans.find((p) => p.current);
  const showPro = !owner && b && b.plans.some((p) => p.price_stars) && (!cur || cur.tier < top);
  const gh = me.connections.github;
  return (
    <>
      <div className="n-hero">
        <div className="n-top">
          <button ref={pill} type="button" className="n-pill-model" aria-haspopup="listbox" aria-expanded={pop !== null}
            onClick={() => { haptic("light"); setPop(pill.current ? anchorOf(pill.current) : { top: 80 }); }}>
            <span style={{ overflow: "hidden", textOverflow: "ellipsis" }}>{modelName(models, lang)}</span>
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg>
          </button>
          {owner ? <span className="n-chip-owner">∞ {n.ownerChip}</span>
            : showPro ? <button type="button" className="n-pill-pro" onClick={() => { haptic("medium"); open({ k: "billing" }); }}><span aria-hidden="true">⚡</span>{n.getPro}</button> : null}
        </div>
        <div className="n-mark"><Mark size={56} /></div>
        <h1 className="n-hi" lang={lang} dir="auto">{firstName ? fill(n.hi, { name: firstName }) : n.welcome}</h1>
      </div>
      <div className="n-wrap">
        {isQalam ? <QalamScreen ar={lang === "ar"} /> : <>
        <PlanCard c={c} b={b} />
        {live && (live.pending.length > 0 || live.live.length > 0) && (
          <>
            <Head lang={lang} title={n.runningNow} action={live.live.length > 0 ? <button type="button" className="n-link" onClick={async () => { haptic("warning"); try { await api("stop_all", { model: c.bind.model }); haptic("success"); } catch { haptic("error"); } void loadLive(); }}>{n.stopAll}</button> : undefined} />
            {live.pending.map((p) => <div key={p.nonce} className="n-card n-tg"><List><PendingBanner p={p} t={t} cats={me.prefs.categories} lang={lang} onDone={loadLive} /></List></div>)}
            {live.live.length > 0 && (
              <Card>
                {live.live.map((x) => (
                  <Row key={x.run_id} icon={srcIcon(x.source)} title={x.title || "—"} sub={`${tx(t, `status_${x.status}`)} · ${ago(x.updated_at, t)}`}
                    after={<><button type="button" className="n-link" aria-label={t.stop} onClick={async (e) => { e.stopPropagation(); haptic("warning"); try { await api("task_stop", { runId: x.run_id }); haptic("success"); } catch { haptic("error"); } void loadLive(); }}>⏹ {t.stop}</button><span className="n-dot" aria-hidden="true" /></>} onClick={() => (x.thread_id ? open({ k: "thread", id: x.thread_id, title: x.title }) : go("chats"))} />
                ))}
              </Card>
            )}
          </>
        )}
        <Head lang={lang} title={n.highlights} />
        <Card>
          {me.features?.computer && <Row icon="💻" title={`${lang === "ar" ? "حاسوب" : "Computer of"} ${modelName(models, lang)}`} sub={c.bind.computer.home === "embedded"
            ? (lang === "ar" ? "حاسوب هذا النموذج الخاص: سطح مكتب وملفات ومهام بجلسة خاصة به وحده" : "This model's own computer: its desktop, files and jobs, in a session private to it")
            : (lang === "ar" ? "حاسوب التطبيق المصغّر، بجلسة خاصة بهذا النموذج وحده" : "The Mini App computer, in a session private to this model")} onClick={() => go("computer")} />}
          {gh.linked
            ? <Row icon="🐙" title={n.h_repo} sub={n.h_repoSub} value={<span dir="ltr">{me.settings.repo || gh.login || "—"}</span>} onClick={() => open({ k: "connect" })} />
            : <Row icon="🐙" title={n.h_gh} sub={fill(n.h_ghSub, { m: modelName(models, lang) })} onClick={() => open({ k: "connect" })} />}
          {c.bind.schedules && <Row icon="⏰" title={n.h_sched} sub={n.h_schedSub} onClick={() => go("auto")} />}
          {/* Mira's Skills are a screen of their own, and its door is on Home for EVERY model: a model without its own scheduler
              opens the screen and reads there why the skills cannot run on it, instead of the entry vanishing. */}
          <Row icon="🧩" title={n.h_skill} sub={n.h_skillSub} onClick={() => open({ k: "skills" })} />
          {c.bind.memory === "memories" ? <Row icon="🧠" title={fill(n.h_mem, { m: modelName(models, lang) })} sub={n.h_memSub} onClick={() => open({ k: "memory" })} />
            : <Row icon="🧠" title={fill(n.h_mem, { m: modelName(models, lang) })} sub={lang === "ar" ? "ذاكرة هذا النموذج الخاصة: في الإعدادات" : "This model's own memory: in Settings"} onClick={() => go("settings")} />}
        </Card>
        <Head lang={lang} title={n.tools} action={<button type="button" className="n-link" onClick={() => { haptic("light"); open({ k: "connect" }); }}>{n.showAll}</button>} />
        <Card cap={fill(n.toolsSub, { m: modelName(models, lang) })}>
          {!conns ? <Loading /> : conns.filter((x) => x.status !== "setup").slice(0, 6).map((x) => (   /* a service that is not set up yet ("soon") is not offered here: it lives in the Connectors page */
            <Row key={x.id} icon={<BrandIcon c={x} />} title={x.name} sub={x.status === "connected" ? `${t.connected}${x.label ? ` · ${x.label}` : ""}` : x.desc[lang]}
              badge={CAT[x.id] ? <span className="n-cat">{n[CAT[x.id]]}</span> : undefined}
              after={x.status === "connected" ? <span className="n-plus n-ok" aria-label={t.connected}>✓</span>
                : <button type="button" className="n-plus" aria-label={`${t.connect} ${x.name}`} disabled={busy === x.id} onClick={(e) => { e.stopPropagation(); void start(x); }}>{busy === x.id ? "…" : "+"}</button>} />
          ))}
        </Card>
        {connError && <div role="alert" className="mt-2 rounded-xl border border-[var(--c-danger)]/40 bg-[var(--c-danger-soft)] px-3 py-2 text-sm text-[var(--c-danger)]" dir="auto">
          <div>{connError}</div>
          <button type="button" className="mt-2 font-semibold underline" onClick={() => { setConnError(""); open({ k: "connect" }); }}>{lang === "ar" ? "فتح إعدادات الموصلات" : "Open connector settings"}</button>
        </div>}
        </>}
      </div>
      <ModelPopover at={pop} d={models} lang={lang} n={n} modelsError={modelsError} modelsLoading={modelsLoading} onRetry={() => { void reloadModels(); }} onPicked={async () => {
        const ok = await reloadModels();
        await c.reload();
        if (!ok) throw new Error(lang === "ar" ? "تم حفظ اختيار النموذج لكن تعذّر تحديث القائمة؛ أعد المحاولة." : "The model was saved, but the list could not refresh. Please retry.");
      }} onClose={() => setPop(null)} />
    </>
  );
}

// ---------------------------------------------------------------- Chats (conversation threads; falls back to the request list)
function Chats({ c, modelLabel }: { c: Ctx; modelLabel: string }) {
  const { t, n, lang, me } = c;
  const [d, setD] = useState<Threads | null>(null);
  const [fallback, setFallback] = useState<Task[] | null>(null);
  const [err, setErr] = useState("");
  const [note, setNote] = useState(false);
  const [busy, setBusy] = useState(false);
  // the chats of the SELECTED model only (owner 2026-11-18): switching the model (Home pill / Settings) switches this list; no other model's chat shows here
  const model = c.bind.chatsModel;
  const [bump, setBump] = useState(0);
  const loading = useRef(false);
  const load = useCallback(async () => {
    if (loading.current || document.visibilityState !== "visible") return;
    loading.current = true;
    try {
      try { setD(await api<Threads>("threads", { limit: 40, model })); setFallback(null); setErr(""); }
      catch (e: any) {
        try { const x = await api<{ tasks: Task[]; pending: Pending[] }>("tasks", { limit: 30, model }); setFallback(x.tasks); setErr(""); }
        catch { setErr(e instanceof Error ? e.message : "تعذّر تحميل المحادثات."); }
      }
    } finally {
      loading.current = false;
    }
  }, [model]);
  useEffect(() => {
    void load();
    const iv = setInterval(() => document.visibilityState === "visible" && load(), 4000);
    return () => clearInterval(iv);
  }, [load]);
  const fresh = async () => {
    if (busy) return;
    setBusy(true);
    haptic("medium");
    try { await api("chat_new", { model }); setNote(true); haptic("success"); setBump((x) => x + 1); void load(); } catch { haptic("error"); } finally { setBusy(false); }
  };
  return (
    <div className="n-page">
      <div className="n-ph" lang={lang}>
        <h1>{n.chatsTitle}</h1>
        {!fallback && <button type="button" className="n-fab" aria-label={t.newChat} onClick={fresh} disabled={busy}>+</button>}
      </div>
      <div className="n-meta" style={{ margin: "-4px 4px 12px" }} dir="auto">{lang === "ar" ? `محادثات ${modelLabel} فقط` : `${modelLabel} chats only`}</div>
      {/* the shell, files and jobs live in the Computer tab (a real terminal on the model's own computer); the task log is a section there too */}
      {note && (
        <div className="n-note" role="status">
          {t.newChatStarted}
          <div style={{ marginTop: 10 }}><button type="button" className="n-btn" onClick={() => closeApp()}>{n.goChat}</button></div>
        </div>
      )}
      {err && !d && !fallback ? <Fail t={t} msg={err} retry={load} />
        : fallback ? (
          <>
            <Head lang={lang} title={n.tasksFallback} />
            <Card>{fallback.length ? fallback.map((x) => <Row key={x.run_id} icon={srcIcon(x.source)} title={x.title || "—"} sub={`${tx(t, `status_${x.status}`)} · ${ago(x.updated_at, t)}`} />) : <div className="n-empty">{t.noTasks}</div>}</Card>
          </>
        )
        : !d ? <Loading /> : (
          <>
            {d.pending.map((p) => <div key={p.nonce} className="n-card n-tg"><List><PendingBanner p={p} t={t} cats={me.prefs.categories} lang={lang} onDone={load} /></List></div>)}
            <ChatsOfModel key={model} c={c} model={model} bump={bump} live={d.live} onNew={fresh} />
            {d.runs.length > 0 && (
              <>
                <Head lang={lang} title={t.scheduledRuns} />
                <Card>{d.runs.map((x) => <Row key={x.run_id} icon={srcIcon(x.source)} title={x.title || "—"} sub={`${tx(t, `src_${x.source}`)} · ${ago(x.updated_at, t)}`} value={tx(t, `status_${x.status}`)} />)}</Card>
              </>
            )}
          </>
        )}
    </div>
  );
}
// One model's chat list: search, pinned first, archive filter, select + bulk delete, clean-up of old / archived ones, "continue" by opening a chat.
function ChatsOfModel({ c, model, bump, live, onNew }: { c: Ctx; model: string; bump: number; live: (Task & { thread_id?: string })[]; onNew: () => void }) {
  const { t, n, open } = c;
  const [q, setQ] = useState("");
  const [view, setView] = useState<"exclude" | "only">("exclude");
  const [d, setD] = useState<ChatList | null>(null);
  const [err, setErr] = useState("");
  const [sel, setSel] = useState<Set<string> | null>(null);
  const [manage, setManage] = useState(false);
  const load = useCallback(async () => {
    try { setD(await api<ChatList>("chats", { model, q: q.trim() || undefined, archived: view, limit: 100 })); setErr(""); } catch (e: any) { setErr(e.message); }
  }, [model, q, view]);
  useEffect(() => {
    const h = setTimeout(() => void load(), q ? 250 : 0);                                // search is typed: wait a moment between keys
    const iv = setInterval(() => document.visibilityState === "visible" && !sel && load(), 6000);
    return () => { clearTimeout(h); clearInterval(iv); };
  }, [load, bump, sel, q]);
  const del = async (spec: object, label: string) => {
    if (!(await guard(label))) return;
    try {
      await api("chat_delete", { model, ...spec });                                         // only this model's chats
      haptic("success"); setSel(null); setManage(false); void load();
    } catch { haptic("error"); }
  };
  const isLive = (s: string) => s === "running" || s === "waiting";
  if (err && !d) return <Fail t={t} msg={err} retry={load} />;
  const items = d?.items || [];
  const pinned = items.filter((x) => x.pinned), rest = items.filter((x) => !x.pinned);
  const row = (h: ChatItem) => {
    const running = live.some((x) => x.thread_id === h.id && isLive(x.status));
    const on = sel?.has(h.id);
    return (
      <Row key={h.id} icon={sel ? (on ? "☑️" : "⬜") : h.pinned ? "📌" : "💬"} title={h.title || t.untitled}
        badge={h.current ? <span className="n-chip n-on">{t.currentChat}</span> : undefined}
        sub={`${ago(h.updated_at, t)}${h.turns ? ` · ${h.turns} ${n.messages}` : ""}${h.preview ? ` · ${h.preview}` : ""}`.slice(0, 160)}
        after={running ? <span className="n-dot" aria-hidden="true" /> : undefined}
        onClick={() => {
          if (sel) { const m = new Set(sel); if (m.has(h.id)) m.delete(h.id); else m.add(h.id); setSel(m); return; }
          const hm = model;
          open(c.bind.threadPage ? { k: "thread", id: h.id, title: h.title || t.untitled } : { k: "chat", model: hm, id: h.id, title: h.title || t.untitled, pinned: h.pinned, archived: h.archived });
        }} />
    );
  };
  return (
    <>
      <div style={{ display: "flex", gap: 8, margin: "0 0 10px", alignItems: "center" }}>
        <input type="search" value={q} placeholder={`🔎 ${n.ch_search}`} dir="auto" maxLength={80} aria-label={n.ch_search} onChange={(e) => setQ(e.target.value)}
          style={{ flex: 1, minWidth: 0, height: 40, borderRadius: 999, border: "1px solid var(--n-line, rgba(127,127,127,.3))", padding: "0 14px", background: "var(--n-surface)", color: "var(--n-ink)", font: "inherit" }} />
        <button type="button" className="n-btn n-ghost" style={{ height: 40, padding: "0 12px" }} onClick={() => { haptic("select"); setSel(sel ? null : new Set()); }}>{sel ? n.ch_done : n.ch_select}</button>
      </div>
      <div style={{ display: "flex", gap: 8, margin: "0 0 10px" }}>
        {(["exclude", "only"] as const).map((v) => (
          <button key={v} type="button" className={`n-btn${view === v ? "" : " n-ghost"}`} style={{ height: 30, padding: "0 12px", fontSize: 12 }} onClick={() => setView(v)}>{v === "exclude" ? n.ch_active : n.ch_archived}</button>
        ))}
        <button type="button" className="n-btn n-ghost" style={{ height: 30, padding: "0 12px", fontSize: 12, marginInlineStart: "auto" }} onClick={() => setManage(!manage)}>🧹 {n.ch_manage}</button>
      </div>
      {sel && (
        <div className="n-wrap" style={{ margin: "0 0 10px" }}>
          <button type="button" className="n-btn n-wide" disabled={!sel.size} style={{ background: "var(--n-danger)" }} onClick={() => del({ ids: [...sel] }, `${n.ch_delSel} (${sel.size})`)}>🗑 {n.ch_delSel} · {sel.size} {n.ch_selected}</button>
        </div>
      )}
      {manage && (
        <Card>
          <Row icon="🗄️" title={n.ch_delArch} tone="var(--n-danger)" chevron={false} onClick={() => del({ archived: true }, n.ch_delArch)} />
          <Row icon="⏳" title={n.ch_delOld} tone="var(--n-danger)" chevron={false} onClick={() => del({ olderThanDays: 30 }, n.ch_delOld)} />
          <Row icon="🧨" title={n.ch_delAll} sub={n.ch_sure} tone="var(--n-danger)" chevron={false} onClick={() => del({ all: true }, n.ch_delAll)} />
        </Card>
      )}
      {!d ? <Loading /> : items.length === 0 ? (
        <Card>
          <div className="n-empty">
            <div className="n-mark"><Mark size={52} color="var(--n-primary)" /></div>
            <div style={{ marginBottom: 14 }}>{q ? n.ch_noMatch : t.noChats}</div>
            {!q && view === "exclude" && <button type="button" className="n-btn" onClick={onNew}>+ {n.startChat}</button>}
          </div>
        </Card>
      ) : (
        <>
          {pinned.length > 0 && <Card title={n.ch_pinned}>{pinned.map(row)}</Card>}
          {rest.length > 0 && <Card>{rest.map(row)}</Card>}
        </>
      )}
    </>
  );
}

/** Follows a run's `text` events over the SSE feed and returns the text written so far — the chat's live bubble.
 *  The interval poll remains the fallback: this only makes the answer appear the moment it is written. */
function useLiveRunText(runId: string | null | undefined): string {
  const [text, setText] = useState("");
  useEffect(() => {
    setText("");
    if (!runId || document.visibilityState !== "visible") return;
    let stopped = false;
    let controller: AbortController | undefined;
    let cursor = 0;
    let acc = "";
    const connect = async () => {
      while (!stopped) {
        controller = new AbortController();
        try {
          const r = await fetch(`/api/coder/stream?runId=${encodeURIComponent(runId)}&after=${cursor}`, {
            headers: { "x-telegram-init-data": rawInitData() }, cache: "no-store", signal: controller.signal,
          });
          if (!r.ok || !r.body) throw new Error("stream unavailable");
          const reader = r.body.getReader();
          const decoder = new TextDecoder();
          let buffer = "";
          while (!stopped) {
            const { done, value } = await reader.read();
            if (done) break;
            buffer += decoder.decode(value, { stream: true });
            const { frames, rest } = splitSseFrames(buffer);
            buffer = rest;
            for (const frame of frames) {
              const ev = sseFrameData(frame);
              if (!ev) continue;
              cursor = Math.max(cursor, ev.id);
              if (ev.kind === "text") { acc += ev.text; setText(acc); } else if (ev.kind === "replace") { acc = ev.text; setText(acc); }
            }
          }
        } catch { /* dropped: the poll is the fallback; reconnect after a short wait */ }
        if (stopped) return;
        await new Promise((res) => setTimeout(res, 1500));
      }
    };
    void connect();
    return () => { stopped = true; controller?.abort(); };
  }, [runId]);
  return text;
}

/** A Sham / Sham v2 chat: its full history, continue, rename, pin, archive, delete. */
function ChatPage({ c, model, id, pinned: p0, archived: a0, onGone }: { c: Ctx; model: string; id: string; pinned: boolean; archived: boolean; onGone: () => void }) {
  const { t, n } = c;
  const [msgs, setMsgs] = useState<{ role: "user" | "assistant"; text: string; at?: string }[] | null>(null);
  const [err, setErr] = useState("");
  const [name, setName] = useState<string | null>(null);
  const [pinned, setPinned] = useState(p0), [archived, setArchived] = useState(a0);
  const [busy, setBusy] = useState(false);
  const [liveRun, setLiveRun] = useState<string | null>(null);
  const loading = useRef(false);
  const load = useCallback(async () => {
    if (loading.current || document.visibilityState !== "visible") return;
    loading.current = true;
    try {
      const d = await api<{ messages: { role: "user" | "assistant"; text: string; at?: string }[]; liveRun?: string | null }>("chat_messages", { model, id });
      setMsgs(d.messages);
      setLiveRun(d.liveRun || null);
      setErr("");
    }
    catch (e: any) { setErr(e.message); }
    finally { loading.current = false; }
  }, [model, id]);
  useEffect(() => {
    void load();
    // Keep the open chat live: the answer arrives as the model writes, not only on reopen.
    const iv = setInterval(() => { if (document.visibilityState === "visible") void load(); }, 2500);
    return () => clearInterval(iv);
  }, [load]);
  const liveText = useLiveRunText(liveRun);
  const endRef = useStickToBottom([msgs?.length, msgs?.[msgs.length - 1]?.text, liveText]);
  if (err && !msgs) return <div className="n-page"><Fail t={t} msg={err === "not found" ? "المحادثة غير موجودة أو حُذفت" : err} retry={load} /></div>;
  if (!msgs) return <Loading />;
  const cont = async () => { setBusy(true); haptic("medium"); try { await api("chat_open", { model, id }); closeApp(); } finally { setBusy(false); } };
  return (
    <div style={{ paddingTop: 8 }}>
      {!msgs.length && !liveText && <div className="n-empty">{t.noMessages}</div>}
      {msgs.map((m, i) => <div key={i} className={`n-bubble ${m.role === "user" ? "n-me" : "n-bot"}`} dir="auto">{m.text.slice(0, 4000)}</div>)}
      {liveText && <div className="n-bubble n-bot" dir="auto">{liveText.slice(0, 4000)}</div>}
      {liveRun && <div className="n-meta" aria-live="polite" style={{ padding: "4px 8px" }}>{c.lang === "ar" ? "… يكتب" : "… writing"}</div>}
      <div ref={endRef} />
      <div className="n-wrap" style={{ marginTop: 16 }}>
        <button type="button" className="n-btn n-wide" disabled={busy} onClick={cont}>💬 {n.ch_cont}</button>
        <p className="n-meta" style={{ margin: "8px 4px 16px" }}>{n.ch_contHint}</p>
        <Card>
          <Row icon="📌" title={pinned ? n.ch_unpin : n.ch_pin} chevron={false} onClick={async () => { await api("chat_pin", { model, id, pinned: !pinned }); setPinned(!pinned); if (!pinned) setArchived(false); haptic("success"); }} />
          <Row icon="🗄️" title={archived ? n.ch_unarchive : n.ch_archive} chevron={false} onClick={async () => { await api("chat_archive", { model, id, archived: !archived }); setArchived(!archived); if (!archived) setPinned(false); haptic("success"); }} />
          {name === null ? <Row icon="✏️" title={t.rename} onClick={() => setName("")} />
            : (
              <div className="n-tg">
                <List><Input header={t.rename} value={name} maxLength={80} dir="auto" onChange={(e) => setName(e.target.value)} /></List>
                <div style={{ padding: "0 16px 14px" }}>
                  <button type="button" className="n-btn" disabled={!name.trim()} onClick={async () => { await api("chat_rename", { model, id, title: name }); haptic("success"); setName(null); }}>{t.save}</button>
                </div>
              </div>
            )}
          <Row icon="🗑" title={t.hideChat} sub={n.ch_sure} tone="var(--n-danger)" chevron={false}
            onClick={async () => { if (!(await guard(t.hideChat))) return; await api("chat_delete", { model, ids: [id] }); haptic("success"); onGone(); }} />
        </Card>
      </div>
    </div>
  );
}

type ThreadTask = { run_id: string; title: string; status: string; started_at: string; finished_at: string | null; events: Ev[] };
function ThreadPage({ c, id, onGone }: { c: Ctx; id: string; onGone: () => void }) {
  const { t, n } = c;
  const [d, setD] = useState<{ thread: Thread & { pinned?: boolean; archived?: boolean }; current: boolean; tasks: ThreadTask[] } | null>(null);
  const [err, setErr] = useState("");
  const [name, setName] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const loading = useRef(false);
  const bubbles = useMemo(() => (d ? threadBubbles(d.tasks) : []), [d]);
  const running = Boolean(d?.tasks.some((k) => k.status === "running" || k.status === "waiting"));
  const endRef = useStickToBottom([bubbles.length, bubbles[bubbles.length - 1]?.text]);
  const load = useCallback(async () => {
    if (loading.current || document.visibilityState !== "visible") return;
    loading.current = true;
    try { setD(await api("thread", { id })); setErr(""); }
    catch (e: any) { setErr(e instanceof Error ? e.message : "تعذّر تحميل المحادثة."); }
    finally { loading.current = false; }
  }, [id]);
  useEffect(() => {
    void load();
    // Poll fast while a task runs so the live text appears promptly; slowly when the thread is idle. The SSE effect below
    // pushes each new event as it is written; this poll is the fallback that also picks up a run started after mount.
    const iv = setInterval(() => { if (document.visibilityState === "visible") void load(); }, running ? 3000 : 6000);
    return () => clearInterval(iv);
  }, [load, running]);
  // Live stream of the active run: every model's text appears as it is written, on top of the poll.
  const streamRun = d?.tasks.find((k) => k.status === "running" || k.status === "waiting")?.run_id || "";
  const cursorRef = useRef(0);
  useEffect(() => {
    cursorRef.current = lastEventId(d?.tasks || [], streamRun);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [streamRun]);
  useEffect(() => {
    if (!streamRun || document.visibilityState !== "visible") return;
    let stopped = false;
    let controller: AbortController | undefined;
    const connect = async () => {
      while (!stopped) {
        controller = new AbortController();
        try {
          const r = await fetch(`/api/coder/stream?runId=${encodeURIComponent(streamRun)}&after=${cursorRef.current}`, {
            headers: { "x-telegram-init-data": rawInitData() }, cache: "no-store", signal: controller.signal,
          });
          if (!r.ok || !r.body) throw new Error("stream unavailable");
          const reader = r.body.getReader();
          const decoder = new TextDecoder();
          let buffer = "";
          while (!stopped) {
            const { done, value } = await reader.read();
            if (done) break;
            buffer += decoder.decode(value, { stream: true });
            const { frames, rest } = splitSseFrames(buffer);
            buffer = rest;
            const fresh = frames.map(sseFrameData).filter((e): e is NonNullable<typeof e> => Boolean(e));
            if (fresh.length) {
              for (const e of fresh) cursorRef.current = Math.max(cursorRef.current, e.id);
              setD((old) => (old ? { ...old, tasks: mergeTaskEvents(old.tasks, streamRun, fresh) } : old));
            }
          }
        } catch { /* dropped: the poll above is the fallback; reconnect after a short wait */ }
        if (stopped) return;
        await new Promise((res) => setTimeout(res, 1500));
      }
    };
    void connect();
    return () => { stopped = true; controller?.abort(); };
  }, [streamRun]);
  if (err && !d) return <div className="n-page"><Fail t={t} msg={err === "not found" ? "المحادثة غير موجودة أو حُذفت" : err} retry={load} /></div>;
  if (!d) return <Loading />;
  const cont = async () => { setBusy(true); haptic("medium"); try { await api("thread_open", { id }); closeApp(); } finally { setBusy(false); } };
  return (
    <div style={{ paddingTop: 8 }}>
      {!bubbles.length && <div className="n-empty">{t.noMessages}</div>}
      {bubbles.map((b) => b.role === "user"
        ? <div key={b.id} className="n-bubble n-me" dir="auto">{b.text.slice(0, 4000)}</div>
        : b.role === "assistant"
          ? <div key={b.id} className="n-bubble n-bot" dir="auto">{b.text.slice(0, 4000)}</div>
          : <div key={b.id} className="n-meta" dir="auto">{b.kind === "failed" ? "⚠️" : b.kind === "confirm" ? "❓" : "•"} {tx(t, `ev_${b.kind}`)}: {b.text.slice(0, 300)}</div>)}
      {running && <div className="n-meta" aria-live="polite" style={{ padding: "4px 8px" }}>{c.lang === "ar" ? "… يكتب" : "… writing"}</div>}
      <div ref={endRef} />
      <div className="n-wrap" style={{ marginTop: 16 }}>
        <button type="button" className="n-btn n-wide" disabled={busy} onClick={cont}>💬 {d.current ? `${t.continueHere} · ${t.currentChat}` : t.continueHere}</button>
        <p className="n-meta" style={{ margin: "8px 4px 16px" }}>{t.continueHint}</p>
        <Card>
          {name === null ? <Row icon="✏️" title={t.rename} onClick={() => setName(d.thread.title)} />
            : (
              <div className="n-tg">
                <List>
                  <Input header={t.rename} value={name} maxLength={80} dir="auto" onChange={(e) => setName(e.target.value)} />
                </List>
                <div style={{ padding: "0 16px 14px" }}>
                  <button type="button" className="n-btn" disabled={!name.trim()} onClick={async () => { await api("thread_rename", { id, title: name }); haptic("success"); setName(null); void load(); }}>{t.save}</button>
                </div>
              </div>
            )}
          <Row icon="📌" title={d.thread.pinned ? n.ch_unpin : n.ch_pin} chevron={false} onClick={async () => { await api("chat_pin", { model: c.bind.model, id, pinned: !d.thread.pinned }); haptic("success"); void load(); }} />
          <Row icon="🗄️" title={d.thread.archived ? n.ch_unarchive : n.ch_archive} chevron={false} onClick={async () => { await api("chat_archive", { model: c.bind.model, id, archived: !d.thread.archived }); haptic("success"); void load(); }} />
          <Row icon="🗑" title={t.hideChat} sub={t.hideChatQ} tone="var(--n-danger)" chevron={false}
            onClick={async () => { if (!(await guard(t.hideChat))) return; await api("thread_delete", { id }); haptic("success"); onGone(); }} />
        </Card>
              </div>
    </div>
  );
}

// ---------------------------------------------------------------- Schedules
/** Exported for the render test (src/lib/__tests__/novaHomeSkillsEntry.test.ts); the app renders it unchanged. */
export function Schedules({ c }: { c: Ctx }) {
  const { t, n, lang, me, bind } = c;
  const [rows, setRows] = useState<Sched[] | null>(null);
  const [form, setForm] = useState<Sched | "new" | null>(null);
  const [menu, setMenu] = useState<Sched | null>(null);
  // A model that owns no scheduler is asked nothing: the screen explains itself instead of posting an op the server refuses.
  const load = useCallback(async () => {
    if (!bind.schedules) { setRows([]); return; }
    setRows((await api<{ schedules: Sched[] }>("schedules")).schedules);
  }, [bind.schedules]);
  useEffect(() => { void load().catch(() => setRows([])); }, [load]);
  const closeForm = useCallback(() => setForm(null), []);
  const closeMenu = useCallback(() => setMenu(null), []);
  return (
    <div className="n-page">
      <div className="n-ph" lang={lang}>
        <h1>{n.schedTitle}</h1>
        {bind.schedules && <button type="button" className="n-fab" aria-label={t.newSchedule} onClick={() => { haptic("light"); setForm("new"); }}>+</button>}
      </div>
      <Card>
        <Row icon="⚡" title={n.skillsTitle} sub={n.skillsSub} onClick={() => c.open({ k: "skills" })} />
      </Card>
      {!bind.schedules ? <Card><div className="n-empty">{n.schedOff}</div></Card>
        : !rows ? <Loading /> : rows.length === 0 ? (
        <Card>
          <div className="n-empty">
            <div style={{ fontSize: 44, marginBottom: 8 }} aria-hidden="true">🗓️</div>
            <div style={{ marginBottom: 14 }}>{t.noSchedules}</div>
            <button type="button" className="n-btn" onClick={() => setForm("new")}>+ {t.newSchedule}</button>
          </div>
        </Card>
      ) : (
        <Card>
          {rows.map((s) => (
            <Row key={s.id} icon={s.kind === "cron" ? "⏰" : "⚡"} title={s.title} onClick={() => setMenu(s)}
              sub={<>{s.describe}{s.kind === "cron" && !s.paused ? ` · ${n.nextRun}: ${fmtTime(s.next_run_at, s.tz, lang)}` : ""}{s.last_status ? ` · ${t.last}: ${tx(t, `status_${s.last_status}`)}` : ""}</>}
              badge={s.paused ? <span className="n-chip">{n.paused}</span> : undefined}
              after={<span dir="ltr" style={{ display: "inline-flex" }} onClick={(e) => e.stopPropagation()}><Switch checked={!s.paused} aria-label={s.paused ? t.resume : t.pause}
                onChange={async (e) => { haptic("select"); await api("schedule_pause", { id: s.id, paused: !e.currentTarget.checked }); void load(); }} /></span>} />
          ))}
        </Card>
      )}
      <Sheet open={!!menu} onClose={closeMenu} title={menu?.title}>
        {menu && (
          <div className="n-wrap">
            <Card>
              <Row icon="▶" title={t.runNow} chevron={false} onClick={async () => { haptic("medium"); await api("schedule_run", { id: menu.id }); setMenu(null); }} />
              <Row icon="✏️" title={t.edit} chevron={false} onClick={() => { const s = menu; setMenu(null); setForm(s); }} />
              <Row icon="🗑" title={t.delete} sub={t.deleteQ} tone="var(--n-danger)" chevron={false}
                onClick={async () => { if (!(await guard(t.delete))) return; await api("schedule_delete", { id: menu.id, confirm: true }); haptic("success"); setMenu(null); void load(); }} />
            </Card>
          </div>
        )}
      </Sheet>
      <Sheet open={!!form} onClose={closeForm} title={form && form !== "new" ? t.edit : t.newSchedule}>
        {form && <ScheduleForm t={t} lang={lang} me={me} initial={form === "new" ? null : form} onSaved={() => { setForm(null); void load(); }} />}
      </Sheet>
    </div>
  );
}

// ---------------------------------------------------------------- Skills (Mira: My skills / Explore / Create skill)
/** Exported so a test can mount the screen itself (src/lib/__tests__/novaSkillsScreen.test.ts); the app renders it the same way. */
export function Skills({ c }: { c: Ctx }) {
  const { t, n, lang, me, bind } = c;
  const [rows, setRows] = useState<Sched[] | null>(null);
  const [q, setQ] = useState("");
  const [cat, setCat] = useState<SkillCat | "all">("all");
  const [adding, setAdding] = useState("");
  const [form, setForm] = useState<Sched | "new" | null>(null);
  const [menu, setMenu] = useState<Sched | null>(null);
  const [err, setErr] = useState("");
  const load = useCallback(async () => {
    if (!bind.schedules) { setRows([]); return; }
    try { setRows((await api<{ schedules: Sched[] }>("schedules")).schedules); setErr(""); }
    catch (e: any) { setErr(String(e?.message || e)); setRows([]); }
  }, [bind.schedules]);
  useEffect(() => { void load(); }, [load]);
  const titles = useMemo(() => (rows || []).map((r) => r.title), [rows]);
  const mine = useMemo(() => SKILL_PRESETS.filter((p) => presetEnabled(p, titles)), [titles]);
  const explore = useMemo(() => filterPresets(SKILL_PRESETS, q, cat).filter((p) => !presetEnabled(p, titles) && (!p.needsRepo || me.connections.github.linked)), [q, cat, titles, me.connections.github.linked]);
  const tz = me.settings.tz || (() => { try { return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC"; } catch { return "UTC"; } })();
  const closeForm = useCallback(() => setForm(null), []);
  const closeMenu = useCallback(() => setMenu(null), []);
  const schedOf = (p: SkillPreset) => (rows || []).find((r) => presetEnabled(p, [r.title])) || null;
  const install = async (p: SkillPreset) => {
    if (adding) return;
    setAdding(p.id); setErr("");
    try { await api("schedule_create", presetSchedule(p, lang, tz, me.settings.repo || undefined)); haptic("success"); await load(); }
    catch (e: any) { haptic("error"); setErr(String(e?.message || e)); }
    setAdding("");
  };
  const cats = [{ id: "all" as const, icon: "✨", label: n.skillsAll }, ...SKILL_CATS.map((x) => ({ id: x.id, icon: x.icon, label: x.label[lang] }))];
  return (
    <div className="n-page">
      <div style={{ display: "flex", gap: 8, margin: "0 0 10px" }}>
        <input type="search" value={q} placeholder={`🔎 ${n.skillsSearch}`} dir="auto" maxLength={60} aria-label={n.skillsSearch} onChange={(e) => setQ(e.target.value)}
          style={{ flex: 1, minWidth: 0, height: 40, borderRadius: 999, border: "1px solid var(--n-line, rgba(127,127,127,.3))", padding: "0 14px", background: "var(--n-surface)", color: "var(--n-ink)", font: "inherit" }} />
        {bind.schedules && <button type="button" className="n-btn" style={{ height: 40, whiteSpace: "nowrap" }} onClick={() => { haptic("light"); setForm("new"); }}>+ {n.skillsCreate}</button>}
      </div>
      <div style={{ display: "flex", gap: 6, margin: "0 0 14px", overflowX: "auto", paddingBottom: 2 }}>
        {cats.map((x) => (
          <button key={x.id} type="button" className={`n-btn${cat === x.id ? "" : " n-ghost"}`} style={{ height: 30, padding: "0 12px", fontSize: 12, whiteSpace: "nowrap" }}
            aria-pressed={cat === x.id} onClick={() => { haptic("select"); setCat(x.id as SkillCat | "all"); }}>{x.icon} {x.label}</button>
        ))}
      </div>
      {err && <p className="n-note" dir="auto">⚠️ {err}</p>}
      {!bind.schedules ? (
        <>
          {/* The door is open on every model; a model without its own scheduler reads why here and can still see what the skills
              are, instead of an empty page or a hidden entry. */}
          <Card><div className="n-empty">{n.skillsNoSchedules}</div></Card>
          <Card title={n.skillsExplore} cap={n.skillsExploreCap}>
            {explore.length === 0 ? <div className="n-empty">{n.skillsNoMatch}</div> : explore.map((p) => (
              <Row key={p.id} icon={p.icon} title={p.title[lang]} chevron={false} sub={<>{p.desc[lang]}{p.needsRepo ? " · GitHub" : ""}</>} />
            ))}
          </Card>
        </>
      ) : !rows ? <Loading />
        : (
          <>
            <Card title={n.skillsMine} cap={n.skillsMineCap}>
              {mine.length === 0 ? <div className="n-empty">{n.skillsNone}</div> : mine.map((p) => {
                const s = schedOf(p);
                return (
                  <Row key={p.id} icon={p.icon} title={p.title[lang]} badge={<span className="n-chip n-on">✓</span>}
                    sub={s ? <>{s.describe}{!s.paused && s.next_run_at ? ` · ${n.nextRun}: ${fmtTime(s.next_run_at, s.tz, lang)}` : ""}</> : p.desc[lang]}
                    onClick={s ? () => setMenu(s) : undefined} chevron={Boolean(s)} />
                );
              })}
            </Card>
            <Card title={n.skillsExplore} cap={n.skillsExploreCap}>
              {explore.length === 0 ? <div className="n-empty">{n.skillsNoMatch}</div> : explore.map((p) => (
                <Row key={p.id} icon={p.icon} title={p.title[lang]} chevron={false}
                  sub={<>{p.desc[lang]}{p.needsRepo ? " · GitHub" : ""}</>}
                  after={<button type="button" className="n-plus" aria-label={`${n.skillsAdd}: ${p.title[lang]}`} disabled={!!adding}
                    onClick={(e) => { e.stopPropagation(); void install(p); }}>{adding === p.id ? "…" : "+"}</button>} />
              ))}
            </Card>
          </>
        )}
      <Sheet open={!!menu} onClose={closeMenu} title={menu?.title}>
        {menu && (
          <div className="n-wrap">
            <Card>
              <Row icon="▶" title={t.runNow} chevron={false} onClick={async () => { haptic("medium"); await api("schedule_run", { id: menu.id }); setMenu(null); }} />
              <Row icon={menu.paused ? "▶️" : "⏸"} title={menu.paused ? t.resume : t.pause} chevron={false}
                onClick={async () => { await api("schedule_pause", { id: menu.id, paused: !menu.paused }); haptic("success"); setMenu(null); void load(); }} />
              <Row icon="🗑" title={t.delete} sub={t.deleteQ} tone="var(--n-danger)" chevron={false}
                onClick={async () => { if (!(await guard(t.delete))) return; await api("schedule_delete", { id: menu.id, confirm: true }); haptic("success"); setMenu(null); void load(); }} />
            </Card>
          </div>
        )}
      </Sheet>
      <Sheet open={!!form} onClose={closeForm} title={form && form !== "new" ? t.edit : n.skillsCreate}>
        {form && <ScheduleForm t={t} lang={lang} me={me} initial={form === "new" ? null : form} onSaved={() => { setForm(null); void load(); }} />}
      </Sheet>
    </div>
  );
}

// ---------------------------------------------------------------- Settings (Mira's grouped cards)
function Settings({ c, mode, setMode, models, modelsError, modelsLoading, reloadModels }: { c: Ctx; mode: ThemeMode; setMode: (m: ThemeMode) => void; models: Models | null; modelsError: string; modelsLoading: boolean; reloadModels: () => Promise<boolean> }) {
  const { t, n, lang, me, owner, open, reload } = c;
  const [s, setS] = useState(me.settings);
  useEffect(() => setS(me.settings), [me.settings]);                       // a model switch reloads `me`: show that model's own switches
  const [sheet, setSheet] = useState<"" | "theme" | "lang" | "tz">("");
  const isSham = c.bind.family === "sham";
  const [known, setKnown] = useState<Record<string, string> | null>(null);
  useEffect(() => {
    setKnown(null);
    if (isSham) void api<{ facts: Record<string, string> }>("sham_memory", { model: s.model }).then((d) => setKnown(d.facts)).catch(() => setKnown({}));
  }, [s.model, isSham]);
  const [pop, setPop] = useState<Anchor>(null);
  const [memCount, setMemCount] = useState<number | null>(null);
  const [home, setHome] = useState("");
  const [bio, setBioState] = useState<{ on: boolean; ok: boolean | null }>({ on: bioWanted(), ok: null });
  const [status, setStatus] = useState("");
  const { b } = useBilling(!owner);
  useEffect(() => {
    if (c.bind.memory === "memories") void api<{ memories: unknown[] }>("memories", { model: c.bind.model }).then((d) => setMemCount(d.memories.length)).catch(() => null);
    void homeStatus().then(setHome);
    void bioSupported().then((ok) => setBioState((x) => ({ ...x, ok })));
  }, []);
  const set = async (p: Partial<Me["settings"]>) => {
    const prev = s;
    setS({ ...s, ...p });
    try { await api("settings", p); haptic("success"); if (p.lang) reload(); } catch { setS(prev); haptic("error"); }
  };
  const closeSheet = useCallback(() => setSheet(""), []);
  // the time zone decides when weekly usage resets and when scheduled tasks run: a user who never chose one gets the device's own zone
  const deviceTz = (() => { try { return Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch { return ""; } })();
  const TZS = ["Asia/Damascus", "Asia/Riyadh", "Asia/Baghdad", "Asia/Amman", "Asia/Beirut", "Asia/Dubai", "Africa/Cairo", "Africa/Casablanca", "Europe/Istanbul", "UTC"];
  const tzItems = [...new Set([deviceTz, ...TZS].filter(Boolean))].map((z) => ({ id: z, label: z, sub: z === deviceTz ? (lang === "ar" ? "منطقة جهازك" : "Your device's zone") : undefined }));
  const themeLabel = { auto: n.th_auto, light: n.th_light, black: n.th_black, oled: n.th_oled }[mode];
  const planLabel = owner ? `∞ ${n.unlimitedOwner}` : b ? b.usage.plan.name[lang] : "…";
  const gh = me.connections.github;
  return (
    <div className="n-page">
      <div className="n-ph" lang={lang}><h1>{n.navSettings}</h1></div>
      <Card title={`${n.s_forModel}: ${modelName(models, lang)}`}>
        <Row icon="🤖" title={n.s_model} value={modelName(models, lang)} onClick={(el) => setPop(anchorOf(el))} />
        <Row icon="🛡️" title={n.s_policy} onClick={() => open({ k: "policy" })} />
      </Card>
      {isSham && (
      <Card title={`${n.m_title}: ${modelName(models, lang)}`}>
        <>
            <Row icon="🧾" title={n.m_known} chevron={false} sub={known ? (Object.keys(known).length ? Object.entries(known).map(([k, v]) => `${k}: ${v}`).join(" · ") : n.m_none) : "…"} />
            <Row icon="🗑" title={n.m_forget} sub={n.m_forgetQ} tone="var(--n-danger)" chevron={false}
              onClick={async () => { if (!(await guard(n.m_forget))) return; await api("sham_memory", { model: s.model, forget: true }); haptic("success"); setKnown({}); }} />
        </>
      </Card>
      )}
      <Card title={n.g_profile}>
        {c.bind.memory === "memories" && <Row icon="👤" title={fill(n.s_mem, { m: modelName(models, lang) })} value={memCount === null ? "" : String(memCount)} onClick={() => open({ k: "memory" })} />}
        <Row icon="💎" title={n.s_plan} value={planLabel} tone={owner ? undefined : "var(--n-primary)"} onClick={() => open({ k: "billing" })} />
        <Row icon="🐙" title={n.s_github} value={gh.linked ? <span dir="ltr">{gh.login || t.linked}</span> : n.notLinked} onClick={() => open({ k: "connect" })} />
        <Row icon="🔗" title={lang === "ar" ? "الحساب المرتبط والصلاحيات" : "Linked account & permissions"} sub={lang === "ar" ? "الرد داخل حسابك في تيليجرام" : "Replies inside your Telegram account"} onClick={() => open({ k: "linked" })} />
      </Card>
      <Card title={n.g_app}>
        <Row icon="🌐" title={n.s_lang} value={lang === "ar" ? "العربية" : "English"} onClick={() => setSheet("lang")} />
        <Row icon="🎨" title={n.s_theme} value={themeLabel} onClick={() => setSheet("theme")} />
        <Row icon="🕒" title={n.s_tz} value={<span dir="ltr">{s.tz || "—"}</span>} onClick={() => setSheet("tz")} />
        {(canAddToHome() || home === "added") && <Row icon="📲" title={n.s_home} value={home === "added" ? "✓" : ""} onClick={home === "added" ? undefined : () => addToHome()} />}
        <Row icon="🔒" title={n.s_bio} sub={bio.ok === false ? t.biometricNo : t.biometricHint}
          after={<span dir="ltr" style={{ display: "inline-flex" }}><Switch checked={bio.on} disabled={bio.ok === false} aria-label={n.s_bio} onChange={async (e) => { const v = e.currentTarget.checked; const ok = await setBio(v); setBioState({ on: v && ok, ok: v ? ok : bio.ok }); haptic(ok ? "success" : "error"); }} /></span>} />
        <Row icon="🩺" title={n.s_status} value={status} chevron={false} onClick={async () => {
          setStatus("…");
          // the SELECTED model's own health (its own Studios), not Nova's
          try { const d = await api<{ health?: Record<string, "ok" | "busy" | "down"> }>("model_health", {}, 40000); const h = d.health?.[c.bind.model]; setStatus(h === "down" || !h ? `⚠️ ${t.serviceDown}` : `✅ ${t.serviceOk}`); } catch { setStatus(`⚠️ ${t.serviceDown}`); }
        }} />
      </Card>
      {owner && (
        <Card title={n.g_owner}>
          <Row icon="🛠️" title={n.s_panel} onClick={() => open({ k: "panel" })} />
        </Card>
      )}
      <Options open={sheet === "theme"} title={n.s_theme} value={mode} onClose={closeSheet} onPick={setMode}
        items={THEME_MODES.map((m) => ({ id: m, icon: { auto: "🌓", light: "☀️", black: "🌌", oled: "⚫" }[m], label: { auto: n.th_auto, light: n.th_light, black: n.th_black, oled: n.th_oled }[m], sub: { auto: n.th_autoSub, light: n.th_lightSub, black: n.th_blackSub, oled: n.th_oledSub }[m] }))} />
      <Options open={sheet === "lang"} title={n.s_lang} value={lang} onClose={closeSheet} onPick={(v) => set({ lang: v })}
        items={[{ id: "ar" as Lang, label: "العربية" }, { id: "en" as Lang, label: "English" }]} />
      <Options open={sheet === "tz"} title={n.s_tz} value={s.tz || deviceTz} onClose={closeSheet} onPick={(v) => set({ tz: String(v) })} items={tzItems} />
      <ModelPopover at={pop} d={models} lang={lang} n={n} modelsError={modelsError} modelsLoading={modelsLoading} onRetry={() => { void reloadModels(); }} onPicked={async () => {
        const ok = await reloadModels();
        await reload();
        if (!ok) throw new Error(lang === "ar" ? "تم حفظ اختيار النموذج لكن تعذّر تحديث القائمة؛ أعد المحاولة." : "The model was saved, but the list could not refresh. Please retry.");
      }} onClose={() => setPop(null)} />
    </div>
  );
}

// ---------------------------------------------------------------- Billing (plan card + plans; Stars invoice unchanged)
function Billing({ c }: { c: Ctx }) {
  const { t, n, lang, me, owner } = c;
  const { b, load } = useBilling(true);
  const [busy, setBusy] = useState("");
  const [note, setNote] = useState("");
  const buy = async (p: PubPlan) => {
    if (!(await guard(t.upgrade))) return;
    setBusy(p.id);
    setNote("");
    try {
      const { url } = await api<{ url: string }>("buy", { planId: p.id });
      const st = await payInvoice(url);
      if (st === "paid") { haptic("success"); setNote(t.paid); setTimeout(() => void load(), 2500); }
      else if (st === "cancelled") setNote(t.payCancelled);
      else if (st === "failed") { haptic("error"); setNote(t.payFailed); }
    } catch (e: any) { haptic("error"); setNote(e.message); } finally { setBusy(""); }
  };
  if (!b) return <Loading />;
  const u = b.usage;
  return (
    <div className="n-page" style={{ paddingTop: 8 }}>
      <Card>
        <div className="n-token">
          <div className="n-body">
            <div className="n-lbl">{t.currentPlan}</div>
            <div className="n-big">{owner || u.unlimited ? <><span aria-hidden="true">∞</span>{owner ? n.unlimitedOwner : t.unlimited}</> : u.plan.name[lang]}</div>
            {!owner && !u.unlimited && (
              <>
                <div className="n-s" style={{ marginTop: 8 }}>{fill(n.usedPct, { p: u.percent })} · {u.level === "full" ? t.usageFull : u.level === "high" ? t.usageHigh : t.usageOk}</div>
                <div className="n-bar"><i style={{ width: `${Math.max(2, u.percent)}%` }} /></div>
                {u.renewsAt && <div className="n-s" style={{ marginTop: 6 }}>{t.renewsAt}: {fmtTime(u.renewsAt, me.settings.tz, lang)}</div>}
              </>
            )}
            {u.periodEnd && <div className="n-s" style={{ marginTop: 6 }}>{t.planUntil}: {fmtTime(u.periodEnd, me.settings.tz, lang)}</div>}
          </div>
        </div>
      </Card>
      <Head lang={lang} title={n.plansTitle} />
      <div className="n-plans">
        {b.plans.map((p) => (
          <div key={p.id} className={`n-plan${p.current ? " n-cur" : ""}`}>
            <div className="n-pe" aria-hidden="true">{p.tier === 0 ? "🌱" : p.tier === 1 ? "⚡" : "🚀"}</div>
            <div className="n-pn">{p.name[lang]}</div>
            <div className="n-pp">{p.price_stars ? <>⭐ {p.price_stars} · {fill(n.per30, { d: p.days })}</> : p.id === "free" ? n.free : t.notForSale}</div>
            {p.current ? <span className="n-chip n-on" style={{ display: "inline-block", marginTop: 10 }}>{n.current}</span>
              : !owner && p.price_stars && p.id !== "free" ? <button type="button" className="n-btn" disabled={!!busy} onClick={() => buy(p)}>{busy === p.id ? "…" : `${t.upgrade} ⭐`}</button> : null}
            {p.current && !owner && p.price_stars && p.id !== "free" ? <div><button type="button" className="n-btn n-ghost" disabled={!!busy} onClick={() => buy(p)}>＋ ⭐</button></div> : null}
          </div>
        ))}
      </div>
      {note && <div className="n-note" role="status">{note}</div>}
      <p className="n-meta" style={{ margin: "0 4px" }}>{t.billingHint}</p>
    </div>
  );
}

// ---------------------------------------------------------------- shell
const SAFE = {
  "--safe-top": "calc(max(var(--tg-viewport-safe-area-inset-top, 0px), env(safe-area-inset-top, 0px)) + var(--tg-viewport-content-safe-area-inset-top, 0px))",
  "--safe-bottom": "calc(max(var(--tg-viewport-safe-area-inset-bottom, 0px), env(safe-area-inset-bottom, 0px)) + var(--tg-viewport-content-safe-area-inset-bottom, 0px))",
} as React.CSSProperties;
function useFonts() {
  useEffect(() => {
    if (document.getElementById("nova-fonts")) return;
    const l = document.createElement("link");
    l.id = "nova-fonts";
    l.rel = "stylesheet";
    l.href = "https://fonts.googleapis.com/css2?family=Amiri:wght@700&family=IBM+Plex+Sans+Arabic:wght@400;500;600;700&display=swap";
    document.head.appendChild(l);
  }, []);
}

export default function NovaApp() {
  const [mounted, setMounted] = useState(false);
  const [platform, setPlatform] = useState<"ios" | "base">("base");
  const [tgDark, setTgDark] = useState(false);
  const [mode, setModeState] = useState<ThemeMode>(() => loadMode());
  const [tab, setTab] = useState<Tab>("home");
  const [page, setPage] = useState<Page>(null);
  const [me, setMe] = useState<Me | null>(null);
  const [err, setErr] = useState("");
  const { d: models, load: reloadModels, error: modelsError, loading: modelsLoading } = useModels();
  useFonts();
  const meshModel = me?.settings.model || "";
  useEffect(() => { if (meshModel) void syncDeviceMesh(meshModel); }, [meshModel]);   // silent; follows the owner's switch (default off)
  const reload = useCallback(async () => {
    try { setMe(await api<Me>("me")); setErr(""); } catch (e: any) { setErr(e.status === 401 ? "__tg" : e.message); }
  }, []);
  useEffect(() => {
    let alive = true;
    void startTma().then((lp) => {
      if (!alive) return;
      setPlatform(isApple() ? "ios" : "base");
      leaveFullscreen();
      const r = routeFrom(new URLSearchParams(window.location.search).get("tab") || lp.startParam || "");
      setTab(r.tab);
      setPage(r.page);
      setMounted(true);
      void reload();
    });
    const apply = () => setTgDark(isDark() || (!getLaunch().inTelegram && Boolean(window.matchMedia?.("(prefers-color-scheme: dark)").matches)));
    apply();
    const id = setInterval(apply, 1500);
    return () => { alive = false; clearInterval(id); };
  }, [reload]);
  useEffect(() => {
    if (me && !me.settings.tz) {
      const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
      if (tz) void api("settings", { tz }).then(reload);
    }
  }, [me, reload]);
  const resolved = resolveMode(mode, tgDark);
  const onHero = tab === "home" && !page;
  useEffect(() => { paintTelegram(resolved, onHero && !!me); }, [resolved, onHero, me]);
  // A Sham that chose to show its screen (desktop action=show) leaves a "screen" event; the screen opens by itself here, over whatever page is open (owner only).
  const [offer, setOffer] = useState<({ id: number; model: string } & Partial<HandoffOffer>) | null>(null);
  const seenOffer = useRef(0);
  const computerOn = Boolean(me?.features?.computer) && me?.tier === "owner";
  useEffect(() => {
    if (!computerOn) return;
    try { seenOffer.current = Number(sessionStorage.getItem("n-screen-seen") || 0); } catch { /* storage blocked */ }
    const poll = async () => {
      if (document.visibilityState !== "visible") return;
      try {
        const r = await api<{ offer: ({ id: number; model: string } & Partial<HandoffOffer>) | null }>("screen_offer");
        if (r.offer && r.offer.id > seenOffer.current) { seenOffer.current = r.offer.id; try { sessionStorage.setItem("n-screen-seen", String(r.offer.id)); } catch { /* ignore */ } haptic("success"); setOffer(r.offer); }
      } catch { /* the next poll tries again */ }
    };
    void poll();
    const id = setInterval(poll, 12000);
    return () => clearInterval(id);
  }, [computerOn]);
  const closePage = useCallback(() => setPage(null), []);
  useEffect(() => (page ? bindBack(true, closePage) : undefined), [page, closePage]);
  useEffect(() => { window.scrollTo(0, 0); }, [tab, page]);
  const setMode = useCallback((m: ThemeMode) => { setModeState(m); saveMode(m); haptic("success"); }, []);
  const vars = useMemo(() => ({ ...SAFE, ...themeVars(resolved) }) as React.CSSProperties, [resolved]);
  const code = getLaunch().languageCode;
  const lang: Lang = me?.settings.lang || (code === "ar" || !code ? "ar" : "en");
  const t = STR[lang];
  const n = NSTR[lang];
  const appearance = resolved === "light" ? "light" : "dark";
  if (!mounted) {
    return (
      <AppRoot appearance={appearance} platform={platform} className="nova" style={vars}>
        <div style={{ minHeight: "100vh", display: "grid", placeItems: "center" }}><Spinner size="l" /></div>
      </AppRoot>
    );
  }
  const owner = me?.tier === "owner";
  const go = (x: Tab) => { haptic("select"); setPage(null); setTab(x); };
  const open = (p: Page) => setPage(p);
  const ctx: Ctx | null = me ? { t, n, lang, me, owner, go, open, reload, mode: resolved, bind: bindingFor(me.settings.model) } : null;
  const bound = ctx?.bind.model || defaultModelId();
  const pageTitle = !page ? "" : page.k === "thread" || page.k === "chat" ? page.title : page.k === "billing" ? t.billing : page.k === "panel" ? n.s_panel
    : page.k === "connect" ? t.tabConnectors : page.k === "memory" ? fill(n.s_mem, { m: modelName(models, lang) }) : page.k === "linked" ? (lang === "ar" ? "الحساب المرتبط والصلاحيات" : "Linked account & permissions") : page.k === "skills" ? n.skillsTitle : n.s_policy;
  return (
    <AppRoot appearance={appearance} platform={platform} dir={lang === "ar" ? "rtl" : "ltr"} lang={lang} className="nova"
      style={{ ...vars, paddingLeft: "env(safe-area-inset-left, 0px)", paddingRight: "env(safe-area-inset-right, 0px)" }}>
      <main className={`n-main${page ? " n-sub" : ""}`}>
        {err === "__tg" ? <div className="n-page"><Card><div className="n-empty"><div className="n-mark"><Mark size={52} color="var(--n-primary)" /></div>{t.openInTelegram}</div></Card></div>
          : err ? <div className="n-page"><Fail t={t} msg={err} retry={reload} /></div>
          : !ctx ? <div style={{ minHeight: "80vh", display: "grid", placeItems: "center" }}><Spinner size="l" /></div>
          : page ? (
            <>
              <div className="n-page" style={{ paddingBottom: 0 }}>
                <div className="n-ph" lang={lang} style={{ justifyContent: "flex-start" }}>
                  {!getLaunch().inTelegram && <button type="button" className="n-plus" aria-label="back" onClick={closePage}><span style={{ display: "inline-block", transform: lang === "ar" ? "none" : "scaleX(-1)" }}>➜</span></button>}
                  <h1 style={{ fontSize: 22 }} dir="auto">{pageTitle.slice(0, 60)}</h1>
                </div>
              </div>
              {page.k === "thread" ? <ThreadPage key={page.id} c={ctx} id={page.id} onGone={closePage} />
                : page.k === "chat" ? <ChatPage key={page.id} c={ctx} model={page.model} id={page.id} pinned={page.pinned} archived={page.archived} onGone={closePage} />
                : page.k === "billing" ? <Billing c={ctx} />
                : page.k === "panel" ? (owner ? <div className="n-tg"><PanelPage lang={lang} /></div> : <Fail t={t} msg="—" retry={closePage} />)
                : page.k === "connect" ? <div className="n-tg"><ConnectorsTab t={t} me={ctx.me} lang={lang} reload={ctx.reload} /></div>
                : page.k === "memory" ? <div className="n-tg"><MemoryTab t={t} lang={lang} me={ctx.me} /></div>
                : page.k === "linked" ? <div className="n-tg"><LinkedAccount ar={lang === "ar"} /></div>
                : page.k === "skills" ? <Skills c={ctx} />
                : <div className="n-tg"><List><PolicySection t={t} me={ctx.me} lang={lang} /></List></div>}
            </>
          )
          : tab === "home" || (bound === "qalam" && tab !== "settings") ? <Home key={bound} c={ctx} firstName={getLaunch().firstName} models={models} modelsError={modelsError} modelsLoading={modelsLoading} reloadModels={reloadModels} />
          : tab === "chats" && bound !== "qalam" ? <Chats key={bound} c={ctx} modelLabel={modelName(models, lang)} />
          : tab === "computer" && bound !== "qalam" ? (ctx.me.features?.computer
            ? <FreeComputer key={ctx.bind.computer.model} lang={lang} model={ctx.bind.computer.model} home={ctx.bind.computer.home} modelLabel={modelName(models, lang)} />
            : <div className="n-page"><Fail t={t} msg={lang === "ar" ? "الحاسوب السحابي غير متاح لهذه الخطة." : "Cloud computer is not available on this plan."} retry={() => go("home")} /></div>)
          : tab === "auto" && bound !== "qalam" ? (ctx.bind.schedules ? <Schedules c={ctx} /> : <Home key={bound} c={ctx} firstName={getLaunch().firstName} models={models} modelsError={modelsError} modelsLoading={modelsLoading} reloadModels={reloadModels} />)
          : <Settings key={`${lang}:${bound}`} c={ctx} mode={mode} setMode={setMode} models={models} modelsError={modelsError} modelsLoading={modelsLoading} reloadModels={reloadModels} />}
      </main>
      <Sheet open={Boolean(offer && offer.model === bound)} onClose={() => setOffer(null)} title={lang === "ar" ? "شاشة النموذج" : "The model's screen"}>
        {offer && offer.model === bound && offer.handoff ? <ComputerHandoffBar offer={offer as HandoffOffer} ar={lang === "ar"} /> : null}
        {offer && offer.model === bound ? <GraphicalDesktop key={offer.model + offer.id} model={offer.model} ar={lang === "ar"} /> : null}
      </Sheet>
      {!page && ctx && (
        <nav className="n-nav" aria-label="Sham Pro">
          {navTabs(ctx.me.features, bound).map((id) => (
            <button key={id} type="button" aria-current={tab === id ? "page" : undefined} onClick={() => go(id)}>
              <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={tab === id ? 2.4 : 1.9} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={NAV_ICON[id]} /></svg>
              {NAV_KEY[id] ? n[NAV_KEY[id]!] : NAV_LABEL[id][lang]}
            </button>
          ))}
        </nav>
      )}
    </AppRoot>
  );
}
