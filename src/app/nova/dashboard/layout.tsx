import type { Metadata } from "next";

// Private per-user dashboard (client-rendered): not a search page.
export const metadata: Metadata = { robots: { index: false, follow: false } };

export default function NovaDashboardLayout({ children }: { children: React.ReactNode }) {
  return <>{children}</>;
}
