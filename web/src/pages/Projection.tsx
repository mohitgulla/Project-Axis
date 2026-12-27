import type { ReactNode } from "react";
import { useSearchParams } from "react-router-dom";

import { Card } from "../components/Card";
import { EmptyState } from "../components/EmptyState";
import type { FreshnessProp } from "../components/Freshness";
import { Money } from "../components/Money";
import { SegmentedControl } from "../components/SegmentedControl";
import { StatCard } from "../components/StatCard";
import { TabView } from "../components/TabView";
import { Small, Tag } from "../components/Text";
import { TrendChart } from "../components/TrendChart";
import type { CaseName, Projection, ProjectionLines } from "../lib/api";
import { formatDay } from "../lib/format";

const CASES: ReadonlyArray<{ key: CaseName; label: string; color: string }> = [
  { key: "low", label: "Low", color: "var(--series-2)" },
  { key: "middle", label: "Middle", color: "var(--accent-bar)" },
  { key: "high", label: "High", color: "var(--series-1)" },
];
const LINES: ReadonlyArray<{ key: keyof ProjectionLines; label: string }> = [
  { key: "start", label: "Starting balances" },
  { key: "growth", label: "Growth" },
  { key: "pay", label: "Take-home pay" },
  { key: "spending", label: "Spending" },
  { key: "contributions", label: "401k" },
  { key: "vests", label: "Vested shares" },
  { key: "taxes", label: "Tax due" },
  { key: "total", label: "Net worth" },
];
const ASSUMPTIONS: Record<string, string> = {
  stock_growth: "Investments and retirement",
  employer_stock_growth: "Employer stock",
  cash_growth: "Cash",
  salary_growth: "Take-home pay",
  spending_growth: "Spending",
};
const NET_WORTH = { label: "Net Worth", to: "/" };

const Amount = ({ value }: { value: string }) => <Money value={Number(value)} kind="estimate" />;
const Estimate = () => <Tag>Estimate</Tag>;

function CaseName({ name }: { name: CaseName }) {
  const c = CASES.find((x) => x.key === name)!;
  return (
    <span className="inline-flex items-center gap-2">
      <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: c.color }} aria-hidden="true" />
      {c.label}
    </span>
  );
}

function ResultCard({ d, freshness }: { d: Projection; freshness: FreshnessProp }) {
  const last = d.history[d.history.length - 1]!;
  return (
    <StatCard
      title="Projected Net Worth"
      testid="projection-result"
      freshness={freshness}
      headerExtra={<Estimate />}
      action={NET_WORTH}
      value={<Amount value={last.middle} />}
      comparison={
        <>
          Middle case on {formatDay(d.end)}. Low <Amount value={last.low} />, high <Amount value={last.high} />.
        </>
      }
    >
      <TrendChart
        name="Middle"
        color="var(--accent-bar)"
        kind="estimate"
        data={d.history.map((p) => ({ t: p.day, v: Number(p.middle), low: Number(p.low), high: Number(p.high) }))}
        overlays={CASES.filter((c) => c.key !== "middle")}
      />
      <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-caption text-secondary">
        {CASES.map((c) => (
          <CaseName key={c.key} name={c.key} />
        ))}
      </div>
      <div className="mt-3">
        <Small>
          Starts from the balances of {d.as_of && formatDay(d.as_of)}. This is what happens if the assumptions below hold, not a
          forecast.
        </Small>
      </div>
    </StatCard>
  );
}

