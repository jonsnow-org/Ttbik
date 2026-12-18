import { isOwnerServer } from "@/lib/isOwner";
import { headers } from "next/headers";
import HouseAdSlot from "./HouseAdSlot";

/**
 * Named placement seam. Each position shows the site's own offers (HouseAdSlot.tsx); network ads come only from
 * Monetag (owner decision 2026-12-18). Set a position to false to fall back to the owner-only dashed placeholder.
 */
const HAS_CODE: Record<string, boolean> = {
  "header-banner": true,
  "in-content": true,
  "footer-banner": true,
};

export default async function AdSlot({
  position,
  label,
  isOwner: isOwnerProp,
}: {
  position: keyof typeof HAS_CODE;
  label: string;
  /** Optional: skip a cookies() round-trip when the parent already resolved owner. */
  isOwner?: boolean;
}) {
  const isOwner = isOwnerProp ?? (await isOwnerServer());

  if (HAS_CODE[position]) {
    // Owner navigates the site ad-free (real complaint: live ads were
    // showing to the owner too, getting in the way of managing the site).
    // Real visitors are completely unaffected -- this only checks the
    // owner's own cookie, never a visitor's.
    if (isOwner) return null;
    // English desk pages (/en/*) get the English offers; every other page the Arabic ones.
    const pathname = (await headers()).get("x-pathname") || "";
    const lang = pathname === "/en" || pathname.startsWith("/en/") ? "en" : "ar";
    return <HouseAdSlot position={position as "header-banner" | "in-content" | "footer-banner"} lang={lang} />;
  }

  if (!isOwner) return null;

  return (
    <div className="rounded border border-dashed border-amber-300 bg-amber-50 px-3 py-2 text-center text-xs text-amber-700">
      📢 موضع إعلان محجوز: {label} ({position}) — لا يظهر للزوار حتى يُوضع كود الإعلان
    </div>
  );
}
