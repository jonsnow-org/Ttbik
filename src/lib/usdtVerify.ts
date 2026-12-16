/**
 * Automatic on-chain verification for the manual "USDT (تحويل يدوي)" payment
 * option — owner decision 2026-09-20: manual payment confirmation must be
 * automatic, not admin-reviewed. Since the customer already provides the
 * transaction hash as transferReference, we can check TRON's own public
 * TronGrid API for a real, confirmed USDT-TRC20 transfer to our address
 * instead of trusting the customer's claim or waiting on a human.
 *
 * Only TRC20 (the site's default/configured USDT_NETWORK) is automated.
 * Any other network, or any lookup failure/timeout/mismatch, is treated as
 * "not verified yet" — the caller falls back to the existing manual-review
 * flow, so a TronGrid hiccup can never wrongly approve OR permanently block
 * an order.
 */

import { createHash } from "crypto";

// Official USDT (Tether) TRC20 contract address on TRON mainnet — a fixed,
// public constant, not a secret.
const USDT_TRC20_CONTRACT = "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t";

export interface UsdtVerifyResult {
  ok: boolean;
  reason: string;
  /** the transaction exists but is not final yet: check again later (never a rejection) */
  pending?: boolean;
  amount?: number;
}

export function usdtAutoVerifySupported(network: string | null | undefined): boolean {
  return (network || "TRC20").trim().toUpperCase() === "TRC20";
}

/**
 * Looks up the given address's recent TRC20 USDT transfers via TronGrid and
 * checks whether txHash is among them, sent TO our address, with an amount
 * covering expectedUsd (USDT is pegged 1:1 to USD, no FX conversion needed).
 */
export async function verifyTrc20UsdtPayment(
  txHash: string,
  toAddress: string,
  expectedUsd: number
): Promise<UsdtVerifyResult> {
  const hash = (txHash || "").trim().toLowerCase();
  const address = (toAddress || "").trim();
  if (!hash || !address) return { ok: false, reason: "missing tx hash or address" };
  if (!Number.isFinite(expectedUsd) || expectedUsd <= 0) return { ok: false, reason: "invalid amount" };

  // 1) Exact lookup of THIS transaction by its id (2026-12-17): result, confirmations, contract and recipient straight from the
  //    chain, and it works for a transaction of any age (the account list below only sees the latest 50 transfers).
  const byId = await checkTrc20Transfer(hash, address, expectedUsd).catch(() => null);
  if (byId && byId.status === "ok") return { ok: true, reason: "verified on-chain", amount: byId.amount };
  if (byId && byId.status === "invalid") return { ok: false, reason: byId.reason };
  if (byId && byId.status === "pending" && byId.found) return { ok: false, reason: byId.reason, pending: true };

  // 2) Fallback: the address's recent transfers (the original check).
  try {
    const url =
      `https://api.trongrid.io/v1/accounts/${encodeURIComponent(address)}/transactions/trc20` +
      `?limit=50&only_confirmed=true&contract_address=${USDT_TRC20_CONTRACT}`;
    const res = await fetch(url, { signal: AbortSignal.timeout(15000) });
    if (!res.ok) return { ok: false, reason: `tron api status ${res.status}` };

    const data = await res.json().catch(() => null);
    const list: any[] = Array.isArray(data?.data) ? data.data : [];
    const match = list.find((t) => String(t?.transaction_id || "").toLowerCase() === hash);
    if (!match) return { ok: false, reason: "transaction not found yet for this address" };
    if (String(match.to || "").trim() !== address) {
      return { ok: false, reason: "recipient address mismatch" };
    }

    const decimals = Number(match.token_info?.decimals ?? 6);
    const amount = Number(match.value) / 10 ** decimals;
    if (!(amount >= expectedUsd - 0.01)) {
      return { ok: false, reason: `amount too low: received ${amount}, expected ${expectedUsd}` };
    }

    return { ok: true, reason: "verified on-chain" };
  } catch (e) {
    return { ok: false, reason: e instanceof Error ? e.message : "lookup failed" };
  }
}

