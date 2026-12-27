import type { ReactNode } from "react";
import { useSearchParams } from "react-router-dom";

import { CappedList } from "../components/CappedList";
import { Card } from "../components/Card";
import { ChangePill } from "../components/ChangePill";
import { EmptyState } from "../components/EmptyState";
import type { FreshnessProp } from "../components/Freshness";
import { Money } from "../components/Money";
import { ProportionBar } from "../components/ProportionBar";
import { parseRange, RangeControl } from "../components/RangeControl";
import { StatCard } from "../components/StatCard";
import { AccountName, TabView } from "../components/TabView";
import { Small, Tag } from "../components/Text";
import { TrendChart } from "../components/TrendChart";
import type { NetWorth, NetWorthAccount, NetWorthRange } from "../lib/api";
import { formatDay, formatNumber, titleCase } from "../lib/format";
import { PROJECTION } from "../lib/nav";

const COLORS = ["var(--series-4)", "var(--accent-bar)", "var(--series-1)", "var(--series-2)"];
const ROW = "flex items-baseline justify-between gap-4 border-b border-line py-2 last:border-b-0";

const Balance = ({ value }: { value: string }) => <Money value={Number(value)} kind="balance" />;
/** With cents, where a small difference matters. */
const Exact = ({ value }: { value: string }) => <Money value={Number(value)} kind="price" />;

const Warning = ({ children }: { children: ReactNode }) => (
  <p className="text-caption text-warn [overflow-wrap:anywhere]" data-testid="warning">
    {children}
  </p>
);

/** Do Copilot's accounts add up to its own net worth for the day? */
function CheckNote({ d }: { d: NetWorth }) {
  if (!d.check || !d.as_of) return null;
  const { matches, accounts, copilot, difference } = d.check;
  const day = formatDay(d.as_of);
  if (matches) return <Small>Copilot&apos;s accounts add up to its own net worth for {day}.</Small>;
  if (copilot === null || difference === null) {
    return <Warning>Copilot gives no net worth for {day}, so its accounts could not be checked against it.</Warning>;
  }
  return (
    <Warning>
      Does not add up. Copilot&apos;s accounts come to <Exact value={accounts} />, but its own net worth for {day} is{" "}
      <Exact value={copilot} />: a difference of <Exact value={difference} />. The total and groups use the accounts. The chart
      and change use Copilot&apos;s net worth.
    </Warning>
  );
}

function Change({ range, asOf }: { range: NetWorthRange; asOf: string | null }) {
  const change = Number(range.change);
  return (
    <span data-testid="net-worth-change">
      {change === 0 ? (
        "No change"
      ) : (
        <>
          {change < 0 ? "Down" : "Up"} <Money value={Math.abs(change)} kind="balance" />
        </>
      )}{" "}
      from <Balance value={range.start_value} /> on {formatDay(range.start)}
      {range.end !== asOf && `, up to ${formatDay(range.end)}`}
    </span>
  );
}

/** The range picked in the total card. It drives every card on the page. */
function useRange(d: NetWorth) {
  const [params] = useSearchParams();
  const name = parseRange(params.get("range"));
  return d.ranges.find((r) => r.name === name);
}

function TotalCard({ d, total, freshness }: { d: NetWorth; total: string; freshness: FreshnessProp }) {
  const range = useRange(d);
  return (
    <StatCard
      title="Net Worth"
      testid="net-worth-total"
      action={PROJECTION}
      freshness={freshness}
      value={<Balance value={total} />}
      change={range?.share && <ChangePill value={Number(range.share)} metric="balance" />}
      comparison={range && <Change range={range} asOf={d.as_of} />}
    >
      <RangeControl />
      {range && (
        <div className="mt-3">
          <TrendChart
            data={d.history
              .filter((p) => p.day >= range.start)
              .map((p) => ({ t: p.day, v: p.value === null ? null : Number(p.value) }))}
            reference={Number(range.start_value)}
          />
        </div>
      )}
      <div className="mt-3 flex flex-col gap-1" data-testid="notes">
        <CheckNote d={d} />
        {d.manual_problem && (
          <Warning>{d.manual_problem}. The total and chart leave out the accounts Copilot does not cover.</Warning>
        )}
        {d.manual_total !== null && (
          <Small>
            The total and every day of the chart include the same <Balance value={d.manual_total} /> for accounts Copilot does
            not cover. This is an estimate.
          </Small>
        )}
        {d.days_without_figure > 0 && (
          <Small>
            Copilot has no figure for {formatNumber(d.days_without_figure)}{" "}
            {d.days_without_figure === 1 ? "day" : "days"} since Jan 1, 2025. The chart leaves a gap there.
          </Small>
        )}
        <Small>Values are before tax.</Small>
      </div>
    </StatCard>
  );
}

function MoveRow({ label, value, children }: { label: ReactNode; value: string; children?: ReactNode }) {
  return (
    <li className={ROW}>
      <span className="min-w-0">
        {label}
        {children && <Small>{children}</Small>}
      </span>
      <span className="shrink-0 font-semibold">
        <Exact value={value} />
      </span>
    </li>
  );
}

