/**
 * Is this person in the chat? A "restricted" member is still a member while is_member is true (a group that limits what
 * members may send reports them this way): counting them as gone locked them out of gated bots and clawed back their
 * task rewards. Pure.
 */
export function isChatMember(member: unknown): boolean {
  const m = member as { status?: string; is_member?: boolean } | null | undefined;
  if (!m) return false;
  if (m.status === "creator" || m.status === "administrator" || m.status === "member") return true;
  return m.status === "restricted" && m.is_member === true;
}

/**
 * The channel gate Athar and Zenobia share (owner decision, 2026-12-27): false only when Telegram says the person is not
 * in the channel. If the bot cannot check (it is not an admin there, or the channel is gone), nobody is locked out.
 */
export async function passesChannelGate(ask: () => Promise<unknown>): Promise<boolean> {
  try {
    return isChatMember(await ask());
  } catch (e) {
    const err = e as { description?: unknown; message?: unknown } | null;
    return !/user not found|participant/i.test(String(err?.description || err?.message || ""));
  }
}
