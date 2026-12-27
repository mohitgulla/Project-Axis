import type { ReactNode } from "react";
import { useSearchParams } from "react-router-dom";

import { CappedList } from "../components/CappedList";
import { Card } from "../components/Card";
import { EmptyState } from "../components/EmptyState";
import { KeyValueList } from "../components/KeyValueList";
import { Money } from "../components/Money";
import { SegmentedControl } from "../components/SegmentedControl";
import { TabView } from "../components/TabView";
import type { EstimateRow, GainsRow, TaxRow, TaxSection, TaxYear } from "../lib/api";
import { formatDay, olderSource } from "../lib/format";

const Tag = ({ children }: { children: ReactNode }) => (
  <span className="whitespace-nowrap rounded-pill bg-control px-1.5 py-0.5 text-micro font-semibold text-secondary">
    {children}
  </span>
);

/** A figure from the vault in whole dollars, or a word when the file has none. */
const Amount = ({ value, none = "Missing" }: { value: string | null; none?: string }) =>
  value === null ? (
    <span className="font-normal text-muted">{none}</span>
  ) : (
    <Money value={Number(value)} kind="estimate" />
  );

const Small = ({ children }: { children: ReactNode }) => (
  <span className="axis-prose block text-caption text-secondary [overflow-wrap:anywhere]">{children}</span>
);

/** A card on one or more vault files: what is missing, then each file with the day it was saved. */
function SourceCard({
  title,
  section,
  cadenceS,
  empty,
  estimate = true,
  wide = false,
  testid,
  children,
}: {
  title: string;
  section: TaxSection;
  cadenceS: number;
  /** Nothing to show, because a file is missing or lists nothing. */
  empty: boolean;
  estimate?: boolean;
  wide?: boolean;
  testid: string;
  children: ReactNode;
}) {
  const oldest = olderSource(section.sources.map((s) => ({ at: s.saved })));
  const notes = [...section.waiting, ...section.missing];
  const quiet = !notes.length && !section.problems.length;
  return (
    <Card
      title={title}
      testid={testid}
      className={wide ? "desktop:col-span-2" : ""}
      freshness={oldest ? { ...oldest, cadenceS, label: "file saved" } : undefined}
      headerExtra={estimate && !empty && <Tag>Estimate</Tag>}
    >
      {empty ? quiet && <Small>None listed.</Small> : children}
      {!quiet && (
        <ul className={`flex flex-col gap-1 ${empty ? "" : "mt-3"}`} data-testid="notes">
          {section.problems.map((p) => (
            <li key={p} className="text-caption text-warn [overflow-wrap:anywhere]">
              {p}
            </li>
          ))}
          {notes.map((n) => (
            <li key={n}>
              <Small>{n}</Small>
            </li>
          ))}
        </ul>
      )}
      {section.sources.length > 0 && (
        <div className="mt-3 text-micro text-muted [overflow-wrap:anywhere]" data-testid="sources">
          {section.sources.map((s) => (
            <p key={s.file}>
              {s.file}, saved {formatDay(s.saved)}
            </p>
          ))}
        </div>
      )}
    </Card>
  );
}

const ROW = "border-b border-line py-2 last:border-b-0";
const SPLIT = "flex items-baseline justify-between gap-4";

function EstimateLine({ row }: { row: EstimateRow }) {
  const total = row.kind === "total";
  return (
    <li className={ROW} data-kind={row.kind}>
      <div className={SPLIT}>
        <span className={total ? "font-semibold text-title" : "text-secondary"}>
          {row.line} {total && <Tag>Running total</Tag>}
        </span>
        <span className={total ? "font-semibold text-title" : ""}>
          <Amount value={row.amount} />
        </span>
      </div>
      {row.note && <Small>{row.note}</Small>}
    </li>
  );
}

const TAX_GRID = "grid grid-cols-[minmax(0,1fr)_76px_76px] items-baseline gap-x-2";

