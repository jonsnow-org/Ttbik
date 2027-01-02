"use client";
import { useApi } from "@/components/ui";
import { useI18n } from "@/lib/i18n";

// Athar's sister project: the Palmyra Launch coin platform. Read-only public data; links open the platform's own pages.
export const PALMYRA = (process.env.NEXT_PUBLIC_PALMYRA_URL || "https://ttbik-gate.jonsnowx1r.workers.dev").replace(/\/$/, "");
type Coin = { curve: string; symbol: string; name: string; url: string };
const Row = ({ c }: { c: Coin }) => <div className="kv"><a href={c.url} style={{ color: "var(--gold)" }}>{c.name || c.symbol} · {c.symbol} ›</a></div>;

/** Coins that were launched on this calendar date (only dates since the platform opened can have any). */
export function BornCoins({ date }: { date: number }) {
  const { t } = useI18n();
  const { data } = useApi<{ born: Coin[] }>(`${PALMYRA}/api/zenobia/network?date=${date}`, 300000);
  if (!data?.born?.length) return null;
  return <div className="card"><h3>{t("palmyra.born")}</h3>{data.born.map((c) => <Row key={c.curve} c={c} />)}</div>;
}

/** The connected wallet's side on Palmyra Launch and Zenobia. */
export function MyPalmyra({ address }: { address: string }) {
  const { t } = useI18n();
  const { data } = useApi<{ held: Coin[]; created: Coin[] }>(address ? `${PALMYRA}/api/zenobia/network?w=${encodeURIComponent(address)}` : null, 120000);
  return (
    <div className="card">
      <h3>{t("palmyra.mine")}</h3>
      {!!data?.held?.length && <><p className="muted">{t("palmyra.held")}</p>{data.held.map((c) => <Row key={c.curve} c={c} />)}</>}
      {!!data?.created?.length && <><p className="muted">{t("palmyra.created")}</p>{data.created.map((c) => <Row key={c.curve} c={c} />)}</>}
      <a className="btn ghost" href={`${PALMYRA}/zenobia/portfolio.html`}>{t("palmyra.open")}</a>
      <a className="btn ghost" href={`${PALMYRA}/zenobia/coins.html`}>{t("palmyra.coins")}</a>
      <a className="btn ghost" href={`${PALMYRA}/zenobia/hall.html`}>{t("palmyra.hall")}</a>
    </div>
  );
}
