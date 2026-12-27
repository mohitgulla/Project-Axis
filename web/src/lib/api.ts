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
export interface NetWorthAccount {
  name: string;
  /** Empty when the account has no number. */
  last4: string;
  value: string;
  /** The owner updates it by hand in Copilot. */
  by_hand: boolean;
  /** Set for an account that Copilot does not cover: its own currency and the rate used. */
  manual: { currency: string; amount: string; as_of: string; rate_date: string; rate_source: string } | null;
}
/** The lines of a range's change. Added, vested, retirement, unclassified and rest add up to it. */
export interface NetWorthMoves {
  added: string;
  income: string;
  /** Negative, unless refunds were more than purchases. */
  spending: string;
  /** Null when the vault has none for these years. */
  vested: string | null;
  retirement: string | null;
  unclassified: string;
  unclassified_count: number;
  rest: string;
  notes: string[];
}
export interface NetWorthRange {
  name: string;
  start: string;
  end: string;
  start_value: string;
  change: string;
  /** Null when the range starts at or below zero. */
  share: string | null;
  /** Null when the snapshot has no transactions. */
  moves: NetWorthMoves | null;
}
export interface NetWorth extends Omit<TabBase, "as_of"> {
  /** The day of the Copilot snapshot, or null without one. */
  as_of: string | null;
  /** Why there are no figures at all, such as a vault that cannot be opened. */
  problem: string | null;
  copilot_problem: string | null;
  manual_problem: string | null;
  moves_problem: string | null;
  manual_total: string | null;
  total: string | null;
  /** Copilot's accounts against its own net worth for the day, which can be missing. */
  check: { matches: boolean; accounts: string; copilot: string | null; difference: string | null } | null;
  ranges: NetWorthRange[];
  history: Array<{ day: string; value: string | null }>;
  days_without_figure: number;
  groups: Array<{ name: string; debt: boolean; value: string; accounts: NetWorthAccount[] }>;
}
export type CaseName = "low" | "middle" | "high";
/** One case on one day. The lines from `start` to `taxes` add up to `total`. */
export interface ProjectionLines {
  total: string;
  start: string;
  growth: string;
  pay: string;
  spending: string;
  contributions: string;
  vests: string;
  taxes: string;
  /** Investments turned into cash to cover a shortfall. In no total. */
  sold: string;
}
/** Every figure is an estimate. */
export interface Projection extends Omit<TabBase, "as_of"> {
  /** The day of the starting balances, or null without them. */
  as_of: string | null;
  /** Why there is no projection. */
  problem: string | null;
  end: string;
  history: Array<{ day: string } & Record<CaseName, string>>;
  goals: Array<{
    amount: string;
    by: string;
    cases: Array<{ case: CaseName; value: string; reached: boolean; gap: string | null }>;
  }>;
  goal_problem: string | null;
  years: Array<{ day: string } & Record<CaseName, ProjectionLines>>;
  /** Percent a year. */
  assumptions: Array<{ name: string; reason: string } & Record<CaseName, string>>;
  figures: Array<{ name: string; value: string; detail: string }>;
  left_out: string[];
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
/** On every part of the Taxes tab: the vault files behind it, and what is not there. */
export interface TaxSection {
  sources: Array<{ file: string; saved: string }>;
  waiting: string[];
  problems: string[];
  missing: string[];
}
export interface EstimateRow {
  line: string;
  kind: "item" | "total";
  amount: string;
  status: string;
  note: string;
}
export interface GainsRow {
  year: number;
  net_short_term: string | null;
  net_long_term: string | null;
  total_net: string | null;
  carryover_in: string | null;
  carryover_out: string | null;
  wash_sale_adjustments_st: string | null;
  status: string;
  source: string;
  /** The running total with the same amount, if there is one. */
  splits?: string | null;
}
export interface WashSale {
  sold_account: string;
  sold_item: string;
  sale_date: string;
  loss: string;
  replacement_item: string;
  replacement_account: string;
  replacement_date: string;
  likelihood: string;
  effect: string;
  on_broker_1099: string;
  status: string;
}
export interface DontBuy {
  ticker: string;
  reason: string;
  loss_date: string;
  last_day: string;
  ended: boolean;
}
export interface TaxRow {
  line: string;
  status: string;
  federal: string | null;
  california: string | null;
}
export interface OpenItem {
  id: string;
  topic: string;
  status: string;
  detail: string;
  settled_by: string;
  settled: boolean;
}
export interface KeyDate {
  date: string;
  what: string;
  detail: string;
  past: boolean;
}
export interface TaxYear {
  year: number;
  summary: TaxSection & { totals: EstimateRow[]; tax: TaxRow[] };
  gains: TaxSection & { rows: GainsRow[]; filed: GainsRow[] };
  lines: TaxSection & { rows: EstimateRow[] };
  wash_sales: TaxSection & { rows: WashSale[] };
  dont_buy: TaxSection & { rows: DontBuy[] };
  tax: TaxSection & { rows: TaxRow[] };
  open_items: TaxSection & { rows: OpenItem[] };
  key_dates: TaxSection & { rows: KeyDate[] };
}
export interface Taxes extends Omit<TabBase, "as_of"> {
  as_of: string | null;
  /** Why there are no figures at all, such as a vault that cannot be opened. */
  problem: string | null;
  open_year: number;
  years: TaxYear[];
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
  projection: Projection;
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
