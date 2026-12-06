"use client";
import { useState } from "react";

const MODELS = [["shampro", "شام برو"], ["sham1", "شام 1"], ["computer", "حاسوب نوفا (Sprites)"]] as const;   // Nova (9B) and the media engine stay on GitHub: 2 cores / 12 GB is the whole free Oracle quota and it is shared with the site

export default function ModelHostPanel() {
  const [sel, setSel] = useState<string[]>(["shampro"]);
  const [cmd, setCmd] = useState("");
  const [msg, setMsg] = useState("");
  const [copied, setCopied] = useState(false);

  async function issue() {
    setMsg("..."); setCmd(""); setCopied(false);
    const r = await fetch("/api/admin/model-host/code", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ models: sel, site: location.origin }) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) { setMsg(j.error || "تعذّر الإصدار"); return; }
    setCmd(j.command); setMsg(`جاهز: يعمل مرة واحدة خلال ${j.expiresMin} دقيقة`);
  }
  async function copy() { try { await navigator.clipboard.writeText(cmd); setCopied(true); } catch { setMsg("انسخه يدويًا من الصندوق"); } }

  return (
    <div className="mt-6 space-y-4">
      <div className="flex flex-wrap gap-3">
        {MODELS.map(([id, label]) => (
          <label key={id} className="flex items-center gap-2 rounded-lg border px-3 py-2 text-sm">
            <input type="checkbox" checked={sel.includes(id)} onChange={(e) => setSel(e.target.checked ? [...sel, id] : sel.filter((x) => x !== id))} />{label}
          </label>
        ))}
      </div>
      <button onClick={issue} disabled={!sel.length} className="rounded-xl bg-slate-900 px-5 py-3 font-bold text-white disabled:opacity-40">إصدار أمر التثبيت</button>
      {msg && <p className="text-sm text-slate-600">{msg}</p>}
      {cmd && (
        <div className="space-y-2">
          <textarea readOnly value={cmd} dir="ltr" rows={6} className="w-full rounded-lg border bg-slate-50 p-3 font-mono text-xs" />
          <button onClick={copy} className="rounded-lg border px-4 py-2 text-sm font-bold">{copied ? "تم النسخ ✓" : "نسخ الأمر"}</button>
        </div>
      )}
    </div>
  );
}
