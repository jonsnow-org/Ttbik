"use client";

import type { ReactNode, MouseEvent } from "react";
import Link from "next/link";
import { trackEvent } from "@/lib/trackEvent";

type Props = {
  href: string;
  eventName: string;
  children: ReactNode;
  className?: string;
  target?: "_blank" | "_self";
  rel?: string;
  title?: string;
};

/** Conversion link for the business-services funnel, reusing the site's existing privacy-filtered event tracker. */
export default function BusinessServicesTrackedLink({
  href,
  eventName,
  children,
  className,
  target,
  rel,
  title,
}: Props) {
  const onClick = (_event: MouseEvent<HTMLAnchorElement>) => trackEvent(eventName);
  const external = /^https?:\/\//i.test(href);

  if (external) {
    return (
      <a href={href} target={target} rel={rel} title={title} className={className} onClick={onClick}>
        {children}
      </a>
    );
  }

  return (
    <Link href={href} title={title} className={className} onClick={onClick}>
      {children}
    </Link>
  );
}
