# Axis Tower design

How the web app in `web/` looks and behaves. What each tab shows is decided in `docs/PLAN.md` section 11 and on the tab's card. The theme and shared components were copied once from Arc Tower; the two are now separate.

## 1. Principles
- **Phone first.** The owner reads it on an iPhone, in Safari at 75 % zoom (about 520 px wide) or from the Home Screen (about 390 px). Design at 520, then check 390 and 1440. If they conflict, the phone wins.
- **Flat, dense, quiet.** No shadows. Thin borders and small steps in brightness separate surfaces. One accent colour. Other colour only carries meaning: gain or loss, status, or a chart series.
- **Numbers first.** A main card leads with one large number, a change pill and one line of comparison. Charts have no axes unless a tick adds information.
- **View only.** Nothing in the app changes data. Settings are saved in the browser.
- **No math in the app.** Python calculates every total, share and change. The app formats them.

## 2. Theme
`web/src/theme/tokens.css` holds every colour, radius, space and type size. Components use the tokens, never a raw colour.

- Dark and light themes switch on `data-theme` on `<html>`. The system setting is the default; the header button overrides it and is remembered.
- Card: 1 px border, 12 px radius, 24 px padding (16 on phones).
- Type: Inter, served by the app itself. Sizes: 28 hero, 22 stat, 16 title, 14 body, 12 caption, 11 smallest. Digits are equal width.

## 3. Numbers and times
All formatting is in `web/src/lib/format.ts`, with tests.

- **Money:** commas and a small raised `$`. Cents on prices and gains; whole dollars on balances and estimates. Negative is a leading `-`, never brackets.
- **Axis ticks:** `$71K`, `-$9K`, `$1.2M`.
- **Percent:** two decimals below 100 %, one from there up.
- **Change pill:** an arrow and a value with no sign. The arrow gives the direction, the colour says whether it is good. Up is green for gains, balances and points, and red for tax, cost and debt. Counts have no colour.
- **Times:** New York time, `Mon 09-28 15:35`. Ages: `4m ago`, `2h ago`, `3d ago`.
- **Accounts:** a name and the last four digits, `..0001`.
- **Estimates:** an `Estimate` tag beside the card title.

## 4. Components
One file each in `web/src/components/`. `/components` shows the ones no tab uses yet; it has no link in the app.

| Component | Use |
|---|---|
| `Shell` | Navigation, header, data labels, theme button |
| `TabView` | Loads one tab and lays out its cards; loading and failure messages |
| `Card`, `StatCard`, `Section` | Containers. `StatCard` leads with a number; `Section` opens and closes |
| `Money`, `ChangePill`, `Freshness`, `InfoTip` | Inline parts |
| `KeyValueList`, `ProgressRow`, `ProportionBar`, `CappedList` | Lists and shares |
| `DataTable` | Table on desktop, one card per row on phones |
| `TrendChart`, `DivergingBars`, `StackedBars`, `Sparkline` | Charts. Pages never import Recharts directly |
| `SegmentedControl`, `RangeControl`, `FilterBar` | Choices, kept in the URL |
| `Tile`, `DetailPanel`, `EmptyState` | Small tiles, detail view, nothing to show |

## 5. Desktop (1280 px and up)
A 260 px sidebar with the five tabs. Cards sit in two columns with a 40 px gap; tables and wide charts take both.

## 6. Phone and tablet
- **Phone (up to 768 px):** a 56 px bottom bar with the five tabs, and one column of cards.
- **Tablet:** a 56 px rail of icons, and one column of cards.
- Touch targets are at least 44 px. The page never scrolls sideways; a wide control scrolls inside its own box.
- **Home Screen:** the app opens full screen with its own icon and name, below the status bar. iOS blurs the top of the page unless a solid, full-width, fixed or sticky header sits at the top edge, so keep the header that way and never set `black-translucent`. iOS reads these settings when the icon is added, so add it again after changing them. `--safe-t`, `--safe-r`, `--safe-b` and `--safe-l` keep content clear of the status bar, notch and home bar. Use them for anything fixed to an edge.

## 7. Data and age
- One GET per tab from `axis/tower.py`. Every answer has `sample`, `as_of` and `cadence_s`. Amounts and shares are strings, so no digit is lost.
- `sample: true` shows `Sample data` in the header, which stays on screen while scrolling. Data from the vault has no such label.
- The Net Worth tab reads the latest Copilot snapshot and `manual_accounts.csv` (`axis/tower_net_worth.py`). Its age counts whole days from the snapshot's date. If the snapshot cannot be used, there is no total. If only the manual file cannot be used, Copilot's part stays and the card says what is left out. The chart draws straight lines from day to day and leaves a gap where there is no figure. The chart's range control also sets the range of the What Moved Net Worth card, which shows cents so its lines visibly add up.
- The Projection screen (`/projection`, `axis/tower_projection.py`) opens from the Net Worth card and links back to it. It is not in the navigation, and its header says `Projection`. Every card has the `Estimate` tag except when there is nothing to show. The three cases keep the same colours in the chart and the goal card. Its age is that of the starting balances.
- The Taxes tab reads the vault files listed in `axis/tower_taxes.py`. Each card names its files and the day each was saved, and turns stale after three weeks. A file that is missing or cannot be read is named on the card and its figures are left out. Sample figures never take their place.
- The app asks again every 60 seconds (30 or 120 in Settings), pauses while hidden and refreshes on return.
- Each data card shows its age beside the title. Past three times its normal interval it turns orange and reads `stale`. Tap it for the exact time.
- If the server stops answering, the last figures stay and the header says `Not updating`.
- The server listens on 127.0.0.1, or with `--tailscale` on the Tailscale address, where it also drops callers from outside Tailscale. It answers GET only and refuses host names other than its own address and, on Tailscale, `mac-mini`. Its content policy blocks scripts, fonts and requests from anywhere else.

## 8. Details
- Card titles in Title Case. Explanations on a card are one line; anything longer goes in an `InfoTip`, two short sentences at most.
- Long lists show 8 rows, then `Show n more`.
- Sections remember whether they were open.

## 9. Checks
`make check` builds the app and runs `web/e2e/` against the real server at 390, 520 and 1440 px in both themes: no sideways scroll, touch targets, smallest text and the `Sample data` label. The servers read made-up vaults from `tests/made_up_vault.py`. When a tab changes, extend those tests. Screenshots land in `web/e2e/screenshots/`, which git ignores; attach them to the PR with `gh pr create --attach`, made-up data only.
