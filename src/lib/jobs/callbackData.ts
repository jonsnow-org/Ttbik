/**
 * Telegram refuses a whole message when any inline button's callback_data is longer than 64 bytes. The jobs bot's
 * «➡️ 5 نتائج أخرى» used to carry the URL-encoded search inside the button, and Arabic grows about 9× when URL-encoded, so a
 * search of a few Arabic words made the results message itself fail. Pure helpers (unit-tested in jobsRound*.test.ts).
 */
export const CALLBACK_DATA_MAX_BYTES = 64;

export type MoreQuery = { kind: "posting" | "listing" | "wanted"; q: string } | { kind: "professional"; q: string; region: string };

export function fitsCallbackData(data: string): boolean {
  return Buffer.byteLength(data, "utf8") <= CALLBACK_DATA_MAX_BYTES;
}

/** The old format, query inside the button: still used when it fits, and still parsed for buttons already sent. */
export function legacyMoreCallback(query: MoreQuery, nextOffset: number): string {
  return query.kind === "professional"
    ? `jmore|professional|${encodeURIComponent(query.q)}|${encodeURIComponent(query.region)}|${nextOffset}`
    : `jmore|${query.kind}|${encodeURIComponent(query.q)}|${nextOffset}`;
}

/** The short format: the query is kept server-side (the user's pendingAction) and the button carries only the offset. */
export const storedMoreCallback = (nextOffset: number) => `jmore|p|${Math.max(0, Math.floor(nextOffset))}`;

/** Which callback to put on the button: the legacy one when it fits, otherwise the stored one (the caller must store the query). */
export function moreCallbackFor(query: MoreQuery, nextOffset: number): { data: string; needsStore: boolean } {
  const legacy = legacyMoreCallback(query, nextOffset);
  return fitsCallbackData(legacy) ? { data: legacy, needsStore: false } : { data: storedMoreCallback(nextOffset), needsStore: true };
}