/** With cents, so the lines visibly add up to the change. */
function MovesCard({ d, freshness }: { d: NetWorth; freshness: FreshnessProp }) {
  const range = useRange(d);
  const m = range?.moves;
  return (
    <Card
      title="What Moved Net Worth"
      testid="net-worth-moves"
      className="desktop:col-span-2"
      freshness={freshness}
      subtitle={range && `${formatDay(range.start)} to ${formatDay(range.end)}`}
    >
      {!range || !m ? (
        <EmptyState caption={d.moves_problem ?? "Copilot gives no net worth history to compare."} />
      ) : (
        <>
          <ul>
            <MoveRow label="Money added" value={m.added}>
              Income <Exact value={m.income} />, spending <Exact value={m.spending} />
            </MoveRow>
            {m.vested !== null && (
              <MoveRow label="Vested employer shares" value={m.vested}>
                Shares kept, at the price on the vest date
              </MoveRow>
            )}
            {m.retirement !== null && (
              <MoveRow label="Retirement contributions" value={m.retirement}>
                Pre-tax 401k, from payslips
              </MoveRow>
            )}
            <MoveRow label={`Unclassified (${formatNumber(m.unclassified_count)})`} value={m.unclassified}>
              Transfers that may be a purchase, a refund or a payment to someone
            </MoveRow>
            <MoveRow
              label={
                <>
                  Market change and anything not explained <Tag>Estimate</Tag>
                </>
              }
              value={m.rest}
            />
            <MoveRow label={<span className="font-semibold">Change in net worth</span>} value={range.change} />
          </ul>
          <div className="mt-3 flex flex-col gap-1" data-testid="moves-notes">
            {m.notes.map((note) => (
              <Small key={note}>{note}</Small>
            ))}
          </div>
        </>
      )}
    </Card>
  );
}

function GroupsCard({ d, freshness }: { d: NetWorth; freshness: FreshnessProp }) {
  const owned = d.groups.filter((g) => !g.debt);
  const color = (name: string) => COLORS[owned.findIndex((g) => g.name === name)] ?? "var(--neg)";
  return (
    <Card title="Groups" testid="net-worth-groups" freshness={freshness}>
      <ProportionBar
        legend={false}
        segments={owned.map((g) => ({ label: g.name, value: Number(g.value), color: color(g.name) }))}
      />
      <ul className="mt-3">
        {d.groups.map((g) => (
          <li key={g.name} className={ROW}>
            <span className="flex items-center gap-2 text-secondary">
              <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: color(g.name) }} />
              {titleCase(g.name)}
            </span>
            <span className="font-semibold">
              <Balance value={g.value} />
            </span>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function AccountRow({ a }: { a: NetWorthAccount }) {
  const own = a.manual;
  return (
    <li className={ROW}>
      <span className="min-w-0 [overflow-wrap:anywhere]">
        {a.last4 ? <AccountName {...a} /> : a.name} {own && <Tag>Estimate</Tag>}
        {a.by_hand && <Small>Updated by hand in Copilot, which gives no date for it</Small>}
        {own && (
          <Small>
            {own.currency} {formatNumber(Number(own.amount), 2)} on {formatDay(own.as_of)}, at the {own.rate_source} rate of{" "}
            {formatDay(own.rate_date)}
          </Small>
        )}
      </span>
      <span className="shrink-0 font-semibold">
        <Balance value={a.value} />
      </span>
    </li>
  );
}

function AccountsCard({ d, freshness }: { d: NetWorth; freshness?: FreshnessProp }) {
  return (
    <Card title="Accounts" testid="net-worth-accounts" className="desktop:col-span-2" freshness={freshness}>
      <div className="grid gap-x-10 gap-y-5 desktop:grid-cols-2">
        {d.groups
          .filter((g) => g.accounts.length > 0)
          .map((g) => (
            <div key={g.name} className="min-w-0" data-testid={`accounts-${g.name.replace(/ /g, "-")}`}>
              <h3 className="axis-micro-header">{titleCase(g.name)}</h3>
              <CappedList noun="accounts">
                {g.accounts.map((a, i) => (
                  <AccountRow key={i} a={a} />
                ))}
              </CappedList>
            </div>
          ))}
      </div>
      {d.as_of && (
        <p className="mt-3 text-micro text-muted" data-testid="sources">
          Copilot Money, balances of {formatDay(d.as_of)}. Accounts it does not cover show their own dates.
        </p>
      )}
    </Card>
  );
}

export function NetWorthPage() {
  return (
    <TabView tab="net-worth">
      {(d, freshness) => {
        const dated = { ...freshness, label: "Copilot Money" };
        return (
          <>
            {d.total === null ? (
              <Card title="Net Worth" testid="net-worth-problem" className="desktop:col-span-2">
                <EmptyState caption={d.problem ?? d.copilot_problem} />
                {d.manual_problem && <Warning>{d.manual_problem}</Warning>}
              </Card>
            ) : (
              <>
                <TotalCard d={d} total={d.total} freshness={dated} />
                <GroupsCard d={d} freshness={dated} />
                <MovesCard d={d} freshness={dated} />
              </>
            )}
            {d.groups.some((g) => g.accounts.length > 0) && (
              <AccountsCard d={d} freshness={d.as_of ? dated : undefined} />
            )}
          </>
        );
      }}
    </TabView>
  );
}
