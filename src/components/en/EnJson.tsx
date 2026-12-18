"use client";

import { useState } from "react";
import { Card } from "./EnUi";

function sortKeys(v: unknown): unknown {
  if (Array.isArray(v)) return v.map(sortKeys);
  if (v && typeof v === "object") return Object.fromEntries(Object.keys(v as object).sort().map((k) => [k, sortKeys((v as Record<string, unknown>)[k])]));
  return v;
}
function where(text: string, msg: string): string {
  const m = /position (\d+)/.exec(msg);
  if (!m) return msg;
  const pos = Number(m[1]);
  const before = text.slice(0, pos);
  const line = before.split("\n").length, col = pos - before.lastIndexOf("\n");
  return `${msg} (line ${line}, column ${col})`;
}

export default function EnJson() {
  const [text, setText] = useState('{"name":"Sham AI","tools":["json","qr"],"free":true}');
  const [out, setOut] = useState("");
  const [err, setErr] = useState("");
  const [indent, setIndent] = useState(2);
  const [copied, setCopied] = useState(false);
  const run = (kind: "format" | "minify" | "sort") => {
    setCopied(false);
    try {
      let v = JSON.parse(text);
      if (kind === "sort") v = sortKeys(v);
      setOut(kind === "minify" ? JSON.stringify(v) : JSON.stringify(v, null, indent));
      setErr("");
    } catch (e) {
      setOut("");
      setErr(where(text, (e as Error).message));
    }
  };
  const btn = "rounded-xl px-4 py-2 text-sm font-bold";
  return (
    <Card>
      <label className="block text-sm font-bold text-slate-700" htmlFor="json-in">Paste JSON</label>
      <textarea id="json-in" value={text} onChange={(e) => setText(e.target.value)} spellCheck={false} rows={10} className="w-full rounded-xl border border-slate-300 p-3 font-mono text-sm" />
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" onClick={() => run("format")} className={`${btn} bg-emerald-600 text-white`}>Format / validate</button>
        <button type="button" onClick={() => run("minify")} className={`${btn} bg-slate-800 text-white`}>Minify</button>
        <button type="button" onClick={() => run("sort")} className={`${btn} bg-slate-100 text-slate-800`}>Sort keys</button>
        <label className="text-sm text-slate-600">Indent{" "}
          <select value={indent} onChange={(e) => setIndent(Number(e.target.value))} className="rounded-lg border border-slate-300 px-2 py-1">
            <option value={2}>2 spaces</option><option value={4}>4 spaces</option><option value={1}>1 space</option>
          </select>
        </label>
      </div>
      {err && <p className="rounded-xl bg-pink-50 px-4 py-3 text-sm font-semibold text-pink-900">Invalid JSON: {err}</p>}
      {out && (
        <div className="space-y-2">
          <p className="rounded-xl bg-emerald-50 px-4 py-2 text-sm font-semibold text-emerald-900">Valid JSON ✓ ({out.length.toLocaleString("en-US")} characters)</p>
          <pre className="max-h-96 overflow-auto rounded-xl bg-slate-900 p-3 text-xs text-slate-100">{out}</pre>
          <button type="button" onClick={() => { void navigator.clipboard?.writeText(out); setCopied(true); }} className={`${btn} bg-slate-100 text-slate-800`}>{copied ? "Copied ✓" : "Copy result"}</button>
        </div>
      )}
    </Card>
  );
}
