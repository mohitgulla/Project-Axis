import { Card } from "../components/Card";
import { DivergingBars } from "../components/DivergingBars";
import { KeyValueList } from "../components/KeyValueList";
import { Money } from "../components/Money";
import { ProgressRow } from "../components/ProgressRow";
import { StatCard } from "../components/StatCard";
import { TabView } from "../components/TabView";
import { formatPercent } from "../lib/format";

const Estimate = () => (
  <span className="rounded-pill bg-control px-1.5 py-0.5 text-micro font-semibold text-secondary">Estimate</span>
);

export function TaxesPage() {
  return (
    <TabView tab="taxes">
      {(d, freshness) => (
        <>
          <StatCard
            title={`Tax for ${d.year}`}
            freshness={freshness}
            headerExtra={<Estimate />}
            value={<Money value={Number(d.owed)} kind="estimate" />}
            comparison={
              <>
                <Money value={Number(d.left)} kind="estimate" /> left to pay
              </>
            }
          >
            <ProgressRow
              label="Paid so far"
              value={<Money value={Number(d.paid)} kind="estimate" />}
              right={formatPercent(Number(d.paid_share))}
              fraction={Number(d.paid_share)}
            />
          </StatCard>
          <Card title="Capital Gains" freshness={freshness} headerExtra={<Estimate />}>
            <KeyValueList
              items={[
                { label: "Short term", value: <Money value={Number(d.short_term)} kind="gain" /> },
                { label: "Long term", value: <Money value={Number(d.long_term)} kind="gain" /> },
                { label: "Net", value: <Money value={Number(d.net)} kind="gain" /> },
              ]}
            />
          </Card>
          <Card title="Gains by Month" freshness={freshness} headerExtra={<Estimate />} className="desktop:col-span-2">
            <DivergingBars
              data={d.months.map((m) => ({ label: m.month, v: m.gain === null ? null : Number(m.gain) }))}
              nowLabel={d.current_month}
            />
          </Card>
        </>
      )}
    </TabView>
  );
}