function TaxTable({ rows, testid }: { rows: TaxRow[]; testid?: string }) {
  return (
    <div>
      <div className={`${TAX_GRID} axis-micro-header border-b border-line pb-1`}>
        <span />
        <span className="text-right">Federal</span>
        <span className="text-right">Calif.</span>
      </div>
      <CappedList testid={testid} noun="lines">
        {rows.map((r, i) => (
          <li key={i} className={`${TAX_GRID} ${ROW}`}>
            <span className="min-w-0 [overflow-wrap:anywhere]">
              {r.line}
              {r.status !== "ESTIMATE" && <span className="block text-micro text-muted">{r.status}</span>}
            </span>
            <span className="text-right font-semibold">
              <Amount value={r.federal} none="—" />
            </span>
            <span className="text-right font-semibold">
              <Amount value={r.california} none="—" />
            </span>
          </li>
        ))}
      </CappedList>
    </div>
  );
}

function GainsBlock({ row, title, filed = false }: { row: GainsRow; title: string; filed?: boolean }) {
  return (
    <div className="mb-4" data-testid={filed ? "gains-filed" : "gains-row"}>
      <div className="mb-1 flex flex-wrap items-center gap-2">
        <h3 className="font-semibold text-title">{title}</h3>
        <Tag>{filed ? "As filed" : "Estimate"}</Tag>
      </div>
      <Small>{row.status}</Small>
      <KeyValueList
        items={[
          { label: "Short term", value: <Amount value={row.net_short_term} /> },
          { label: "Long term", value: <Amount value={row.net_long_term} /> },
          { label: "Net", value: <Amount value={row.total_net} /> },
          { label: "Wash-sale adjustments", value: <Amount value={row.wash_sale_adjustments_st} /> },
          { label: "Carryover in", value: <Amount value={row.carryover_in} /> },
          { label: "Carryover out", value: <Amount value={row.carryover_out} /> },
        ]}
      />
      <details className="mt-1">
        <summary className="flex min-h-[44px] cursor-pointer items-center text-caption text-secondary">
          Where it comes from ▾
        </summary>
        <Small>{row.source}</Small>
      </details>
    </div>
  );
}

/** Name the running total a row splits. Any other row beside it is another version. */
function gainsTitle(year: number, row: GainsRow, all: GainsRow[]): string {
  if (row.splits) return `${year}, ${row.splits}`;
  return all.some((r) => r.splits) ? `${year}, another version in the file` : String(year);
}

