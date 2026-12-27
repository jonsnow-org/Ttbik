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
