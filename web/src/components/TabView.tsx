import type { ReactNode } from "react";

import { useTab, type TabName, type Tabs } from "../lib/api";
import { Card } from "./Card";
import { EmptyState } from "./EmptyState";
import type { FreshnessProp } from "./Freshness";

/** Loads one tab and lays out its cards: one column, or two on desktop. */
export function TabView<T extends TabName>({
  tab,
  children,
}: {
  tab: T;
  children: (data: Tabs[T], freshness: FreshnessProp) => ReactNode;
}) {
  const { data, isError } = useTab(tab);
  if (!data) {
    return (
      <Card>
        <EmptyState caption={isError ? "Could not load this tab. Check that Axis Tower is running on the Mac." : "Loading"} />
      </Card>
    );
  }
  return (
    <div className="grid gap-4 tablet:gap-6 desktop:grid-cols-2 desktop:gap-10" data-testid={`tab-${tab}`}>
      {children(data, { at: data.as_of, cadenceS: data.cadence_s, label: data.sample ? "made-up data" : undefined })}
    </div>
  );
}

/** `Sample Brokerage ..0001`: an account by its last four digits. */
export function AccountName({ name, last4 }: { name: string; last4: string }) {
  return (
    <>
      {name} <span className="font-normal text-muted">..{last4}</span>
    </>
  );
}
