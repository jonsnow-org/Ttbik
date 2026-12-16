import { NextRequest, NextResponse } from "next/server";
import { timingSafeEqual } from "crypto";
import { derivedToken, type EndpointModel } from "@/lib/modelEndpoints";
import { HOST_MODELS } from "@/lib/modelHostBootstrap";

// A running model host asks for the token of ONE more small model to serve beside the one it already has (owner 2026-12-16: Qalam on the Lightning Studio too).
// The host proves itself with the derived token of a model it already serves; only models in EXTENDABLE can be added this way (low-risk, owner-only models).
// Nothing else is returned: no GitHub or Kaggle token, no CRON_SECRET. A new box still needs a one-time code (/api/model-host/bootstrap).
export const dynamic = "force-dynamic";
export const EXTENDABLE: EndpointModel[] = ["qalam"];

const same = (a: string, b: string) => { const x = Buffer.from(a), y = Buffer.from(b); return x.length === y.length && x.length > 0 && timingSafeEqual(x, y); };

export async function POST(req: NextRequest) {
  const has = String(req.headers.get("x-host-model") || "").trim() as EndpointModel;
  const bearer = (req.headers.get("authorization") || "").replace(/^Bearer\s+/i, "").trim();
  if (!(HOST_MODELS as string[]).includes(has) || !bearer || !same(bearer, derivedToken(has))) return new NextResponse("unauthorized\n", { status: 401 });
  const b = await req.json().catch(() => ({}));
  const want = (Array.isArray(b.models) ? b.models : []).map((m: unknown) => String(m).trim()).filter((m: string) => (EXTENDABLE as string[]).includes(m)) as EndpointModel[];
  const lines = want.map((m) => { const t = derivedToken(m); return t ? `HOST_TOKEN_${m.toUpperCase()}=${t}` : ""; }).filter(Boolean);
  if (!lines.length) return new NextResponse("nothing to add\n", { status: 400 });
  return new NextResponse(lines.join("\n") + "\n", { status: 200, headers: { "content-type": "text/plain; charset=utf-8", "cache-control": "no-store" } });
}
