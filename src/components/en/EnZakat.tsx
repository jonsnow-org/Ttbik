"use client";

import { useState } from "react";
import { Card, Field, Result, num, fmt } from "./EnUi";

export default function EnZakat() {
  const [cash, setCash] = useState("5000");
  const [goldG, setGoldG] = useState("0");
  const [goldPrice, setGoldPrice] = useState("130");
  const [silverG, setSilverG] = useState("0");
  const [silverPrice, setSilverPrice] = useState("1.6");
  const [invest, setInvest] = useState("0");
  const [stock, setStock] = useState("0");
  const [owed, setOwed] = useState("0");
  const [debts, setDebts] = useState("0");
  const v = (s: string) => (Number.isFinite(num(s)) ? num(s) : 0);
  const assets = v(cash) + v(goldG) * v(goldPrice) + v(silverG) * v(silverPrice) + v(invest) + v(stock) + v(owed);
  const net = Math.max(0, assets - v(debts));
  const nisabGold = 85 * v(goldPrice), nisabSilver = 595 * v(silverPrice);
  const due = net >= nisabGold && nisabGold > 0;
  return (
    <Card>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Cash and bank balances" value={cash} set={setCash} />
        <Field label="Investments and shares (market value)" value={invest} set={setInvest} />
        <Field label="Gold you own (grams)" value={goldG} set={setGoldG} />
        <Field label="Gold price per gram (24k)" value={goldPrice} set={setGoldPrice} hint="Today's price in your currency" />
        <Field label="Silver you own (grams)" value={silverG} set={setSilverG} />
        <Field label="Silver price per gram" value={silverPrice} set={setSilverPrice} />
        <Field label="Business stock for sale (value)" value={stock} set={setStock} />
        <Field label="Money owed to you (expected back)" value={owed} set={setOwed} />
        <Field label="Debts due now" value={debts} set={setDebts} />
      </div>
      <Result label="Zakatable wealth after debts" value={fmt(net)} tone="slate" />
      <Result label={`Nisab (85 g of gold) = ${fmt(nisabGold)} · silver nisab (595 g) = ${fmt(nisabSilver)}`} value={due ? `Zakat due: ${fmt(net * 0.025)}` : "Below the nisab: no zakat due"} tone={due ? "emerald" : "pink"} />
      <p className="text-xs text-slate-500">Zakat is 2.5% of wealth that stayed at or above the nisab for one lunar year. Opinions differ on some assets; ask a scholar you trust for your case.</p>
    </Card>
  );
}
