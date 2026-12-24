import type { Metadata } from "next";

// One-time YouTube linking opened from the bot with a signed state: private, and expired without it.
export const metadata: Metadata = { robots: { index: false, follow: false } };

export default function YoutubeLinkLayout({ children }: { children: React.ReactNode }) {
  return <>{children}</>;
}