function YearView({ y, cadenceS }: { y: TaxYear; cadenceS: number }) {
  const { summary, gains, lines, wash_sales, dont_buy, tax, open_items, key_dates } = y;
  return (
    <>
      <SourceCard
        title="Summary"
        testid="tax-summary"
        section={summary}
        cadenceS={cadenceS}
        empty={!summary.totals.length && !summary.tax.length}
      >
        {summary.totals.length > 0 && (
          <>
            <h3 className="axis-micro-header">Net capital gain or loss</h3>
            <ul className="mb-4">
              {summary.totals.map((r, i) => (
                <EstimateLine key={i} row={r} />
              ))}
            </ul>
          </>
        )}
        {summary.tax.length > 0 && <TaxTable rows={summary.tax} />}
      </SourceCard>

      <SourceCard
        title="Key Dates"
        testid="tax-key-dates"
        section={key_dates}
        cadenceS={cadenceS}
        estimate={false}
        empty={!key_dates.rows.length}
      >
        <CappedList noun="dates">
          {key_dates.rows.map((r) => (
            <li key={`${r.date} ${r.what}`} className={`${ROW} ${SPLIT}`}>
              <span className="min-w-0">
                <span className={r.past ? "text-muted" : "font-semibold text-title"}>{r.what}</span>
                <Small>{r.detail}</Small>
              </span>
              <span className={`shrink-0 text-right ${r.past ? "text-muted" : "font-semibold"}`}>
                {formatDay(r.date)}
                {r.past && <span className="block text-micro">Passed</span>}
              </span>
            </li>
          ))}
        </CappedList>
      </SourceCard>

      <SourceCard
        title="Gains and Losses by Term"
        testid="tax-gains"
        section={gains}
        cadenceS={cadenceS}
        estimate={false}
        empty={!gains.rows.length && !gains.filed.length}
      >
        {gains.rows.map((r, i) => (
          <GainsBlock key={i} row={r} title={gainsTitle(y.year, r, gains.rows)} />
        ))}
        {gains.filed.map((r, i) => (
          <GainsBlock key={i} row={r} title={`${r.year}, to compare`} filed />
        ))}
      </SourceCard>

      <SourceCard
        title="Net Gain, Line by Line"
        testid="tax-lines"
        section={lines}
        cadenceS={cadenceS}
        empty={!lines.rows.length}
      >
        <ul>
          {lines.rows.map((r, i) => (
            <EstimateLine key={i} row={r} />
          ))}
        </ul>
      </SourceCard>

      <SourceCard
        title="Wash Sales"
        testid="tax-wash-sales"
        section={wash_sales}
        cadenceS={cadenceS}
        empty={!wash_sales.rows.length}
      >
        <Small>Possible matches. The tax preparer decides the ones that are not certain.</Small>
        <CappedList noun="matches">
          {wash_sales.rows.map((r, i) => (
            <li key={i} className={ROW}>
              <div className={SPLIT}>
                <span className="min-w-0 font-semibold text-title">{r.sold_item}</span>
                <span className="shrink-0 font-semibold">
                  <Amount value={r.loss} /> <span className="text-micro font-normal text-muted">loss</span>
                </span>
              </div>
              <Small>
                Sold {formatDay(r.sale_date)}, {r.sold_account}
              </Small>
              <Small>
                Replaced by {r.replacement_item}, {formatDay(r.replacement_date)}, {r.replacement_account}
              </Small>
              <Small>Likelihood: {r.likelihood}</Small>
              <Small>Effect: {r.effect}</Small>
              <Small>On the broker&apos;s 1099: {r.on_broker_1099}</Small>
            </li>
          ))}
        </CappedList>
      </SourceCard>

      <SourceCard
        title="Don't Buy Until"
        testid="tax-dont-buy"
        section={dont_buy}
        cadenceS={cadenceS}
        estimate={false}
        empty={!dont_buy.rows.length}
      >
        <Small>Buying on or before the last day can make the loss a wash sale.</Small>
        <CappedList noun="windows">
          {dont_buy.rows.map((r, i) => (
            <li key={i} className={`${ROW} ${SPLIT}`}>
              <span className="min-w-0">
                <span className={r.ended ? "text-muted" : "font-semibold text-title"}>{r.ticker}</span>
                <Small>
                  {r.reason}, {formatDay(r.loss_date)}
                </Small>
              </span>
              <span className={`shrink-0 text-right ${r.ended ? "text-muted" : "font-semibold"}`}>
                {formatDay(r.last_day)}
                <span className="block text-micro font-normal text-muted">{r.ended ? "Window ended" : "Last day"}</span>
              </span>
            </li>
          ))}
        </CappedList>
      </SourceCard>

      <SourceCard
        title="Full Tax Estimate"
        testid="tax-full"
        section={tax}
        cadenceS={cadenceS}
        empty={!tax.rows.length}
        wide
      >
        <TaxTable rows={tax.rows} testid="tax-full-lines" />
      </SourceCard>

      <SourceCard
        title="Open Items"
        testid="tax-open-items"
        section={open_items}
        cadenceS={cadenceS}
        empty={!open_items.rows.length}
        wide
      >
        <CappedList noun="items">
          {open_items.rows.map((r) => (
            <li key={r.id} className={ROW}>
              <span className={r.settled ? "text-muted" : "font-semibold text-title"}>
                {r.id}. {r.topic}
              </span>{" "}
              {r.settled && <Tag>Settled</Tag>}
              <Small>{r.detail}</Small>
              <Small>
                {r.settled ? "Settled by" : "Waiting on"}: {r.settled_by}
              </Small>
            </li>
          ))}
        </CappedList>
      </SourceCard>
    </>
  );
}

export function TaxesPage() {
  const [params] = useSearchParams();
  return (
    <TabView tab="taxes">
      {(d) => {
        if (d.problem) {
          return (
            <Card testid="tax-problem" className="desktop:col-span-2">
              <EmptyState caption={d.problem} />
            </Card>
          );
        }
        const asked = d.years.find((y) => String(y.year) === params.get("year"));
        const shown = asked ?? d.years.find((y) => y.year === d.open_year);
        return (
          <>
            <div className="min-w-0 desktop:col-span-2">
              <SegmentedControl
                label="Tax year"
                param="year"
                value={String(shown?.year)}
                options={d.years.map((y) => ({ value: String(y.year) }))}
              />
            </div>
            {shown && <YearView key={shown.year} y={shown} cadenceS={d.cadence_s} />}
          </>
        );
      }}
    </TabView>
  );
}
