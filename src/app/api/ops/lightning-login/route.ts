import { NextRequest, NextResponse } from "next/server";
import { getSecret, setSecret } from "@/lib/hostedSecrets";
import { safeEqual } from "@/lib/mediaFrontDoor";

/**
 * The Lightning CLI login for the keeper workflow (.github/workflows/lightning-keeper.yml), kept sealed in the shared secrets table as AI_LIGHTNING_LOGIN.
 * Lightning rotates the refresh token on every refresh, so a fixed CI secret would die after one run: the keeper reads the login here, refreshes it, and writes the new one back.
 * Bearer CRON_SECRET only. GET returns the stored login (200) or 404; PUT replaces it. Nothing is logged. The owner can seed or replace it from the bot: /secret AI_LIGHTNING_LOGIN <login.json>.
 */
export const dynamic = "force-dynamic";
const NAME = "AI_LIGHTNING_LOGIN";

function allowed(req: NextRequest): boolean {
  const cron = (process.env.CRON_SECRET || "").trim();
  return !!cron && safeEqual(req.headers.get("authorization") || "", `Bearer ${cron}`);
}

export async function GET(req: NextRequest) {
  if (!allowed(req)) return new NextResponse("forbidden\n", { status: 403 });
  const v = await getSecret(NAME);
  if (!v) return new NextResponse("none\n", { status: 404 });
  return new NextResponse(v, { status: 200, headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" } });
}

export async function PUT(req: NextRequest) {
  if (!allowed(req)) return new NextResponse("forbidden\n", { status: 403 });
  const body = (await req.text()).trim();
  let ok = false;
  try { const j = JSON.parse(body); ok = typeof j?.refresh_token === "string" && typeof j?.access_token === "string"; } catch { ok = false; }
  if (!ok) return new NextResponse("not a Lightning login file\n", { status: 400 });
  await setSecret(NAME, body);
  return new NextResponse("stored\n", { status: 200 });
}