// ---------------------------------------------------------------------------------------------------------------------------
// Deterministic by-id verification (owner 2026-12-17: payments are approved by the chain, never by a guess or a person).
// TronGrid's free public endpoints, no key:
//   POST /wallet/gettransactioninfobyid        the receipt (result, block, logs) once the tx is in a block
//   POST /walletsolidity/gettransactioninfobyid the same, but only once the block is solidified (irreversible, ~19 blocks)
//   POST /wallet/getnowblock                    the head block, for the confirmation count
// The USDT Transfer event log gives the real recipient and amount (not the caller's claim).
// ---------------------------------------------------------------------------------------------------------------------------
const TRANSFER_TOPIC = "ddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef";
const USDT_TRC20_HEX = "a614f803b6fd780986a42c78ec9c7f77e6ded13c"; // TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t without the 0x41 prefix
export const MIN_CONFIRMATIONS = 19;
const B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz";

function sha256(buf: Uint8Array): Uint8Array {
  return new Uint8Array(createHash("sha256").update(buf).digest());
}
/** 20-byte hex address (no prefix) -> TRON base58check "T..." address. */
export function tronHexToBase58(hex20: string): string {
  const h = hex20.replace(/^0x/i, "").replace(/^41(?=[0-9a-f]{40}$)/i, "").toLowerCase();
  if (!/^[0-9a-f]{40}$/.test(h)) return "";
  const payload = new Uint8Array(21);
  payload[0] = 0x41;
  for (let i = 0; i < 20; i++) payload[i + 1] = parseInt(h.slice(i * 2, i * 2 + 2), 16);
  const check = sha256(sha256(payload)).slice(0, 4);
  const bytes = new Uint8Array(25);
  bytes.set(payload);
  bytes.set(check, 21);
  let n = BigInt("0x" + Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join(""));
  let out = "";
  while (n > BigInt(0)) { out = B58[Number(n % BigInt(58))] + out; n /= BigInt(58); }
  for (const b of bytes) { if (b === 0) out = "1" + out; else break; }
  return out;
}

export type Trc20Check = {
  status: "ok" | "pending" | "invalid";
  reason: string;
  /** the transaction was found on-chain (pending = waiting for confirmations, not "never sent") */
  found?: boolean;
  amount?: number;
  atomic?: string;
  to?: string;
  from?: string;
  confirmations?: number;
  blockTimeMs?: number;
};
export type Trc20CheckOptions = {
  /** require the exact atomic amount (unique-amount attribution) instead of "at least" */
  exactAtomic?: bigint | number | string;
  minConfirmations?: number;
  /** reject a transfer made before this moment (ms) */
  notBeforeMs?: number;
  fetchImpl?: typeof fetch;
};

async function postJson(f: typeof fetch, path: string, body: unknown): Promise<any> {
  const res = await f(`https://api.trongrid.io${path}`, { method: "POST", headers: { "content-type": "application/json", accept: "application/json" }, body: JSON.stringify(body), signal: AbortSignal.timeout(12000) });
  if (!res.ok) throw new Error(`tron api status ${res.status}`);
  return res.json();
}

/** Pure part: decide from the receipt, the solidified flag and the head block. Unit-tested. */
export function judgeTrc20Receipt(info: any, solid: boolean, headBlock: number, toAddress: string, expectedUsd: number, opts: Omit<Trc20CheckOptions, "fetchImpl"> = {}): Trc20Check {
  if (!info || typeof info !== "object" || !info.id) return { status: "pending", reason: "transaction not found on-chain yet", found: false };
  const minConf = opts.minConfirmations ?? MIN_CONFIRMATIONS;
  const result = String(info.receipt?.result || "");
  if (info.result === "FAILED" || (result && result !== "SUCCESS")) return { status: "invalid", reason: `transaction failed on-chain (${result || info.result})`, found: true };
  const contract = String(info.contract_address || "").toLowerCase().replace(/^41/, "");
  const logs: any[] = Array.isArray(info.log) ? info.log : [];
  const transfers = logs.filter((l) => String(l?.address || "").toLowerCase().replace(/^41/, "") === USDT_TRC20_HEX && Array.isArray(l?.topics) && String(l.topics[0] || "").toLowerCase() === TRANSFER_TOPIC && l.topics.length >= 3);
  if (contract !== USDT_TRC20_HEX || transfers.length === 0) return { status: "invalid", reason: "not a USDT (TRC20) transfer", found: true };
  const want = String(toAddress || "").trim();
  const mine = transfers.map((l) => ({ to: tronHexToBase58(String(l.topics[2]).slice(-40)), from: tronHexToBase58(String(l.topics[1]).slice(-40)), atomic: BigInt("0x" + (String(l.data || "0") || "0")) })).filter((t) => t.to === want);
  if (!mine.length) return { status: "invalid", reason: "recipient address mismatch", found: true };
  const atomic = mine.reduce((s, t) => s + t.atomic, BigInt(0));
  const amount = Number(atomic) / 1e6;
  const blockTimeMs = Number(info.blockTimeStamp || 0) || undefined;
  if (opts.notBeforeMs && blockTimeMs && blockTimeMs < opts.notBeforeMs - 120_000) return { status: "invalid", reason: "transfer is older than this request", found: true, amount, to: want, blockTimeMs };
  if (opts.exactAtomic !== undefined && opts.exactAtomic !== null) {
    if (atomic !== BigInt(String(opts.exactAtomic))) return { status: "invalid", reason: `amount mismatch: received ${amount}, expected exactly ${Number(BigInt(String(opts.exactAtomic))) / 1e6}`, found: true, amount, to: want, blockTimeMs };
  } else {
    const need = BigInt(Math.round(expectedUsd * 1e6));
    if (atomic < need) return { status: "invalid", reason: `amount too low: received ${amount}, expected ${expectedUsd}`, found: true, amount, to: want, blockTimeMs };
  }
  const block = Number(info.blockNumber || 0);
  const confirmations = block && headBlock ? Math.max(0, headBlock - block + 1) : 0;
  if (!solid && confirmations < minConf) return { status: "pending", reason: `waiting for confirmations (${confirmations}/${minConf})`, found: true, amount, atomic: atomic.toString(), to: want, from: mine[0].from, confirmations, blockTimeMs };
  return { status: "ok", reason: "verified on-chain", found: true, amount, atomic: atomic.toString(), to: want, from: mine[0].from, confirmations: Math.max(confirmations, solid ? minConf : 0), blockTimeMs };
}

