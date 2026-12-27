/** Bot Mini App actions that create, pay or send something: a second tap while the first is on its way must not run them again. */
export const WRITE_ACTIONS = new Set([
  "ad_create", "ad_op", "admin_msg", "block", "report", "check_in", "withdraw", "stars_invoice", "remit_create",
  "deposit_chain", "deposit_crypto", "deposit_stars", "deposit_ton",
  "offer_create", "offer_accept", "offer_counter", "offer_reject", "order_received", "order_dispute",
  "listing_save", "listing_delete", "listing_toggle", "listing_feature", "wanted_save", "wanted_toggle", "wanted_delete", "earn_verify", "earn_report", "ex_list_verify", "job_post", "job_close", "tn_create", "tn_bid", "tn_award", "tn_close",
  "ct_sponsor", "ct_pay", "ct_claim", "kh_memorial", "kh_tap",
  "ex_asset_buy", "ex_asset_create", "ex_asset_transfer", "ex_asset_sale", "ex_asset_receive", "ex_asset_identity_request",
  "ex_deal_create", "ex_deal", "ex_pay", "ex_post", "ex_list_request",
]);

/** Runs `send` once for identical write requests that overlap; reads always go out. */
export function sendOnce<T>(inFlight: Map<string, Promise<unknown>>, action: string, body: unknown, send: () => Promise<T>): Promise<T> {
  if (!WRITE_ACTIONS.has(action)) return send();
  const key = `${action}:${JSON.stringify(body)}`;
  const running = inFlight.get(key) as Promise<T> | undefined;
  if (running) return running;
  const p = send().finally(() => inFlight.delete(key));
  inFlight.set(key, p);
  return p;
}
