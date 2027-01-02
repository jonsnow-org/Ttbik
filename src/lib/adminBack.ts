// «◀️ رجوع» for the owner's typed-input steps (broadcast, lookup, channel, unban). Without it the only way out of «قناة الاشتراك الإجباري»
// was «تخطّي», which removes the current channel (owner, 2027-01-02: every step gets a way back).
import { Keyboard } from "grammy";

export const ADMIN_BACK = "◀️ رجوع";

/** The keyboard of an input step: an optional action (e.g. «⏭ تخطّي») and the way back. */
export function adminBackKeyboard(action?: string): Keyboard {
  const kb = new Keyboard();
  if (action) kb.text(action).row();
  return kb.text(ADMIN_BACK).resized();
}

export const isAdminCancel = (pending: { mode?: string } | null | undefined, text: string): boolean =>
  !!pending?.mode?.startsWith("admin_") && (text === ADMIN_BACK || text === "/cancel");
