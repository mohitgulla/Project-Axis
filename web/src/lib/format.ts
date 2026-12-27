/**
 * Number and time formatting: docs/TOWER_DESIGN.md §3. Pure functions, unit-tested in
 * format.test.ts; every rule in §3 has a test. Components never format numbers inline.
 */

export const ET_ZONE = "America/New_York";

// ---------------------------------------------------------------------------
// Money
// ---------------------------------------------------------------------------

/** What a money value is: decides cents vs whole dollars. */
export type MoneyKind = "price" | "gain" | "balance" | "estimate";

const CENTS_KINDS: ReadonlySet<MoneyKind> = new Set(["price", "gain"]);

export interface MoneyParts {
  /** "-" for negative values, "+" only when an explicit sign was requested, else "". */
  sign: "" | "-" | "+";
  /** Rendered smaller and raised by <Money> (.axis-money-glyph). */
  glyph: "$";
  /** Digits with thousands commas, e.g. "7,260.02". */
  number: string;
}

/** Cents on prices and gains; whole dollars on balances and estimates. */
export function moneyDecimals(kind: MoneyKind): 0 | 2 {
  return CENTS_KINDS.has(kind) ? 2 : 0;
}

function groupDigits(abs: number, decimals: number): string {
  return abs.toLocaleString("en-US", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
    useGrouping: true,
  });
}

/** Round half away from zero at *decimals* (avoids "-0.00" and float drift). */
function roundTo(value: number, decimals: number): number {
  const f = 10 ** decimals;
  return (Math.sign(value) * Math.round(Math.abs(value) * f + Number.EPSILON)) / f;
}

export function moneyParts(
  value: number,
  kind: MoneyKind = "gain",
  opts: { explicitSign?: boolean } = {},
): MoneyParts {
  const decimals = moneyDecimals(kind);
  const rounded = roundTo(value, decimals);
  const sign: MoneyParts["sign"] =
    rounded < 0 ? "-" : opts.explicitSign && rounded > 0 ? "+" : "";
  return { sign, glyph: "$", number: groupDigits(Math.abs(rounded), decimals) };
}

/** Plain-text money: `-$7,260.02` (leading minus, never parentheses). */
export function formatMoney(
  value: number,
  kind: MoneyKind = "gain",
  opts: { explicitSign?: boolean } = {},
): string {
  const p = moneyParts(value, kind, opts);
  return `${p.sign}${p.glyph}${p.number}`;
}

/** Axis ticks: `$71K`, `-$9K`, `$1.2M`, `$950`. One decimal at most, trailing .0 dropped. */
export function formatAxisMoney(value: number): string {
  const abs = Math.abs(value);
  const sign = value < 0 && abs >= 0.5 ? "-" : "";
  const compact = (n: number, suffix: string) => {
    const digits = n >= 10 ? 0 : 1;
    const text = roundTo(n, digits).toFixed(digits).replace(/\.0$/, "");
    return `${text}${suffix}`;
  };
  let body: string;
  if (abs >= 1e9) body = compact(abs / 1e9, "B");
  else if (abs >= 1e6) body = compact(abs / 1e6, "M");
  else if (abs >= 1e3) body = compact(abs / 1e3, "K");
  else body = String(Math.round(abs));
  // 999_950 rounds to "1000K": promote to the next unit.
  if (body === "1000K") body = "1M";
  if (body === "1000M") body = "1B";
  return `${sign}$${body}`;
}

// ---------------------------------------------------------------------------
// Percent
// ---------------------------------------------------------------------------

/**
 * Percent from a **fraction** (0.0125 -> "1.25%"): 2 decimals below 100 %, 1 decimal at
 * or above (`148.1%`). Sign only when *explicitSign* or negative.
 */
