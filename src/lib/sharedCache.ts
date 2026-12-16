// Site round 2026-12-16: a value that is the same for every visitor (a bot's @username from Telegram's getMe) is kept in Next's shared data cache,
// so a cold server instance does not call Telegram again before it can render the page (/khatma, /contests, /shop took 2.5-9.6 s on a cold start).
import { unstable_cache } from "next/cache";

/** `fn()` cached for `seconds` across server instances. An empty answer is never cached. Outside a Next request (tests, scripts) it just calls `fn`. */
export async function sharedCachedString(key: string, fn: () => Promise<string>, seconds: number): Promise<string> {
  try {
    return await unstable_cache(async () => {
      const v = await fn();
      if (!v) throw new Error("empty-answer");
      return v;
    }, ["shared-string", key], { revalidate: seconds })();
  } catch (e) {
    if ((e as Error)?.message === "empty-answer") return "";
    return fn();
  }
}
