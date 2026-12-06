import { NextRequest, NextResponse } from "next/server";
import { isOwnerServer } from "@/lib/isOwner";
import { issueCode, parseModels } from "@/lib/modelHostBootstrap";

// Owner only. Issues a one-time code (20 minutes, single use) and the ready-to-paste Oracle "Run command" text that installs the model host.
export const dynamic = "force-dynamic";

export async function POST(req: NextRequest) {
  if (!(await isOwnerServer())) return NextResponse.json({ error: "unauthorized" }, { status: 401 });
  const b = await req.json().catch(() => ({}));
  const models = parseModels(b.models ?? "shampro");
  if (!models.length) return NextResponse.json({ error: "no valid model" }, { status: 400 });
  const site = String(b.site || "").trim().replace(/\/$/, "");
  if (!/^https:\/\/[A-Za-z0-9.-]+(:\d+)?$/.test(site)) return NextResponse.json({ error: "site must be an https address" }, { status: 400 });
  const { code, expiresMin } = await issueCode(models);
  const command = `curl -fsSL https://raw.githubusercontent.com/jonsnow-org/ttbik/claude/free-services-marketplace-h6rwk2/hosting/oracle/run.sh | HOST_MODELS='${models.join(" ")}' HOST_SITE='${site}' HOST_CODE='${code}' bash -s install`;
  return NextResponse.json({ models, expiresMin, command });
}
