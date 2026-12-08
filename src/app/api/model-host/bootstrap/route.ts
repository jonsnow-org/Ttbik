import { NextRequest, NextResponse } from "next/server";
import { redeemCode } from "@/lib/modelHostBootstrap";

// Public but useless without a live one-time code (issued from the owner's panel, 20 minutes, single use). Returns the host's environment file as plain text.
export const dynamic = "force-dynamic";

export async function POST(req: NextRequest) {
  const b = await req.json().catch(() => ({}));
  const env = await redeemCode(String(b.code || "")).catch(() => null);
  if (!env) return new NextResponse("invalid, used or expired code\n", { status: 403 });
  return new NextResponse(env, { status: 200, headers: { "content-type": "text/plain; charset=utf-8", "cache-control": "no-store" } });
}
