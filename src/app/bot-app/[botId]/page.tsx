import type { Metadata, Viewport } from "next";
import { notFound } from "next/navigation";
import { prisma } from "@/lib/prisma";
import { appSection, remitPayPayload } from "@/lib/botApp/buttons";
import BotMiniApp from "./BotMiniApp";
import StreakMiniApp from "./StreakMiniApp";
import JobsMiniApp from "./JobsMiniApp";
import TreasuryMiniApp from "./TreasuryMiniApp";

// Each bot's own Mini App, chosen by the bot's template. A standalone Telegram app with no site header, nav or footer (see the
// /bot-app branch in src/app/layout.tsx) and no links into the website. Every call goes to /api/bot-app/<botId>, which proves
// the user with initData signed by THIS bot's token.
//  - AD_BOT (ads & earn owner/supervisor bots): ad system + wallet + referrals, USDT remittances, channels & groups exchange.
//  - STREAK_BOT (daily chains, @Slaselbot): daily chains, group khatma, group contests.
//  - JOBS_BOT (jobs & store, @Saragptbotbot): store, seller shops, offers & orders, work, tenders, balance, profile.
export const dynamic = "force-dynamic";
export const metadata: Metadata = { title: "التطبيق", robots: { index: false, follow: false } };
export const viewport: Viewport = { width: "device-width", initialScale: 1, viewportFit: "cover" };

export default async function BotAppPage({ params, searchParams }: { params: Promise<{ botId: string }>; searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const { botId } = await params;
  const sp = await searchParams;
  const s = appSection(sp.s);
  const pay = typeof sp.pay === "string" ? remitPayPayload(`pay_${sp.pay}`) : null;
  if (botId === "site") return <TreasuryMiniApp botId="site" />; // the site bot (@Admen10bot) has no Bot row: its Mini App is the owner's treasury
  const row = await prisma.bot.findUnique({ where: { id: botId }, select: { template: true } }).catch(() => null);
  if (!row) notFound();
  if (row.template === "STREAK_BOT") {
    const k = typeof sp.k === "string" && /^[a-z2-9]{8}$|^\d{1,12}$/.test(sp.k) ? sp.k : null;
    return <StreakMiniApp botId={botId} section={s === "khatma" || s === "contests" ? s : "home"} khatma={k} />;
  }
  if (row.template === "JOBS_BOT") {
    const str = (v: unknown, re: RegExp) => (typeof v === "string" && re.test(v) ? v : null);
    const jobsSections = ["store", "shops", "shop", "myshop", "orders", "work", "tenders", "account", "remit", "exchange"] as const;
    const js = (jobsSections as readonly string[]).includes(s) ? (s as (typeof jobsSections)[number]) : "home";
    return <JobsMiniApp botId={botId} section={js} slug={str(sp.slug, /^[a-z2-9]{7}$/)} item={str(sp.item, /^[0-9a-f-]{36}$/i)} pay={js === "remit" ? pay : null} />;
  }
  if (row.template === "AD_BOT") {
    return <BotMiniApp botId={botId} section={["home", "earn", "create", "ads", "wallet", "referrals", "remit", "exchange"].includes(s) ? s : "home"} pay={pay} />;
  }
  notFound();
}
