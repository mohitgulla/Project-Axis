import type { ReactNode } from "react";

import { CappedList } from "../components/CappedList";
import { Card } from "../components/Card";
import { ChangePill } from "../components/ChangePill";
import { DetailPanel } from "../components/DetailPanel";
import { DivergingBars } from "../components/DivergingBars";
import { EmptyState } from "../components/EmptyState";
import { FilterBar } from "../components/FilterBar";
import { InfoTip } from "../components/InfoTip";
import { RangeControl } from "../components/RangeControl";
import { Section } from "../components/Section";
import { SegmentedControl } from "../components/SegmentedControl";
import { Sparkline } from "../components/Sparkline";
import { StackedBars } from "../components/StackedBars";
import { Tile, TileRow } from "../components/Tile";
import { formatNumber } from "../lib/format";

const UP = [4, 5, 4, 6, 7, 6, 8, 9];
const DOWN = [9, 8, 8, 6, 7, 5, 4, 4];
const STACK = ["Q1", "Q2", "Q3", "Q4"].map((label, i) => ({ label, a: [30, 45, -20, 60][i]!, b: [20, -15, 40, 25][i]! }));

function Story({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div data-story={name} className="min-w-0">
      <div className="axis-micro-header mb-2">{name}</div>
      {children}
    </div>
  );
}

/** `/components`: the shared parts no tab uses yet, with made-up values, for the tab cards. */
export function ComponentsPage() {
  return (
    <div className="grid gap-6 desktop:grid-cols-2 desktop:gap-10">
      <Story name="InfoTip and ChangePill">
        <Card
          title="Change"
          headerExtra={
            <InfoTip label="About change" formula="end / start - 1">
              The arrow gives the direction. The colour says whether it is good.
            </InfoTip>
          }
        >
          <div className="flex flex-wrap gap-2">
            <ChangePill value={0.12} metric="gain" />
            <ChangePill value={-0.05} metric="gain" />
            <ChangePill value={0.03} metric="tax" />
            <ChangePill value={4} metric="count" format={(n) => formatNumber(n)} />
          </div>
        </Card>
      </Story>
      <Story name="SegmentedControl and RangeControl">
        <Card
          title="Ranges"
          headerExtra={<SegmentedControl size="sm" label="Year" options={[{ value: "2029" }, { value: "2030" }]} fallback="2030" />}
        >
          <RangeControl />
        </Card>
      </Story>
      <Story name="CappedList">
        <Card title="Long List">
          <CappedList testid="capped">
            {Array.from({ length: 11 }, (_, i) => (
              <li key={i} className="border-b border-line py-2 text-caption last:border-b-0">
                Sample row {i + 1}
              </li>
            ))}
          </CappedList>
        </Card>
      </Story>
      <Story name="Section and FilterBar">
        <Card>
          <Section title="Filters">
            <FilterBar
              defs={[
                {
                  key: "status",
                  label: "Status",
                  type: "chips",
                  options: [
                    { value: "open", label: "Open" },
                    { value: "closed", label: "Closed" },
                  ],
                },
              ]}
            />
          </Section>
        </Card>
      </Story>
      <Story name="Tile and Sparkline">
        <Card title="Tiles">
          <TileRow>
            {[UP, DOWN, UP, DOWN, UP].map((values, i) => (
              <Tile key={i} title={`Sample ${i + 1}`} name="Example Company" values={values} change={values === UP ? 0.02 : -0.03} />
            ))}
          </TileRow>
          <div className="mt-3">
            <Sparkline values={UP} />
          </div>
        </Card>
      </Story>
      <Story name="StackedBars">
        <Card title="Stacked Bars">
          <StackedBars
            data={STACK}
            series={[
              { key: "a", label: "Sample A", color: "var(--series-1)" },
              { key: "b", label: "Sample B", color: "var(--series-4)" },
            ]}
          />
        </Card>
      </Story>
      <Story name="DivergingBars">
        <Card title="Gains by Quarter">
          <DivergingBars data={STACK.map((s) => ({ label: s.label, v: s.a }))} nowLabel="Q4" />
        </Card>
      </Story>
      <Story name="EmptyState">
        <Card>
          <EmptyState caption="Nothing here yet." />
        </Card>
      </Story>
      <Story name="DetailPanel">
        <DetailPanel inline title="Sample Detail" onClose={() => undefined}>
          <p className="text-secondary">A side panel on desktop. A full page with a back button on a phone.</p>
        </DetailPanel>
      </Story>
    </div>
  );
}