/** Looks the transaction up by id and judges it. Network trouble throws (the caller retries later; nothing is rejected for it). */
export async function checkTrc20Transfer(txHash: string, toAddress: string, expectedUsd: number, opts: Trc20CheckOptions = {}): Promise<Trc20Check> {
  const hash = String(txHash || "").trim().toLowerCase().replace(/^0x/, "");
  if (!/^[0-9a-f]{64}$/.test(hash)) return { status: "invalid", reason: "not a valid transaction hash (64 hex characters)" };
  if (!/^T[1-9A-HJ-NP-Za-km-z]{33}$/.test(String(toAddress || "").trim())) return { status: "invalid", reason: "receiving address is not configured" };
  const f = opts.fetchImpl || fetch;
  const [info, solidInfo, head] = await Promise.all([
    postJson(f, "/wallet/gettransactioninfobyid", { value: hash }),
    postJson(f, "/walletsolidity/gettransactioninfobyid", { value: hash }).catch(() => null),
    postJson(f, "/wallet/getnowblock", {}).catch(() => null),
  ]);
  const solid = !!(solidInfo && solidInfo.id);
  const headBlock = Number(head?.block_header?.raw_data?.number || 0);
  return judgeTrc20Receipt(info && info.id ? info : solid ? solidInfo : info, solid, headBlock, String(toAddress).trim(), expectedUsd, opts);
}

/**
 * Replay protection shared by every flow that accepts a transaction hash (orders, bot purchases, exchange deals): a hash can pay
 * for exactly one thing. Returns true when this purpose+ref owns the hash (first claim, or the same claim again: idempotent).
 */
export async function claimChainTx(hash: string, purpose: string, ref: string): Promise<boolean> {
  const { prisma } = await import("@/lib/prisma");
  const h = String(hash || "").trim().toLowerCase().replace(/^0x/, "");
  await prisma.$executeRawUnsafe(`CREATE TABLE IF NOT EXISTS used_chain_tx (hash TEXT PRIMARY KEY, purpose TEXT NOT NULL, ref TEXT NOT NULL, at TIMESTAMPTZ NOT NULL DEFAULT now())`);
  await prisma.$executeRawUnsafe(`ALTER TABLE used_chain_tx ENABLE ROW LEVEL SECURITY`).catch(() => null);
  await prisma.$executeRawUnsafe(`INSERT INTO used_chain_tx (hash, purpose, ref) VALUES ($1, $2, $3) ON CONFLICT (hash) DO NOTHING`, h, purpose, ref);
  const rows = await prisma.$queryRawUnsafe<{ purpose: string; ref: string }[]>(`SELECT purpose, ref FROM used_chain_tx WHERE hash = $1`, h);
  return !!rows[0] && rows[0].purpose === purpose && rows[0].ref === ref;
}
