import type { ComponentType, SVGProps } from "react";

import { IconCreditCards, IconInvestments, IconNetWorth, IconOps, IconTaxes } from "../components/icons";
import type { TabName } from "./api";

/** A screen of its own, opened from the Net Worth card. It is not in the navigation. */
export const PROJECTION = { tab: "projection", to: "/projection", label: "Projection" } as const;

/** The five tabs, in order. The app opens on the first. */
export const NAV: ReadonlyArray<{
  tab: TabName;
  to: string;
  label: string;
  icon: ComponentType<SVGProps<SVGSVGElement>>;
}> = [
  { tab: "net-worth", to: "/", label: "Net Worth", icon: IconNetWorth },
  { tab: "investments", to: "/investments", label: "Investments", icon: IconInvestments },
  { tab: "taxes", to: "/taxes", label: "Taxes", icon: IconTaxes },
  { tab: "credit-cards", to: "/credit-cards", label: "Credit Cards", icon: IconCreditCards },
  { tab: "ops", to: "/ops", label: "Ops", icon: IconOps },
];
