import type { Metadata } from "next";

// One-time account verification opened from the bot with a signed state: private, and expired without it.
export const metadata: Metadata = { robots: { index: false, follow: false } };

export default function VerifyLinkLayout({ children }: { children: React.ReactNode }) {
  return <>{children}</>;
}
