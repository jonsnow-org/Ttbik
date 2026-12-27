"use client";

import { toWesternDigits } from "@/lib/numberInput";
import { useState } from "react";
import { Card, Result, Seg } from "./EnUi";

const ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"];
const TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"];
const SCALES = ["", "thousand", "million", "billion", "trillion", "quadrillion"];

function under1000(n: number): string {
  const h = Math.floor(n / 100), r = n % 100;
  const parts: string[] = [];
  if (h) parts.push(`${ONES[h]} hundred`);
  if (r) parts.push(r < 20 ? ONES[r] : TENS[Math.floor(r / 10)] + (r % 10 ? `-${ONES[r % 10]}` : ""));
  return parts.join(" ");
}
/** Whole number (as digits) to English words. */
export function wholeToWords(digits: string): string {
  const d = digits.replace(/^0+(?=\d)/, "");
  if (d === "0") return "zero";
  const groups: number[] = [];
  for (let i = d.length; i > 0; i -= 3) groups.unshift(Number(d.slice(Math.max(0, i - 3), i)));
  if (groups.length > SCALES.length) return "number too large";
  return groups.map((g, i) => (g ? `${under1000(g)}${SCALES[groups.length - 1 - i] ? " " + SCALES[groups.length - 1 - i] : ""}` : "")).filter(Boolean).join(" ");
}
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

export default function EnNumberWords() {
  const [v, setV] = useState("1250.75");
  const [mode, setMode] = useState<"words" | "check">("words");
  const clean = v.replace(/[,\s]/g, "");
  const ok = /^-?\d{1,18}(\.\d+)?$/.test(clean);
  let words = "—";
  if (ok) {
    const neg = clean.startsWith("-");
    const [w, f = ""] = clean.replace("-", "").split(".");
    if (mode === "check") {
      const cents = Math.round(Number(`0.${f || "0"}`) * 100);
      words = `${cap(wholeToWords(w))} dollars and ${String(cents).padStart(2, "0")}/100`;
    } else {
      words = (neg ? "minus " : "") + wholeToWords(w) + (f ? ` point ${f.split("").map((c) => ONES[Number(c)]).join(" ")}` : "");
      words = cap(words);
    }
  }
  return (
    <Card>
      <Seg value={mode} set={setMode} options={[["words", "Number to words"], ["check", "Check writing (USD)"]]} />
      <label className="block text-sm font-bold text-slate-700">Number
        <input value={v} onChange={(e) => setV(toWesternDigits(e.target.value))} inputMode="decimal" className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-base font-normal" />
      </label>
      <Result label={ok ? "In words" : "Enter digits only (up to 18 before the point)"} value={words} />
      {ok && <button type="button" onClick={() => void navigator.clipboard?.writeText(words)} className="rounded-xl bg-slate-100 px-4 py-2 text-sm font-bold text-slate-800">Copy</button>}
    </Card>
  );
}
