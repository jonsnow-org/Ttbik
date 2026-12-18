"use client";

import { useState } from "react";

/** A value with a one-tap copy button (wallet addresses, codes). */
export default function CopyText({ value, label, done }: { value: string; label: string; done: string }) {
  const [ok, setOk] = useState(false);
  return (
    <div className="flex flex-wrap items-center gap-2">
      <code dir="ltr" className="break-all rounded-lg bg-slate-100 px-2 py-1 font-mono text-xs text-slate-900">{value}</code>
      <button
        type="button"
        onClick={() => { void navigator.clipboard?.writeText(value).then(() => { setOk(true); setTimeout(() => setOk(false), 2000); }); }}
        className="rounded-full border border-slate-300 px-3 py-1 text-xs font-bold"
      >
        {ok ? done : label}
      </button>
    </div>
  );
}