function GoalCard({ d }: { d: Projection }) {
  return (
    <Card title="Goal" testid="projection-goal" headerExtra={<Estimate />}>
      {d.goal_problem && <EmptyState caption={d.goal_problem} />}
      {d.goals.map((g, i) => (
        <div key={i}>
          <p>
            <span className="font-semibold">
              <Amount value={g.amount} />
            </span>{" "}
            by {formatDay(g.by)}
          </p>
          <ul className="mt-2">
            {g.cases.map((c) => (
              <li key={c.case} className="flex items-baseline justify-between gap-4 border-b border-line py-2 last:border-b-0">
                <span className="min-w-0">
                  <CaseName name={c.case} />
                  <Small>
                    {c.gap === null ? (
                      "Reaches it"
                    ) : (
                      <>
                        Short by <Amount value={c.gap} />
                      </>
                    )}
                  </Small>
                </span>
                <span className="shrink-0 font-semibold">
                  <Amount value={c.value} />
                </span>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </Card>
  );
}

/** A label and one column per case. Narrow enough for a phone. */
function CaseTable({ children }: { children: ReactNode }) {
  return (
    <table className="w-full border-collapse text-caption tabular-nums">
      <thead>
        <tr>
          <th className="py-2 text-left font-semibold text-muted">
            <span className="sr-only">Line</span>
          </th>
          {CASES.map((c) => (
            <th key={c.key} scope="col" className="py-2 pl-2 text-right font-semibold text-muted">
              {c.label}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>{children}</tbody>
    </table>
  );
}

function LinesCard({ d }: { d: Projection }) {
  const [params] = useSearchParams();
  const years = d.years.map((y) => y.day.slice(0, 4));
  const lastYear = years[years.length - 1]!;
  const picked = d.years.find((y) => y.day.startsWith(params.get("through") ?? lastYear)) ?? d.years[years.length - 1]!;
  // A line that is zero in every case, such as shares the vault does not list, is left out.
  const lines = LINES.filter((l) => l.key === "total" || CASES.some((c) => Number(picked[c.key][l.key]) !== 0));
  const sold = CASES.filter((c) => Number(picked[c.key].sold) > 0);
  return (
    <Card
      title="How Each Case Adds Up"
      testid="projection-lines"
      className="desktop:col-span-2"
      headerExtra={<Estimate />}
      subtitle={`${d.as_of && formatDay(d.as_of)} to ${formatDay(picked.day)}`}
    >
      <SegmentedControl
        param="through"
        fallback={lastYear}
        options={years.map((value) => ({ value, label: `Through ${value}` }))}
        label="Last year counted"
      />
      <div className="mt-2">
        <CaseTable>
          {lines.map((l) => (
            <tr key={l.key} className={`border-t border-line ${l.key === "total" ? "font-semibold" : ""}`}>
              <th scope="row" className="py-2 text-left font-[inherit] text-secondary">
                {l.label}
              </th>
              {CASES.map((c) => (
                <td key={c.key} className="py-2 pl-2 text-right">
                  <Amount value={picked[c.key][l.key]} />
                </td>
              ))}
            </tr>
          ))}
        </CaseTable>
      </div>
      {sold.length > 0 && (
        <div className="mt-3" data-testid="projection-sold">
          <Small>
            Cash runs out, so investments are sold:{" "}
            {sold.map((c, i) => (
              <span key={c.key}>
                {i > 0 && ", "}
                <Amount value={picked[c.key].sold} /> in the {c.key} case
              </span>
            ))}
            .
          </Small>
        </div>
      )}
    </Card>
  );
}

function AssumptionsCard({ d }: { d: Projection }) {
  return (
    <Card
      title="Assumptions"
      testid="projection-assumptions"
      headerExtra={<Estimate />}
      subtitle="Change a year, from projection_assumptions.csv"
    >
      <CaseTable>
        {d.assumptions.map((a) => [
          <tr key={a.name} className="border-t border-line">
            <th scope="row" className="pt-2 text-left font-semibold">
              {ASSUMPTIONS[a.name] ?? a.name}
            </th>
            {CASES.map((c) => (
              <td key={c.key} className="pl-2 pt-2 text-right font-semibold">
                {a[c.key]}%
              </td>
            ))}
          </tr>,
          <tr key={`${a.name} reason`}>
            <td colSpan={4} className="pb-2">
              <Small>{a.reason}</Small>
            </td>
          </tr>,
        ])}
      </CaseTable>
    </Card>
  );
}

function FiguresCard({ d }: { d: Projection }) {
  return (
    <Card title="Starting Figures" testid="projection-figures" headerExtra={<Estimate />}>
      <ul>
        {d.figures.map((f) => (
          <li key={f.name} className="flex items-baseline justify-between gap-4 border-b border-line py-2 last:border-b-0">
            <span className="min-w-0">
              {f.name}
              <Small>{f.detail}</Small>
            </span>
            <span className="shrink-0 font-semibold">
              <Amount value={f.value} />
            </span>
          </li>
        ))}
      </ul>
      <h3 className="axis-micro-header mt-4">Left Out of Every Case</h3>
      <ul className="mt-1 flex flex-col gap-1" data-testid="projection-left-out">
        {d.left_out.map((text) => (
          <li key={text}>
            <Small>{text}</Small>
          </li>
        ))}
      </ul>
    </Card>
  );
}

export function ProjectionPage() {
  return (
    <TabView tab="projection">
      {(d, freshness) =>
        d.problem !== null || d.history.length === 0 ? (
          <Card title="Projected Net Worth" testid="projection-problem" className="desktop:col-span-2" action={NET_WORTH}>
            <EmptyState caption={d.problem} />
          </Card>
        ) : (
          <>
            <ResultCard d={d} freshness={{ ...freshness, label: "starting balances" }} />
            <GoalCard d={d} />
            <LinesCard d={d} />
            <AssumptionsCard d={d} />
            <FiguresCard d={d} />
          </>
        )
      }
    </TabView>
  );
}
