// The chat side of the template store (src/lib/templateSales.ts): catalog → plans → payment method → code, and /renew for bots that already have a license.
// Plugged into the same callbacks as «احصل على بوت مشابه» (see botSalesChat.ts: its BOT_SALE_CALLBACK also matches `ts:*`), so every bot that sells activation codes gets it.
import { CATALOG, PLAN_LABEL, catalogItem, catalogText, createOrder, orderById, orderUsdtQuote, checkOrderUsdt, plansFor, planPrice, tplCodeMessage, renewedMessage, TPL_STARS_PREFIX, TPL_ORDER_PREFIX, ensureTplTables, type PlanKey } from "@/lib/templateSales";
import { adStars, siteAdStarsEnabled } from "@/lib/siteAds";
import { createInvoice, isNowPaymentsConfigured } from "@/lib/nowpayments";
import { prisma } from "@/lib/prisma";
import type { Tg, SalesOpts } from "@/lib/botSalesChat";

export const TPL_CALLBACK = /^ts:[A-Za-z0-9_:.-]{1,60}$/;
export const TEMPLATES_BUTTON = "🧩 قوالب البوتات";
export const isTemplatesRequest = (t: string) => String(t || "").trim() === TEMPLATES_BUTTON || /^\/templates(@\w+)?$/i.test(String(t || "").trim());
export const isRenewRequest = (t: string) => /^\/renew(@\w+)?$/i.test(String(t || "").trim());

type Btn = { text: string; callback_data: string };
const rows = (b: Btn[], per = 1) => { const r: Btn[][] = []; for (let i = 0; i < b.length; i += per) r.push(b.slice(i, i + per)); return r; };

export async function sendCatalog(tg: Tg, chat: string | number): Promise<void> {
  await tg("sendMessage", { chat_id: chat, text: catalogText(), reply_markup: { inline_keyboard: rows(CATALOG.map((c) => ({ text: `${c.title}`, callback_data: `ts:t:${c.template}` }))) } });
}
async function sendPlansFor(tg: Tg, chat: string | number, template: string, botId?: string) {
  const c = catalogItem(template);
  if (!c) return;
  const btns = plansFor(template).map(({ plan, usd }) => ({ text: `${PLAN_LABEL[plan]} — ${usd}$`, callback_data: botId ? `ts:rp:${botId}:${plan}` : `ts:p:${template}:${plan}` }));
  await tg("sendMessage", { chat_id: chat, text: `${c.title}\n${c.blurb}\n\nاختر المدة:`, reply_markup: { inline_keyboard: rows(btns, 2) } });
}
export async function sendRenewMenu(tg: Tg, chat: string | number, who: string): Promise<void> {
  await ensureTplTables();
  const mine = await prisma.$queryRaw<{ bot_id: string; template: string; expires_at: Date | null }[]>`SELECT bot_id, template, expires_at FROM bot_license WHERE owner_id = ${who} ORDER BY created_at`;
  if (!mine.length) { await tg("sendMessage", { chat_id: chat, text: "لا توجد عندك بوتات بترخيص مدفوع. اكتب /templates لتشتري قالبًا." }); return; }
  await tg("sendMessage", { chat_id: chat, text: "اختر البوت الذي تريد تجديده:", reply_markup: { inline_keyboard: rows(mine.map((m) => ({ text: `${catalogItem(m.template)?.title || m.template}${m.expires_at ? ` · ينتهي ${m.expires_at.toISOString().slice(0, 10)}` : " · بلا انتهاء"}`, callback_data: `ts:r:${m.bot_id}` }))) } });
}

async function payMenu(tg: Tg, chat: string | number, orderId: string, usd: number, stars: boolean) {
  const b: Btn[] = [{ text: "💵 USDT (TRC20) مباشرة", callback_data: `ts:usdt:${orderId}` }];
  if (stars && siteAdStarsEnabled()) b.push({ text: "⭐ نجوم تيليجرام", callback_data: `ts:st:${orderId}` });
  if (isNowPaymentsConfigured()) b.push({ text: "💎 عملات رقمية أخرى", callback_data: `ts:np:${orderId}` });
  await tg("sendMessage", { chat_id: chat, text: `المبلغ: ${usd}$. اختر طريقة الدفع، ويصلك الناتج هنا تلقائيًا بعد تأكيد الدفع:`, reply_markup: { inline_keyboard: rows(b) } });
}

