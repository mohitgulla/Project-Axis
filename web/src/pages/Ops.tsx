import { Card } from "../components/Card";
import { Freshness } from "../components/Freshness";
import { KeyValueList } from "../components/KeyValueList";
import { SettingsPanel } from "../components/SettingsPanel";
import { AccountName, TabView } from "../components/TabView";

export function OpsPage() {
  return (
    <TabView tab="ops">
      {(d, freshness) => (
        <>
          <Card title="Data Health" freshness={freshness}>
            <KeyValueList
              items={d.sources.map((s) => ({
                label: s.name,
                value: <Freshness at={s.at} cadenceS={s.cadence_s} label={s.name} />,
              }))}
            />
          </Card>
          <Card title="Tracked Accounts" freshness={freshness}>
            <KeyValueList items={d.accounts.map((a) => ({ label: <AccountName {...a} />, sub: a.use, value: "" }))} />
          </Card>
          <Card title="Settings" subtitle="Saved in this browser only">
            <SettingsPanel />
          </Card>
        </>
      )}
    </TabView>
  );
}
