import type { ColumnDef } from "@tanstack/react-table";

import { Card } from "../components/Card";
import { ChangePill } from "../components/ChangePill";
import { DataTable } from "../components/DataTable";
import { Money } from "../components/Money";
import { ProgressRow } from "../components/ProgressRow";
import { StatCard } from "../components/StatCard";
import { TabView } from "../components/TabView";
import type { Holding } from "../lib/api";
import { formatPercent } from "../lib/format";

const COLUMNS: ColumnDef<Holding, unknown>[] = [
  { accessorKey: "name", header: "Name", cell: (c) => <span className="font-semibold text-title">{c.row.original.name}</span> },
  { accessorKey: "category", header: "Category" },
  { accessorKey: "last4", header: "Account", cell: (c) => `..${c.row.original.last4}` },
  { id: "value", accessorFn: (h) => Number(h.value), header: "Value", cell: (c) => <Money value={Number(c.getValue())} kind="balance" /> },
  {
    id: "gain",
    accessorFn: (h) => Number(h.gain),
    header: "Gain",
    cell: (c) => (
      <span className="inline-flex items-center gap-2">
        <Money value={Number(c.getValue())} kind="gain" />
        <ChangePill value={Number(c.row.original.gain_share)} metric="gain" />
      </span>
    ),
  },
];

export function InvestmentsPage() {
  return (
    <TabView tab="investments">
      {(d, freshness) => (
        <>
          <StatCard
            title="Investments"
            freshness={freshness}
            value={<Money value={Number(d.total)} kind="balance" />}
            change={<ChangePill value={Number(d.gain_share)} metric="gain" />}
            comparison={
              <>
                <Money value={Number(d.gain)} kind="gain" explicitSign /> since bought
              </>
            }
          />
          <Card title="By Category" freshness={freshness}>
            {d.categories.map((c) => (
              <ProgressRow
                key={c.name}
                label={c.name}
                value={<Money value={Number(c.value)} kind="balance" />}
                right={formatPercent(Number(c.share))}
                fraction={Number(c.share)}
              />
            ))}
          </Card>
          <Card title="Holdings" freshness={freshness} className="desktop:col-span-2">
            <DataTable
              data={d.holdings}
              columns={COLUMNS}
              columnPicker={false}
              getRowId={(h) => `${h.name}-${h.last4}`}
              cardRow={{
                primary: (h) => <span className="truncate">{h.name}</span>,
                secondary: (h) => (
                  <>
                    <span>{h.category}</span>
                    <span>..{h.last4}</span>
                  </>
                ),
                aside: (h) => (
                  <span className="flex flex-col items-end gap-1">
                    <Money value={Number(h.value)} kind="balance" className="font-semibold" />
                    <ChangePill value={Number(h.gain_share)} metric="gain" />
                  </span>
                ),
              }}
            />
          </Card>
        </>
      )}
    </TabView>
  );
}
