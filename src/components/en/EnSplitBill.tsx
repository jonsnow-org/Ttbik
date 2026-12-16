"use client";

import { useState } from "react";
import { Card, Field, Result, num, fmt } from "./EnUi";

type P = { name: string; paid: string };

/** Who pays whom so that everyone ends up paying the same share. */
export function settle(people: { name: string; paid: number }[]): { from: string; to: string; amount: number }[] {
  const total = people.reduce((s, p) => s + p.paid, 0);
  const share = total / Math.max(1, people.length);
  const bal = people.map((p) => ({ name: p.name, b: p.paid - share }));
  const debt = bal.filter((x) => x.b < -0.005).sort((a, b) => a.b - b.b), cred = bal.filter((x) => x.b > 0.005).sort((a, b) => b.b - a.b);
  const out: { from: string; to: string; amount: number }[] = [];
  let i = 0, j = 0;
  while (i < debt.length && j < cred.length) {
    const a = Math.min(-debt[i].b, cred[j].b);
    out.push({ from: debt[i].name, to: cred[j].name, amount: Math.round(a * 100) / 100 });
    debt[i].b += a; cred[j].b -= a;
    if (debt[i].b > -0.005) i++;
    if (cred[j].b < 0.005) j++;
  }
  return out;
}

export default function EnSplitBill() {
  const [bill, setBill] = useState("120");
  const [tip, setTip] = useState("15");
  const [n, setN] = useState("4");
  const [people, setPeople] = useState<P[]>([{ name: "Sam", paid: "60" }, { name: "Lina", paid: "30" }, { name: "Omar", paid: "0" }]);
  const total = num(bill) * (1 + (Number.isFinite(num(tip)) ? num(tip) : 0) / 100);
  const list = people.map((p) => ({ name: p.name.trim() || "?", paid: Number.isFinite(num(p.paid)) ? num(p.paid) : 0 }));
  const moves = settle(list);
  const set = (i: number, k: keyof P, v: string) => setPeople(people.map((p, j) => (j === i ? { ...p, [k]: v } : p)));
  return (
    <div className="space-y-4">
      <Card>
        <p className="font-bold">Split a bill evenly</p>
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label="Bill" value={bill} set={setBill} />
          <Field label="Tip %" value={tip} set={setTip} />
          <Field label="People" value={n} set={setN} />
        </div>
        <Result label={`Total with tip ${fmt(total)}`} value={`Each pays ${fmt(total / Math.max(1, Math.floor(num(n)) || 1))}`} />
      </Card>
      <Card>
        <p className="font-bold">Settle up: who paid what?</p>
        {people.map((p, i) => (
          <div key={i} className="flex gap-2">
            <input aria-label="name" value={p.name} onChange={(e) => set(i, "name", e.target.value)} className="w-1/2 rounded-xl border border-slate-300 px-3 py-2" />
            <input aria-label="paid" value={p.paid} onChange={(e) => set(i, "paid", e.target.value)} inputMode="decimal" className="w-1/3 rounded-xl border border-slate-300 px-3 py-2" />
            <button type="button" onClick={() => setPeople(people.filter((_, j) => j !== i))} className="rounded-xl bg-slate-100 px-3 text-sm" aria-label="remove">✕</button>
          </div>
        ))}
        <button type="button" onClick={() => setPeople([...people, { name: "", paid: "0" }])} className="rounded-xl bg-slate-100 px-4 py-2 text-sm font-bold">+ Add person</button>
        <Result label={`Total ${fmt(list.reduce((s, p) => s + p.paid, 0))} · fair share ${fmt(list.reduce((s, p) => s + p.paid, 0) / Math.max(1, list.length))}`} value={moves.length ? `${moves.length} payment${moves.length > 1 ? "s" : ""} settle everything` : "Everyone is even"} tone="slate" />
        <ul className="space-y-1 text-sm">{moves.map((m, i) => <li key={i} className="rounded-lg bg-emerald-50 px-3 py-2"><b>{m.from}</b> pays <b>{m.to}</b> {fmt(m.amount)}</li>)}</ul>
      </Card>
    </div>
  );
}