/** Handles a `ts:*` button. Each order belongs to the user who tapped. */
export async function handleTemplateSaleCallback(tg: Tg, chat: string | number, who: string, data: string, o: SalesOpts): Promise<boolean> {
  if (!TPL_CALLBACK.test(String(data || ""))) return false;
  if (!chat || !who) return true;
  const send = (text: string) => tg("sendMessage", { chat_id: chat, text, ...(o.replyMarkup ? { reply_markup: o.replyMarkup } : {}) }).catch(() => null);
  const p = String(data).split(":");
  const act = p[1];
  if (act === "l") { await sendCatalog(tg, chat); return true; }
  if (act === "t" && p[2]) { await sendPlansFor(tg, chat, p[2]); return true; }
  if (act === "rn") { await sendRenewMenu(tg, chat, who); return true; }
  if (act === "r" && p[2]) {
    await ensureTplTables();
    const l = (await prisma.$queryRaw<{ template: string; owner_id: string }[]>`SELECT template, owner_id FROM bot_license WHERE bot_id = ${p[2]}`)[0];
    if (!l || l.owner_id !== who) { await send("هذا البوت ليس لك."); return true; }
    await sendPlansFor(tg, chat, l.template, p[2]);
    return true;
  }
  if ((act === "p" && p[2] && p[3]) || (act === "rp" && p[2] && p[3])) {
    let template = p[2], botId: string | null = null;
    if (act === "rp") {
      botId = p[2];
      const l = (await prisma.$queryRaw<{ template: string; owner_id: string }[]>`SELECT template, owner_id FROM bot_license WHERE bot_id = ${botId}`)[0];
      if (!l || l.owner_id !== who) { await send("هذا البوت ليس لك."); return true; }
      template = l.template;
    }
    const ord = await createOrder(who, template, p[3], botId).catch(() => null);
    if (!ord) { await send("هذه المدة غير متاحة لهذا القالب."); return true; }
    await payMenu(tg, chat, ord.id, ord.usd, o.stars);
    return true;
  }
  const ord = p[2] ? await orderById(p[2]) : null;
  if (!ord || ord.buyer_id !== who) { await send("الطلب غير موجود."); return true; }
  if (ord.status !== "PENDING") { if (ord.code) await send(tplCodeMessage(ord.code, who, o.site, ord)); return true; }
  const title = catalogItem(ord.template)?.title || ord.template;
  if (act === "usdt") {
    const q = await orderUsdtQuote(ord.id).catch(() => null);
    if (!q?.ok) { await send("تعذّر إنشاء طلب USDT الآن، اختر طريقة أخرى أو حاول بعد قليل."); return true; }
    await tg("sendMessage", { chat_id: chat, text: `💵 أرسل بالضبط ${q.amount} USDT على شبكة TRC20 إلى:\n${q.address}\n\nالمبلغ المميِّز يربط الدفع بطلبك تلقائيًا (صالح ${q.expiresInMin} دقيقة). بعد الإرسال اضغط الزر:`, reply_markup: { inline_keyboard: [[{ text: "✅ أرسلت، تحقّق", callback_data: `ts:chk:${ord.id}` }]] } }).catch(() => null);
    return true;
  }
  if (act === "chk") {
    const r = await checkOrderUsdt(ord.id).catch(() => null);
    if (r?.first && r.order) await send(r.code ? tplCodeMessage(r.code, who, o.site, r.order) : renewedMessage(r.order, r.expiresAt));
    else await tg("sendMessage", { chat_id: chat, text: "لم يصل بعد. تأكيد الشبكة يأخذ دقيقة أو اثنتين؛ وسيصلك الناتج هنا تلقائيًا حتى لو لم تضغط.", reply_markup: { inline_keyboard: [[{ text: "🔄 تحقّق مرة أخرى", callback_data: `ts:chk:${ord.id}` }]] } }).catch(() => null);
    return true;
  }
  if (act === "st") {
    if (!o.stars || !siteAdStarsEnabled()) { await send("الدفع بالنجوم غير متاح الآن، اختر USDT."); return true; }
    await tg("sendInvoice", { chat_id: chat, title: title.slice(0, 32), description: `${ord.bot_id ? "تجديد" : "تفعيل"} ${title} (${PLAN_LABEL[ord.plan as PlanKey] || ord.plan})`.slice(0, 120), payload: `${TPL_STARS_PREFIX}${ord.id}`, currency: "XTR", prices: [{ label: title.slice(0, 30), amount: adStars(ord.usd) }] }).catch(() => null);
    return true;
  }
  if (act === "np") {
    const inv = await createInvoice({ priceAmount: ord.usd, orderId: `${TPL_ORDER_PREFIX}${ord.id}`, orderDescription: `Bot template ${ord.template} ${ord.plan}`, ipnCallbackUrl: `${o.site}/api/ads/ipn`, successUrl: o.returnUrl, cancelUrl: o.returnUrl }).catch(() => null);
    await send(inv?.ok && inv.invoiceUrl ? `💎 ادفع من هنا، ويصلك الناتج تلقائيًا بعد التأكيد:\n${inv.invoiceUrl}` : "تعذّر إنشاء الفاتورة الآن، اختر USDT.");
    return true;
  }
  return true;
}
export { planPrice };
