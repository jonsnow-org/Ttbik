import type { Metadata } from "next";

// Private per-user connections page (client-rendered): not a search page.
export const metadata: Metadata = { robots: { index: false, follow: false } };

export default function NovaConnectionsLayout({ children }: { children: React.ReactNode }) {
  return <>{children}</>;
}
