// Trades of a curve, read from its external-out event messages (BuyEvent / SellEvent). Read-only.
import { Address, Transaction } from '@ton/core';
import { BuyEvent, SellEvent } from '../../sdk/dist/generated/BondingCurveV2.gen.js';

export const TOPIC_BUY = 0xa0a0a011n;
export const TOPIC_SELL = 0xa0a0a020n;

/** `ton` is the gross GRAM of the trade (fees included), `base` the GRAM that moved the curve (so base / tokens is the price), `tokens` the jettons; all in nano units. */
export interface Trade { curve: string; lt: string; ts: number; side: 'buy' | 'sell'; wallet: string; ton: string; base: string; tokens: string }

export function tradesOf(curve: string, tx: Transaction): Trade[] {
  const out: Trade[] = [];
  let i = 0;
  for (const m of tx.outMessages.values()) {
    const info = m.info;
    if (info.type !== 'external-out' || !info.dest) continue;
    const topic = info.dest.value;
    if (topic !== TOPIC_BUY && topic !== TOPIC_SELL) continue;
    const base = { curve, lt: (tx.lt + BigInt(i++)).toString(), ts: tx.now };
    try {
      if (topic === TOPIC_BUY) {
        const e = BuyEvent.fromSlice(m.body.beginParse());
        out.push({ ...base, side: 'buy', wallet: (e.buyer as Address).toString({ bounceable: false }), ton: e.tonInGross.toString(), base: e.tonInNet.toString(), tokens: e.jettonsOut.toString() });
      } else {
        const e = SellEvent.fromSlice(m.body.beginParse());
        out.push({ ...base, side: 'sell', wallet: (e.seller as Address).toString({ bounceable: false }), ton: e.tonOutGross.toString(), base: e.tonOutGross.toString(), tokens: e.jettonsIn.toString() });
      }
    } catch { /* an event this version cannot read is not a trade we can show */ }
  }
  return out;
}
