import { timingSafeEqual } from "node:crypto";

/**
 * Validates internal scheduled-job requests.
 * The secret is accepted only in the Authorization header; query parameters are
 * deliberately ignored so credentials never become part of access-log URLs.
 */
export function isCronAuthorized(req: Request): boolean {
  const secret = process.env.CRON_SECRET || "";
  if (!secret) return false;

  const expected = Buffer.from(`Bearer ${secret}`, "utf8");
  const supplied = Buffer.from(req.headers.get("authorization") || "", "utf8");
  return expected.length > 0 && supplied.length === expected.length && timingSafeEqual(supplied, expected);
}
