// The owner's USDT receiving wallet: TRON network (TRC20), confirmed by the owner on 2026-12-22.
// It is a public address (not a secret), committed here so every server shows the same one. The servers' env feed from Vercel is down
// (deploy/oracle/agent/env-sync.sh), so a server .env cannot be changed without logging in, and the old USDT_ADDRESS left in env must not win.
// The network is always TRC20 because the address is a TRON address; a USDT_NETWORK env saying ERC20/BEP20 would send buyers' money to the wrong chain.
export const OWNER_USDT_TRC20 = "TYoZe1S3cpzCzmuP2qdQLGvVRysm9XJ4Nu";
export const USDT_NETWORK_LABEL = "TRC20";
// The owner's other receiving addresses, from his NC wallet app, given on 2026-12-22 together with the TRON one above: ONE address per network for every product of the site.
// Public addresses, committed on purpose; environment overrides are ignored (a stale env must never send a buyer's money somewhere unknown).
export const OWNER_DOGE = "DNKS3nDN7EvXUhaLRPC7eGfdxmCz1LEtmR";
export const OWNER_TON_RECEIVE = "UQBozy30Y9PTKisPVc5-bP_21vus2gSdgzcr7meRLHDOxUWB";
const DOGE = /^D[1-9A-HJ-NP-Za-km-z]{25,34}$/;
const TON = /^(UQ|EQ)[A-Za-z0-9_-]{46}$/;
export function dogeAddress(): string { return DOGE.test(OWNER_DOGE) ? OWNER_DOGE : ""; }
export function tonReceiveAddress(): string { return TON.test(OWNER_TON_RECEIVE) ? OWNER_TON_RECEIVE : ""; }
const TRON = /^T[1-9A-HJ-NP-Za-km-z]{33}$/;

/** The address buyers send USDT (TRC20) to. Falls back to env USDT_ADDRESS only if the committed one were ever invalid. */
export function usdtAddress(): string {
  if (TRON.test(OWNER_USDT_TRC20)) return OWNER_USDT_TRC20;
  const e = (process.env.USDT_ADDRESS || "").trim();
  return TRON.test(e) ? e : "";
}
/** Always "TRC20" (the address is on TRON). */
export function usdtNetwork(): string {
  return USDT_NETWORK_LABEL;
}