export function formatPercent(fraction: number, opts: { explicitSign?: boolean } = {}): string {
  const pct = fraction * 100;
  const abs = Math.abs(pct);
  let decimals = abs >= 100 ? 1 : 2;
  let rounded = roundTo(abs, decimals);
  if (decimals === 2 && rounded >= 100) {
    decimals = 1;
    rounded = roundTo(abs, 1);
  }
  const text = rounded.toFixed(decimals);
  const negative = pct < 0 && rounded > 0;
  const sign = negative ? "-" : opts.explicitSign && rounded > 0 ? "+" : "";
  return `${sign}${text}%`;
}

// ---------------------------------------------------------------------------
// Change pill: glyph + unsigned value; colour = favourability (§3 rule table)
// ---------------------------------------------------------------------------

/** Higher is better (green up), lower is better (red up), or neutral (no colour). */
export type Polarity = "up_good" | "up_bad" | "neutral";

/** §3 rule table, by metric name. Unlisted metrics must pass a Polarity explicitly. */
export const METRIC_POLARITY = {
  gain: "up_good",
  balance: "up_good",
  points: "up_good",
  tax: "up_bad",
  cost: "up_bad",
  debt: "up_bad",
  count: "neutral",
} as const satisfies Record<string, Polarity>;

export type Metric = keyof typeof METRIC_POLARITY;
export type Tone = "pos" | "neg" | "neutral";
export type Direction = "up" | "down" | "flat";

export interface ChangeView {
  direction: Direction;
  /** "↗" up, "↘" down, "" flat. */
  glyph: "↗" | "↘" | "";
  /** Unsigned value text: the glyph carries direction (§3 "no sign"). */
  text: string;
  tone: Tone;
}

export function polarityOf(metric: Metric | Polarity): Polarity {
  return metric in METRIC_POLARITY ? METRIC_POLARITY[metric as Metric] : (metric as Polarity);
}

export function toneFor(direction: Direction, polarity: Polarity): Tone {
  if (direction === "flat" || polarity === "neutral") return "neutral";
  const good = (direction === "up") === (polarity === "up_good");
  return good ? "pos" : "neg";
}

/**
 * A change pill. *value* is the signed change; *format* renders its absolute value
 * (percent from a fraction by default). `changePill(1.481, "gain")` -> ↗ 148.1% green.
 */
export function changePill(
  value: number,
  metric: Metric | Polarity,
  format: (abs: number) => string = (abs) => formatPercent(abs),
): ChangeView {
  const text = format(Math.abs(value));
  const zeroText = format(0);
  const direction: Direction = value === 0 || text === zeroText ? "flat" : value > 0 ? "up" : "down";
  const glyph = direction === "up" ? "↗" : direction === "down" ? "↘" : "";
  return { direction, glyph, text, tone: toneFor(direction, polarityOf(metric)) };
}

/** Detail-panel total return: explicit sign, parenthesised percent, neutral colour. */
export function formatTotalReturn(amount: number, fraction: number): string {
  return `${formatMoney(amount, "gain", { explicitSign: true })} (${formatPercent(fraction, {
    explicitSign: true,
  })})`;
}

// ---------------------------------------------------------------------------
// Times (always ET) and ages
// ---------------------------------------------------------------------------

