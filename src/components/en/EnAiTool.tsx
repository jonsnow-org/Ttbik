"use client";

import { useState } from "react";
import { Card, Seg } from "./EnUi";

/** One form for the English AI tools: posts { ...body, lang: "en" } to the same free-tools API the Arabic page uses and shows { output } or { error }. */
export default function EnAiTool({ api, modes, field = "input", placeholder, button, max = 1500 }: { api: string; modes?: [string, string][]; field?: string; placeholder: string; button: string; max?: number }) {
  const [mode, setMode] = useState(modes?.[0]?.[0] || "");
  const [text, setText] = useState("");
  const [out, setOut] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const go = async () => {
    if (!text.trim() || busy) return;
    setBusy(true); setErr(""); setOut(""); setCopied(false);
    try {
      const r = await fetch(api, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ [field]: text.slice(0, max), mode: mode || undefined, lang: "en" }) });
      const j = await r.json().catch(() => ({}));
      if (j.output) setOut(String(j.output).replace(/\*\*(.+?)\*\*/g, "$1").replace(/^#+\s*/gm, ""));
      else setErr(j.error && !/[؀-ۿ]/.test(j.error) ? j.error : r.status === 429 ? "Too many requests, please wait a few minutes." : "Could not get an answer now, please try again.");
    } catch {
      setErr("Network error, please try again.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card>
      {modes && <Seg value={mode} set={setMode} options={modes} />}
      <textarea value={text} onChange={(e) => setText(e.target.value)} placeholder={placeholder} rows={6} maxLength={max} className="w-full rounded-xl border border-slate-300 p-3 text-base" />
      <button type="button" onClick={go} disabled={busy || !text.trim()} className="w-full rounded-xl bg-emerald-600 py-3 font-bold text-white disabled:opacity-50">{busy ? "Working…" : button}</button>
      {err && <p className="rounded-xl bg-pink-50 px-4 py-3 text-sm font-semibold text-pink-900">{err}</p>}
      {out && (
        <div className="space-y-2">
          <div className="whitespace-pre-wrap rounded-xl bg-emerald-50 p-4 text-[15px] leading-7 text-slate-900">{out}</div>
          <button type="button" onClick={() => { void navigator.clipboard?.writeText(out); setCopied(true); }} className="rounded-xl bg-slate-100 px-4 py-2 text-sm font-bold">{copied ? "Copied ✓" : "Copy"}</button>
        </div>
      )}
      <p className="text-xs text-slate-500">Free, no signup. AI output can be wrong: review it before you publish.</p>
    </Card>
  );
}
