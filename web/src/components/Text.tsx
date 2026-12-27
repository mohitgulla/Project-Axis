import type { ReactNode } from "react";

/** A short label beside a title or name, such as `Estimate`. */
export const Tag = ({ children }: { children: ReactNode }) => (
  <span className="whitespace-nowrap rounded-pill bg-control px-1.5 py-0.5 text-micro font-semibold text-secondary">
    {children}
  </span>
);

/** An explanation under a figure or a name. */
export const Small = ({ children }: { children: ReactNode }) => (
  <span className="axis-prose block text-caption text-secondary [overflow-wrap:anywhere]">{children}</span>
);
