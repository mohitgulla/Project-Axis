import { moneyParts, type MoneyKind } from "../lib/format";

/** Money with the `$` glyph rendered smaller and raised. */
export function Money({
  value,
  kind = "gain",
  explicitSign = false,
  className = "",
}: {
  value: number;
  kind?: MoneyKind;
  explicitSign?: boolean;
  className?: string;
}) {
  const p = moneyParts(value, kind, { explicitSign });
  return (
    <span className={`whitespace-nowrap tabular-nums ${className}`}>
      {p.sign}
      <span className="axis-money-glyph">{p.glyph}</span>
      {p.number}
    </span>
  );
}
