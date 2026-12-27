import { useEffect } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";

import { useTab, type TabName } from "../lib/api";
import { useLayout } from "../lib/layout";
import { NAV, PROJECTION } from "../lib/nav";
import { useSettings } from "../lib/settings";
import { IconMoon, IconSun } from "./icons";

function ThemeToggle() {
  const { theme, toggleTheme } = useSettings();
  const next = theme === "dark" ? "light" : "dark";
  return (
    <button
      type="button"
      onClick={toggleTheme}
      aria-label={`Switch to ${next} theme`}
      title={`Switch to ${next} theme`}
      data-testid="theme-toggle"
      className="axis-touch flex items-center justify-center rounded-control text-secondary hover:bg-hover hover:text-primary tablet:h-8 tablet:min-h-0 tablet:w-8 tablet:min-w-0"
    >
      {theme === "dark" ? <IconSun /> : <IconMoon />}
    </button>
  );
}

/** What the open tab's data is: made up, or no longer updating. The header keeps it on screen. */
function DataLabel({ tab }: { tab: TabName }) {
  const { data, isError } = useTab(tab);
  const pill = "shrink-0 whitespace-nowrap rounded-full border px-2 py-0.5 text-micro font-semibold";
  return (
    <>
      {isError && <span className={`${pill} border-warn text-warn`}>Not updating</span>}
      {data?.sample && (
        <span className={`${pill} border-accent text-accent`} data-testid="sample-label">
          Sample data
        </span>
      )}
    </>
  );
}

function Sidebar() {
  return (
    <nav
      aria-label="Main"
      className="fixed inset-y-0 left-0 z-20 flex w-sidebar-w flex-col border-r border-line bg-sidebar px-3 py-4"
    >
      <div className="mb-5 flex items-center gap-2 px-3">
        <span className="h-3 w-3 rounded-full bg-accent" />
        <span className="text-title font-bold text-title">Axis Tower</span>
      </div>
      <ul className="flex flex-col gap-0.5">
        {NAV.map((n) => (
          <li key={n.to}>
            <NavLink
              to={n.to}
              end={n.to === "/"}
              className={({ isActive }) =>
                `flex h-[30px] items-center gap-2.5 rounded-control px-3 text-body ${
                  isActive ? "bg-accent-bar font-semibold text-white" : "text-secondary hover:bg-hover hover:text-primary"
                }`
              }
            >
              <n.icon width={16} height={16} />
              {n.label}
            </NavLink>
          </li>
        ))}
      </ul>
    </nav>
  );
}

function IconRail() {
  return (
    <nav
      aria-label="Main"
      className="fixed inset-y-0 left-0 z-20 flex w-[calc(var(--rail-w)+var(--safe-l))] flex-col items-center border-r border-line bg-sidebar pb-3 pl-[var(--safe-l)] pt-[calc(12px+var(--safe-t))]"
    >
      <ul className="flex flex-col gap-1">
        {NAV.map((n) => (
          <li key={n.to}>
            <NavLink
              to={n.to}
              end={n.to === "/"}
              title={n.label}
              aria-label={n.label}
              className={({ isActive }) =>
                `flex h-11 w-11 items-center justify-center rounded-control ${
                  isActive ? "bg-accent-bar text-white" : "text-secondary hover:bg-hover"
                }`
              }
            >
              <n.icon />
            </NavLink>
          </li>
        ))}
      </ul>
    </nav>
  );
}

function TabBar() {
  return (
    <nav
      aria-label="Main"
      className="fixed inset-x-0 bottom-0 z-20 border-t border-line bg-sidebar pb-[var(--safe-b)] pl-[var(--safe-l)] pr-[var(--safe-r)]"
    >
      <ul className="grid h-tabbar grid-cols-5">
        {NAV.map((n) => (
          <li key={n.to} className="min-w-0">
            <NavLink
              to={n.to}
              end={n.to === "/"}
              className={({ isActive }) =>
                `flex h-full flex-col items-center justify-center gap-0.5 whitespace-nowrap text-micro ${
                  isActive ? "text-accent" : "text-muted"
                }`
              }
            >
              <n.icon />
              {n.label}
            </NavLink>
          </li>
        ))}
      </ul>
    </nav>
  );
}

/** App frame: sidebar on desktop, icon rail on tablet, bottom tab bar on phones. */
export function Shell() {
  const layout = useLayout();
  const { pathname } = useLocation();
  const current = [...NAV, PROJECTION].find((n) => n.to === pathname);
  const offset =
    layout === "desktop"
      ? "pl-sidebar-w"
      : layout === "tablet"
        ? "pl-[calc(var(--rail-w)+var(--safe-l))] pr-[var(--safe-r)]"
        : "pl-[var(--safe-l)] pr-[var(--safe-r)]";

  // Each tab opens at its top.
  useEffect(() => window.scrollTo(0, 0), [pathname]);

  return (
    <div className="min-h-dvh bg-page pt-[var(--safe-t)]" data-layout={layout}>
      <div className="axis-statusbar" />
      {layout === "desktop" && <Sidebar />}
      {layout === "tablet" && <IconRail />}
      <div className={offset}>
        <header className="sticky top-[var(--safe-t)] z-10 flex h-header-h items-center gap-3 border-b border-line bg-header px-4 tablet:px-6">
          <h1 className="min-w-0 truncate text-title font-semibold text-title">{current?.label ?? "Axis Tower"}</h1>
          <div className="ml-auto flex shrink-0 items-center gap-2">
            {current && <DataLabel tab={current.tab} />}
            <ThemeToggle />
          </div>
        </header>
        <main
          className={`mx-auto max-w-[1600px] px-4 py-4 tablet:px-8 tablet:py-8 desktop:px-[48px] desktop:py-10 ${
            layout === "mobile" ? "pb-[calc(var(--tabbar-h)+16px+var(--safe-b))]" : ""
          }`}
        >
          <Outlet />
        </main>
      </div>
      {layout === "mobile" && <TabBar />}
    </div>
  );
}