const ET_PARTS = new Intl.DateTimeFormat("en-US", {
  timeZone: ET_ZONE,
  weekday: "short",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

function toDate(t: Date | string | number): Date {
  return t instanceof Date ? t : new Date(t);
}

/** `Mon 09-28 15:35` in ET, whatever the browser's zone. */
export function formatEt(t: Date | string | number): string {
  const d = toDate(t);
  if (Number.isNaN(d.getTime())) return "—";
  const parts = Object.fromEntries(ET_PARTS.formatToParts(d).map((p) => [p.type, p.value]));
  return `${parts.weekday} ${parts.month}-${parts.day} ${parts.hour}:${parts.minute}`;
}

/** A date without a time, `2026-12-25`. */
export const PLAIN_DATE = /^\d{4}-\d{2}-\d{2}$/;
const DAY_PARTS = { year: "numeric", month: "short", day: "numeric" } as const;
const ET_DAY = new Intl.DateTimeFormat("en-US", { ...DAY_PARTS, timeZone: ET_ZONE });
const PLAIN_DAY = new Intl.DateTimeFormat("en-US", { ...DAY_PARTS, timeZone: "UTC" });

/** `Dec 25, 2026`. A plain date (`2026-12-25`) stays that day; a time becomes its day in ET. */
export function formatDay(t: string): string {
  const d = new Date(t);
  if (Number.isNaN(d.getTime())) return "—";
  return (PLAIN_DATE.test(t) ? PLAIN_DAY : ET_DAY).format(d);
}

/** `just now`, `4m ago`, `2h ago`, `3d ago` (floor; future times read `just now`). */
export function formatAge(t: Date | string | number, now: Date | number = Date.now()): string {
  const secs = ageSeconds(t, now);
  if (secs === null) return "—";
  if (secs < 60) return "just now";
  const mins = Math.floor(secs / 60);
  if (mins < 60) return `${mins}m ago`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours}h ago`;
  return `${Math.floor(hours / 24)}d ago`;
}

export function ageSeconds(t: Date | string | number, now: Date | number = Date.now()): number | null {
  const d = toDate(t);
  if (Number.isNaN(d.getTime())) return null;
  const ref = typeof now === "number" ? now : now.getTime();
  return Math.max(0, (ref - d.getTime()) / 1000);
}

/** Stale when the age exceeds 3x the producing job's cadence (§3; cadence from the API). */
export const STALE_FACTOR = 3;

export function isStale(
  t: Date | string | number | null | undefined,
  cadenceSeconds: number,
  now: Date | number = Date.now(),
): boolean {
  if (t === null || t === undefined) return true;
  const secs = ageSeconds(t, now);
  return secs === null || secs > STALE_FACTOR * cadenceSeconds;
}

/** `as of Mon 09-28 15:35 · 4m ago`, or `stale · as of …` past the threshold. */
export function formatAsOf(
  t: Date | string | number,
  now: Date | number = Date.now(),
  cadenceSeconds?: number,
): string {
  const base = `as of ${formatEt(t)} · ${formatAge(t, now)}`;
  return cadenceSeconds !== undefined && isStale(t, cadenceSeconds, now) ? `stale · ${base}` : base;
}

/** A length of time in its largest whole unit: `15m`, `3h`, `3d`. */
export function formatDuration(seconds: number): string {
  if (seconds >= 86_400) return `${Math.round(seconds / 86_400)}d`;
  if (seconds >= 3_600) return `${Math.round(seconds / 3_600)}h`;
  return `${Math.round(seconds / 60)}m`;
}

/** One source time behind a widget: when it was produced, by what, and how often it runs. */
export interface FreshnessSource {
  at: Date | string | number | null | undefined;
  /** Producing job's cadence (s, from the API); stale = 3x. Omitted: never stale. */
  cadenceS?: number;
  /** What produced the time, e.g. `broker sync`, `loaded`. */
  label?: string;
}

export interface FreshnessView {
  state: "none" | "fresh" | "stale";
  /** Header-line text after the dot: `3m ago`, `stale · 1d ago`, `no data`. */
  compact: string;
  /** Tooltip text: `as of Fri 10-02 15:59 ET · broker sync · stale after 3d`. */
  full: string;
}

const ISO_DAY = new Intl.DateTimeFormat("sv-SE", { timeZone: ET_ZONE }); // 2026-12-25

/** Whole days from a plain date (`2026-12-25`) to today in New York, never below 0. */
function daysSince(day: string, now: Date | number): number {
  return Math.max(0, Math.round((Date.parse(ISO_DAY.format(now)) - Date.parse(day)) / 86_400_000));
}

/**
 * The header freshness badge: compact age plus a full tooltip line. A source that has only a
 * date counts in whole days: `today`, `2d ago`.
 */
export function freshnessView(
  src: FreshnessSource,
  now: Date | number = Date.now(),
  opts: { stale?: boolean } = {},
): FreshnessView {
  const { at, cadenceS, label } = src;
  if (at === null || at === undefined || ageSeconds(at, now) === null) {
    return { state: "none", compact: "no data", full: label ? `${label}: no data yet` : "no data yet" };
  }
  const days = typeof at === "string" && PLAIN_DATE.test(at) ? daysSince(at, now) : null;
  const old = days === null ? isStale(at, cadenceS ?? Infinity, now) : days * 86_400 > STALE_FACTOR * (cadenceS ?? Infinity);
  const stale = Boolean(opts.stale) || old;
  const age = days === null ? formatAge(at, now) : days ? `${days}d ago` : "today";
  const parts = [days === null ? `as of ${formatEt(at)} ET` : `as of ${formatDay(String(at))}`];
  if (label) parts.push(label);
  if (cadenceS !== undefined) parts.push(`stale after ${formatDuration(STALE_FACTOR * cadenceS)}`);
  return { state: stale ? "stale" : "fresh", compact: stale ? `stale · ${age}` : age, full: parts.join(" · ") };
}

/**
 * A widget mixing two sources badges the **older** one.
 * Sources with no time are skipped; null when none has one.
 */
export function olderSource(sources: readonly FreshnessSource[]): FreshnessSource | null {
  let best: FreshnessSource | null = null;
  let bestMs = Infinity;
  for (const s of sources) {
    if (s.at === null || s.at === undefined) continue;
    const ms = toDate(s.at).getTime();
    if (Number.isNaN(ms)) continue;
    if (ms < bestMs) {
      best = s;
      bestMs = ms;
    }
  }
  return best;
}

// ---------------------------------------------------------------------------
// Widget titles (Title Case)
// ---------------------------------------------------------------------------

/** Words that stay lower case inside a title (never first or last). */
export const TITLE_SMALL_WORDS: ReadonlySet<string> = new Set([
  "a", "an", "and", "as", "at", "by", "for", "from", "in", "of", "on", "or", "per", "the", "to", "via", "vs",
]);

function capWord(w: string, forceCap: boolean): string {
  // Acronyms and mixed case stay as written: IRA, ET, Q1.
  if (/[A-Z]/.test(w.slice(1)) || /\d/.test(w) || !/^[a-z]/i.test(w)) return w;
  const lower = w.toLowerCase();
  if (!forceCap && TITLE_SMALL_WORDS.has(lower)) return lower;
  return w.charAt(0).toUpperCase() + w.slice(1);
}

/**
 * Title Case for widget titles: `Actual vs target` -> `Actual vs Target`, `Win / loss` ->
 * `Win / Loss`, `Auto-approve` -> `Auto-Approve`. Small words stay lower case except first and
 * last; acronyms (IRA, ET) and tokens with digits are kept as written.
 */
export function titleCase(s: string): string {
  const tokens = s.split(/(\s+)/);
  const words = tokens.map((t, i) => ({ t, i })).filter(({ t }) => /[A-Za-z0-9]/.test(t));
  const first = words[0]?.i;
  const last = words[words.length - 1]?.i;
  return tokens
    .map((t, i) => {
      if (!/[A-Za-z]/.test(t)) return t;
      const edge = i === first || i === last;
      return t
        .split("-")
        .map((part, j) => capWord(part, edge || j > 0))
        .join("-");
    })
    .join("");
}

export function isTitleCase(s: string): boolean {
  return titleCase(s) === s;
}

// ---------------------------------------------------------------------------
// Plain numbers
// ---------------------------------------------------------------------------

/** Neutral quantities (counts, points): commas, up to *decimals* places. */
export function formatNumber(value: number, decimals = 0): string {
  return roundTo(value, decimals).toLocaleString("en-US", {
    minimumFractionDigits: 0,
    maximumFractionDigits: decimals,
  });
}
