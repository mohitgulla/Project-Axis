import type { ReactNode } from "react";
import { Link } from "react-router-dom";

import type { Metric } from "../lib/format";
import { ChangePill } from "./ChangePill";
import { Sparkline } from "./Sparkline";

export interface TileData {
  title: string;
  name: string;
  values: number[];
  change: number;
  metric?: Metric;
  to?: string;
  /** Tone for the name line. Default muted. */
  nameClassName?: string;
  /** Rich name line; `name` stays the plain-text title. */
  nameNode?: ReactNode;
  /** An extra line under the name. */
  sub?: ReactNode;
}

/** ~116x152 tile: title, name, Sparkline, ChangePill. */
export function Tile({ title, name, values, change, metric = "gain", to, nameClassName = "text-muted", nameNode, sub }: TileData) {
  const body = (
    <div className="flex h-[152px] w-[116px] shrink-0 flex-col justify-between rounded-control border border-line bg-card p-3 hover:bg-hover">
      <div className="min-w-0">
        <div className="font-semibold text-title">{title}</div>
        <div className={`truncate text-micro ${nameNode === undefined ? nameClassName : ""}`} title={name} data-testid="tile-name">
          {nameNode ?? name}
        </div>
        {sub !== undefined && (
          <div className="truncate text-micro tabular-nums" data-testid="tile-sub">
            {sub}
          </div>
        )}
      </div>
      <Sparkline values={values} width={92} height={28} />
      <ChangePill value={change} metric={metric} />
    </div>
  );
  return to ? (
    <Link to={to} className="shrink-0 snap-start">
      {body}
    </Link>
  ) : (
    <div className="shrink-0 snap-start">{body}</div>
  );
}

/** Horizontal scroll container for Tiles; snaps tile by tile on touch. */
export function TileRow({ children }: { children: ReactNode }) {
  return (
    <div className="axis-scroll-x -mx-1 flex snap-x snap-mandatory scroll-px-1 gap-3 px-1 pb-1" data-scroll-x data-testid="tile-row">
      {children}
    </div>
  );
}
