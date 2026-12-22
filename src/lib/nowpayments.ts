// All NOWPayments invoices on the platform are fixed to USDT on TRON (TRC20).
// Funds are paid to the merchant's USDTTRC20 Payout Wallet configured in the NOWPayments account.
// This API never accepts or stores signing keys.
const NOWPAYMENTS_API = "https://api.nowpayments.io/v1";

export const NOWPAYMENTS_PAY_CURRENCY = "usdttrc20";

export function isNowPaymentsConfigured(): boolean {
  return !!process.env.NOWPAYMENTS_API_KEY;
}

export async function createInvoice(params: {
  priceAmount: number;
  orderId: string;
  orderDescription: string;
  ipnCallbackUrl: string;
  successUrl: string;
  cancelUrl: string;
}): Promise<{ ok: boolean; invoiceUrl?: string; error?: string }> {
  const apiKey = process.env.NOWPAYMENTS_API_KEY;
  if (!apiKey) return { ok: false, error: "NOWPayments غير مُفعَّل." };

  const res = await fetch(`${NOWPAYMENTS_API}/invoice`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "x-api-key": apiKey },
    body: JSON.stringify({
      price_amount: params.priceAmount,
      price_currency: "usd",
      pay_currency: NOWPAYMENTS_PAY_CURRENCY,
      order_id: params.orderId,
      order_description: params.orderDescription,
      ipn_callback_url: params.ipnCallbackUrl,
      success_url: params.successUrl,
      cancel_url: params.cancelUrl,
    }),
  });
  const data = await res.json().catch(() => null);
  if (!res.ok || !data?.invoice_url) {
    return { ok: false, error: data?.message || data?.code || "تعذّر إنشاء فاتورة الدفع" };
  }
  return { ok: true, invoiceUrl: data.invoice_url };
}
