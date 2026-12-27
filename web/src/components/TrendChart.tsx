import { useId } from "react";
import { Area, ComposedChart, Line, ReferenceLine, ResponsiveContainer, Tooltip, YAxis } from "recharts";

import { formatDay, formatEt, formatMoney, formatPercent, PLAIN_DATE, type MoneyKind } from "../lib/format";
import { TooltipBox } from "./chartKit";

export interface TrendPoint {
  t: string; // ISO time, or a plain date
  /** null: no figure. The line breaks there. */
  v: number | null;
  /** overlay values (e.g. `b_SPY`), keyed by OverlayLine.key. */
  [overlay: string]: number | string | null | undefined;
}

/** An extra comparison line, read from `key`. */
export interface OverlayLine {
  key: string;
  label: string;
  color: string;
}

/**
 * Axis-less line, straight from point to point, series colour by the sign of the change over the
 * range, gradient fill (~30% -> 0), hollow-ring endpoint, hover tooltip (time + value), optional
 * dotted reference line (start of range). TOWER_DESIGN §4.
 */
export function TrendChart({
  data,
  reference,
  height = 180,
  kind = "balance",
  format,
  overlays = [],
  color: fixed,
  name,
}: {
  data: TrendPoint[];
  reference?: number;
  height?: number;
  kind?: MoneyKind;
  format?: (v: number) => string;
  /** dashed comparison lines drawn under the main series (no fill, no endpoint). */
  overlays?: OverlayLine[];
  /** Series colour, instead of the sign of the change. */
  color?: string;
  /** The main series' name. With it, the tooltip gives every line's value by name. */
  name?: string;
}) {
  const gid = `trend-${useId().replace(/:/g, "")}`;
  const first = data.find((p) => p.v !== null)?.v ?? 0;
  const lastIdx = data.findLastIndex((p) => p.v !== null);
  const last = data[lastIdx]?.v ?? 0;
  const color = fixed ?? (last >= (reference ?? first) ? "var(--pos)" : "var(--neg)");
  const fmt = format ?? ((v: number) => formatMoney(v, kind));

  return (
    <div style={{ height }} className="w-full" data-testid="trend-chart">
      <ResponsiveContainer width="100%" height="100%">
        <ComposedChart data={data} margin={{ top: 8, right: 8, bottom: 4, left: 8 }}>
          <defs>
            <linearGradient id={gid} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={color} stopOpacity={0.3} />
              <stop offset="100%" stopColor={color} stopOpacity={0} />
            </linearGradient>
          </defs>
          <YAxis hide domain={["dataMin", "dataMax"]} />
          {reference !== undefined && (
            <ReferenceLine y={reference} stroke="var(--text-muted)" strokeDasharray="2 4" strokeWidth={1} />
          )}
          <Tooltip
            cursor={{ stroke: "var(--border-input)", strokeWidth: 1 }}
            content={({ active, payload }) => {
              const p = payload?.[0]?.payload as TrendPoint | undefined;
              if (!active || !p || p.v === null) return null;
              const base = reference ?? first;
              if (name) {
                const lines = [{ key: "v", label: name, color }, ...overlays];
                return (
                  <TooltipBox title={formatDay(p.t)}>
                    {lines.map((l) => (
                      <span key={l.key} className="block" style={{ color: l.color }}>
                        {l.label} {fmt(Number(p[l.key]))}
                      </span>
                    ))}
                  </TooltipBox>
                );
              }
              return (
                <TooltipBox title={PLAIN_DATE.test(p.t) ? formatDay(p.t) : formatEt(p.t)}>
                  {fmt(p.v)}
                  {overlays.length > 0 && base ? (
                    <span className="mt-1 block text-micro" data-testid="trend-overlay-tip">
                      <span className="block">Total {formatPercent(p.v / base - 1, { explicitSign: true })}</span>
                      {overlays.map((o) =>
                        typeof p[o.key] === "number" ? (
                          <span key={o.key} className="block" style={{ color: o.color }}>
                            {o.label} {formatPercent((p[o.key] as number) / base - 1, { explicitSign: true })}
                          </span>
                        ) : null,
                      )}
                    </span>
                  ) : null}
                </TooltipBox>
              );
            }}
          />
          {overlays.map((o) => (
            <Line
              key={o.key}
              type="linear"
              dataKey={o.key}
              stroke={o.color}
              strokeWidth={1.5}
              strokeDasharray="4 3"
              dot={false}
              activeDot={false}
              connectNulls
              isAnimationActive={false}
            />
          ))}
          <Area
            type="linear"
            dataKey="v"
            stroke={color}
            strokeWidth={2.5}
            fill={`url(#${gid})`}
            isAnimationActive={false}
            dot={(props: { cx?: number; cy?: number; index?: number }) =>
              props.index === lastIdx && props.cx !== undefined && props.cy !== undefined ? (
                <circle
                  key="end"
                  cx={props.cx}
                  cy={props.cy}
                  r={4.5}
                  fill="var(--bg-card)"
                  stroke={color}
                  strokeWidth={2.5}
                />
              ) : (
                <g key={`d${props.index}`} />
              )
            }
            activeDot={{ r: 4, fill: color, stroke: "var(--bg-card)", strokeWidth: 2 }}
          />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}
