import { Card } from "../components/Card";
import { ChangePill } from "../components/ChangePill";
import { KeyValueList } from "../components/KeyValueList";
import { Money } from "../components/Money";
import { ProportionBar } from "../components/ProportionBar";
import { StatCard } from "../components/StatCard";
import { AccountName, TabView } from "../components/TabView";
import { TrendChart } from "../components/TrendChart";

const COLORS = ["var(--accent-bar)", "var(--series-4)", "var(--series-1)"];

export function NetWorthPage() {
  return (
    <TabView tab="net-worth">
      {(d, freshness) => (
        <>
          <StatCard
            title="Net Worth"
            freshness={freshness}
            value={<Money value={Number(d.total)} kind="balance" />}
            change={<ChangePill value={Number(d.change)} metric="balance" />}
            comparison={
              <>
                vs <Money value={Number(d.start)} kind="balance" /> at the start of the year
              </>
            }
          >
            <TrendChart data={d.history.map((p) => ({ t: p.at, v: Number(p.value) }))} reference={Number(d.start)} />
          </StatCard>
          <Card title="Assets and Debts" freshness={freshness}>
            <ProportionBar
              segments={d.assets.map((a, i) => ({
                label: a.name,
                value: Number(a.value),
                color: COLORS[i % COLORS.length]!,
                display: <Money value={Number(a.value)} kind="balance" />,
              }))}
            />
            <div className="mt-4">
              <KeyValueList
                items={d.debts.map((x) => ({ label: x.name, value: <Money value={-Number(x.value)} kind="balance" /> }))}
              />
            </div>
          </Card>
          <Card title="Accounts" freshness={freshness}>
            <KeyValueList
              items={d.accounts.map((a) => ({
                label: <AccountName {...a} />,
                sub: a.kind,
                value: <Money value={Number(a.value)} kind="balance" />,
              }))}
            />
          </Card>
        </>
      )}
    </TabView>
  );
}
