import type { ReactNode } from "react";

import { REFRESH_CHOICES, useSettings } from "../lib/settings";

function Choice<T extends string | number>({
  label,
  value,
  options,
  onPick,
}: {
  label: string;
  value: T;
  options: ReadonlyArray<{ value: T; label: ReactNode }>;
  onPick: (v: T) => void;
}) {
  return (
    <div className="flex items-center justify-between gap-4 py-2">
      <span className="text-secondary">{label}</span>
      <div role="group" aria-label={label} className="flex gap-1 rounded-control bg-control p-1">
        {options.map((o) => (
          <button
            key={o.value}
            type="button"
            aria-pressed={o.value === value}
            onClick={() => onPick(o.value)}
            className={`axis-press min-h-[30px] rounded-pill px-3 text-caption max-tablet:min-h-[44px] max-tablet:min-w-[44px] ${
              o.value === value
                ? "bg-range-active font-bold text-[color:var(--range-active-text)]"
                : "text-secondary hover:bg-hover"
            }`}
          >
            {o.label}
          </button>
        ))}
      </div>
    </div>
  );
}

/** Theme and refresh interval, saved in this browser only. */
export function SettingsPanel() {
  const s = useSettings();
  return (
    <div className="divide-y divide-line text-body">
      <Choice
        label="Theme"
        value={s.themeChoice}
        onPick={s.setThemeChoice}
        options={[
          { value: "system", label: "System" },
          { value: "light", label: "Light" },
          { value: "dark", label: "Dark" },
        ]}
      />
      <Choice
        label="Refresh"
        value={s.refreshS}
        onPick={s.setRefreshS}
        options={REFRESH_CHOICES.map((r) => ({ value: r, label: `${r}s` }))}
      />
    </div>
  );
}
