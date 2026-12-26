import { useQuery } from "@tanstack/react-query";

import { useSettings } from "./settings";

/**
 * The read-only API (axis/tower.py), one GET per tab. Amounts and shares arrive as exact
 * strings, already calculated; the app only formats them.
 */

/** On every answer. `sample` puts the "Sample data" label on the tab. */
interface TabBase {
  sample: boolean;
  as_of: string;
  cadence_s: number;
}
export interface Share {
  name: string;
  value: string;
  share: string;
}
export interface NetWorth extends TabBase {
  total: string;
  start: string;
  change: string;
  history: Array<{ at: string; value: string }>;
  assets: Share[];
  debts: Share[];
  accounts: Array<{ name: string; last4: string; kind: string; value: string }>;
}
export interface Holding {
  name: string;
  category: string;
  last4: string;
  value: string;
  gain: string;
  gain_share: string;
}
export interface Investments extends TabBase {
  total: string;
  gain: string;
  gain_share: string;
  categories: Share[];
  holdings: Holding[];
}
export interface Taxes extends TabBase {
  year: number;
  owed: string;
  paid: string;
  paid_share: string;
  left: string;
  short_term: string;
  long_term: string;
  net: string;
  months: Array<{ month: string; gain: string | null }>;
  current_month: string;
}
export interface CreditCards extends TabBase {
  points: number;
  programs: Share[];
  cards: Array<{ name: string; last4: string; program: string; points: number }>;
}
export interface Ops extends TabBase {
  sources: Array<{ name: string; at: string; cadence_s: number }>;
  accounts: Array<{ name: string; last4: string; use: string }>;
}

export interface Tabs {
  "net-worth": NetWorth;
  investments: Investments;
  taxes: Taxes;
  "credit-cards": CreditCards;
  ops: Ops;
}
export type TabName = keyof Tabs;

async function getTab<T extends TabName>(tab: T, signal: AbortSignal): Promise<Tabs[T]> {
  const res = await fetch(`/api/${tab}`, { headers: { Accept: "application/json" }, signal });
  if (!res.ok) throw new Error(`The server answered ${res.status}`);
  return (await res.json()) as Tabs[T];
}

/** One tab's data. Polls at the Settings interval, pauses while hidden, refreshes on focus. */
export function useTab<T extends TabName>(tab: T) {
  const { refreshS } = useSettings();
  return useQuery<Tabs[T]>({
    queryKey: ["tab", tab],
    queryFn: ({ signal }) => getTab(tab, signal),
    refetchInterval: refreshS * 1000,
  });
}
