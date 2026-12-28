"use client";

import { useState } from "react";
import { storeNetProfit } from "@/lib/storeProfit";
import { Card, Field, Result, num, fmt } from "./EnUi";

const FIELDS = [
  ["price", "Selling price per order"], ["cost", "Product cost"], ["shipping", "Shipping you pay"], ["gatewayPct", "Payment fee %"],
  ["gatewayFixed", "Fixed payment fee per order"], ["platformPct", "Marketplace / platform fee %"], ["adPerOrder", "Ad spend per order"], ["returnPct", "Return rate %"], ["orders", "Orders per month"],
] as const;

export default function EnStoreProfit() {
  const [v, setV] = useState<Record<string, string>>({ price: "100", cost: "40", shipping: "10", gatewayPct: "2.9", gatewayFixed: "0.3", platformPct: "0", adPerOrder: "15", returnPct: "8", orders: "100" });
  const n = (k: string) => (Number.isFinite(num(v[k])) ? num(v[k]) : 0);
  const r = storeNetProfit({ price: n("price"), cost: n("cost"), shipping: n("shipping"), gatewayPct: n("gatewayPct"), gatewayFixed: n("gatewayFixed"), platformPct: n("platformPct"), adPerOrder: n("adPerOrder"), returnPct: n("returnPct"), orders: n("orders") });
  const ok = n("price") > 0;
  return (
    <Card>
      <div className="grid gap-3 sm:grid-cols-2">
        {FIELDS.map(([k, l]) => <Field key={k} label={l} value={v[k]} set={(x) => setV({ ...v, [k]: x })} />)}
      </div>
      {ok ? (
        <div className="space-y-2">
          <Result label="Average net profit per order (after fees, shipping, ads and returns)" value={fmt(r.expectedPerOrder)} tone={r.expectedPerOrder >= 0 ? "emerald" : "pink"} />
          <div className="grid gap-2 sm:grid-cols-2">
            <Result label="Net margin" value={`${fmt(r.netMarginPct, 1)}%`} tone="slate" />
            <Result label="Profit per month" value={fmt(r.monthly)} tone="slate" />
            <Result label="Max ad spend per order to break even" value={fmt(r.maxAdPerOrder)} tone="slate" />
            <Result label="Break-even ROAS" value={r.breakEvenRoas ? `${fmt(r.breakEvenRoas, 2)}x` : "Not reachable"} tone="slate" />
          </div>
        </div>
      ) : <p className="rounded-xl bg-amber-50 px-4 py-3 text-sm text-amber-800">Enter a selling price above zero.</p>}
      <p className="text-xs text-slate-500">A returned order is assumed to come back to stock: shipping is paid both ways and the payment fee and ad cost are lost.</p>
    </Card>
  );
}
