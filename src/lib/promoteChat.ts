// Chat side of the direct-pay promotion (src/lib/promote.ts): `pm:*` buttons. Transport-agnostic: the caller passes a `tg(method, body)` bound to its own bot.
import { CODE_OF, KIND_CODE, PROMO_CALLBACK, PROMO_ORDER_PREFIX, PROMO_STARS_PREFIX, PROMO_PLANS, checkPromoUsdt, createPromoOrder, promoOrder, promoPaidMessage, promoUsdtQuote, type PromoKind, type PromoPlan } from "@/lib/promote";
import { createInvoice, isNowPaymentsConfigured } from "@/lib/nowpayments";
import { publicSiteUrl } from "@/lib/siteUrl";
import { adStars, siteBotInvoiceLink, siteBotUsername } from "@/lib/siteAds";

export type PromoTg = (method: string, body: Record<string, unknown>) => Promise<unknown>;
export const promoteButton = (kind: PromoKind, refId: string) => ({ text: "🚀 روّج (دفع مباشر)", data: `pm:m:${CODE_OF[kind]}:${refId}` });
export { PROMO_CALLBACK };

/** Handles a `pm:*` button. Returns false when `data` is not one. Each order belongs to the user who tapped. */
/** `stars`: offer ⭐ Telegram Stars too — paid and confirmed in the platform bot (@Admen10bot), so any bot may offer it. The buyer picks the method. */
export async function handlePromoCallback(tg: PromoTg, chat: string | number, who: string, data: string, botId: string | null, stars = false): Promise<boolean> {
  if (!PROMO_CALLBACK.test(String(data || ""))) return false;
  if (!chat || !who) return true;
  const send = (text: string, reply_markup?: unknown) => tg("sendMessage", { chat_id: chat, text, ...(reply_markup ? { reply_markup } : {}) }).catch(() => null);
  const p = String(data).split(":");
  const act = p[1];
  if (act === "m" && p[2] && p[3]) {
    const kind = KIND_CODE[p[2]];
    if (!kind) return true;
    const rows = (Object.keys(PROMO_PLANS) as PromoPlan[]).map((k) => [{ text: `${PROMO_PLANS[k].label} — ${PROMO_PLANS[k].usd}$`, callback_data: `pm:g:${p[2]}:${k}:${p[3]}` }]);
    await send(`🚀 ترويج ${kind === "listing" ? "المنتج" : "الوظيفة"}: يظهر أولًا في التصفح والبحث. اختر المدة:`, { inline_keyboard: rows });
    return true;
  }
  if (act === "g" && p[2] && p[3] && p[4]) {
    const kind = KIND_CODE[p[2]];
    if (!kind) return true;
    const r = await createPromoOrder(who, kind, p[4], p[3], botId).catch(() => null);
    if (!r || !r.ok) { await send(r && !r.ok ? r.error : "تعذّر إنشاء الطلب الآن."); return true; }
    const b = [[{ text: "💵 USDT (TRC20) مباشرة", callback_data: `pm:u:${r.order.id}` }]];
    if (isNowPaymentsConfigured()) b.push([{ text: "💎 عملات رقمية أخرى", callback_data: `pm:n:${r.order.id}` }]);
    if (stars) b.push([{ text: `⭐ نجوم تيليجرام (${adStars(r.order.usd)}⭐)`, callback_data: `pm:s:${r.order.id}` }]);
    await send(`المبلغ: ${r.order.usd}$ (${PROMO_PLANS[r.order.plan].label}). اختر طريقة الدفع، ويُفعَّل الترويج فور تأكيد الدفع:`, { inline_keyboard: b });
    return true;
  }
  const o = p[2] ? await promoOrder(p[2]) : null;
  if (!o || o.owner_id !== who) { await send("الطلب غير موجود."); return true; }
  if (o.status !== "PENDING") { await send("هذا الطلب مدفوع ومفعّل."); return true; }
  if (act === "u") {
    const q = await promoUsdtQuote(o.id).catch(() => null);
    if (!q?.ok) { await send("تعذّر إنشاء طلب USDT الآن، جرّب طريقة أخرى أو حاول بعد قليل."); return true; }
    await send(`💵 أرسل بالضبط ${q.amount} USDT على شبكة TRC20 إلى:\n${q.address}\n\nالمبلغ المميِّز يربط الدفع بطلبك تلقائيًا (صالح ${q.expiresInMin} دقيقة). بعد الإرسال اضغط الزر:`, { inline_keyboard: [[{ text: "✅ أرسلت، تحقّق", callback_data: `pm:c:${o.id}` }]] });
    return true;
  }
  if (act === "c") {
    const r = await checkPromoUsdt(o.id).catch(() => null);
    if (r?.first && r.order) await send(promoPaidMessage(r.order, r.until));
    else await send("لم يصل بعد. تأكيد الشبكة يأخذ دقيقة أو اثنتين؛ وسيُفعَّل الترويج وتصلك رسالة تلقائيًا حتى لو لم تضغط.", { inline_keyboard: [[{ text: "🔄 تحقّق مرة أخرى", callback_data: `pm:c:${o.id}` }]] });
    return true;
  }
  if (act === "s") {
    // Stars are paid in the platform bot (@Admen10bot): it issues the invoice and confirms PRM: in its own webhook
    const inv = await siteBotInvoiceLink({ title: "ترويج إعلان", description: `ترويج ${o.kind === "listing" ? "منتج" : "وظيفة"} (${PROMO_PLANS[o.plan].label})`, payload: `${PROMO_STARS_PREFIX}${o.id}`, usd: o.usd, label: "ترويج" }).catch(() => null);
    if (!inv || !inv.ok) { await send(inv && !inv.ok ? inv.error : "تعذّر إنشاء فاتورة النجوم الآن، اختر USDT."); return true; }
    await send(`⭐ ادفع ${inv.stars} نجمة من الزر؛ يُفعَّل الترويج تلقائيًا بعد التأكيد في بوت المنصة.`, { inline_keyboard: [[{ text: `⭐ ادفع ${inv.stars}`, url: inv.link }]] });
    return true;
  }
  if (act === "n") {
    const site = publicSiteUrl();
    const inv = await createInvoice({ priceAmount: o.usd, orderId: `${PROMO_ORDER_PREFIX}${o.id}`, orderDescription: `Promotion ${o.kind} ${o.plan}`, ipnCallbackUrl: `${site}/api/ads/ipn`, successUrl: site, cancelUrl: site }).catch(() => null);
    await send(inv?.ok && inv.invoiceUrl ? `💎 ادفع من هنا، ويُفعَّل الترويج تلقائيًا بعد التأكيد:\n${inv.invoiceUrl}` : "تعذّر إنشاء الفاتورة الآن، اختر USDT.");
    return true;
  }
  return true;
}
