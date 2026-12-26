import { Card } from "../components/Card";
import { KeyValueList } from "../components/KeyValueList";
import { ProgressRow } from "../components/ProgressRow";
import { StatCard } from "../components/StatCard";
import { AccountName, TabView } from "../components/TabView";
import { formatNumber, formatPercent } from "../lib/format";

export function CreditCardsPage() {
  return (
    <TabView tab="credit-cards">
      {(d, freshness) => (
        <>
          <StatCard title="Points" freshness={freshness} value={formatNumber(d.points)} comparison="All programs together">
            {d.programs.map((p) => (
              <ProgressRow
                key={p.name}
                label={p.name}
                value={formatNumber(Number(p.value))}
                right={formatPercent(Number(p.share))}
                fraction={Number(p.share)}
              />
            ))}
          </StatCard>
          <Card title="Cards" freshness={freshness}>
            <KeyValueList
              items={d.cards.map((c) => ({
                label: <AccountName {...c} />,
                sub: c.program,
                value: formatNumber(c.points),
              }))}
            />
          </Card>
        </>
      )}
    </TabView>
  );
}
