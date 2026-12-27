# Project Axis: plan

This is the plan of record. Changes go through a PR. Real figures, holdings and open tax items live in the private vault. Start with `$AXIS_DATA_DIR/README.md`.

## 1. Goal
- Show tax lots, realized gains and losses, wash sales, dividends and interest across all tracked accounts.
- Prepare the 2026 return: import the official 1099 into TurboTax, then check it against Axis.
- In 2027, use the capital loss carryover against gains, with quarterly and monthly targets the owner sets.
- Show net worth, investments, taxes and card rewards in one phone app, Axis Tower (section 11).

## 2. Setup
- Separate from Project Arc: its own repo, database and Robinhood client. Same Mac mini, Hermes and Slack.
- Arc and Axis do not depend on each other. Arc never reads Axis data, and Axis sends nothing to Arc. The owner decides what to share.
- Slack: private `#project-axis`; later personas use `#axis-<name>`. Hermes profile: `axis`; personas `axis-<name>`.
- Status: `!axis` in Slack, fed by the `project-axis` board. See `docs/STATUS_COMMAND.md`.
- Tax is the first module.
- Principles: deterministic math, local data, tests. No model calculates a tax figure.

## 3. Accounts
- Track four Robinhood accounts: two individual accounts, the Roth IRA and the account Arc trades in. Axis reads that account from Robinhood, not from Arc.
- A fifth, managed account closed in 2026. Include it for 2026 history only.
- Taxable accounts count in the totals. The Roth is used for wash-sale matching only.
- Employer stock sales count in the totals and the carryover. Vests count as acquisitions.

## 4. Data sources

| Need | Main source | Check or fallback |
|---|---|---|
| Open stock lots | MCP `get_equity_tax_lots` | lots rebuilt from activity CSVs |
| Per-trade P&L | MCP `get_pnl_trade_history` | MCP `get_realized_pnl` total, FIFO script |
| Option contract, strike, expiry | MCP `get_option_orders` | activity CSVs |
| Option expiries and assignments | activity CSVs | MCP trade history |
| Short or long term on closes | lots rebuilt from orders and CSVs | 1099-B |
| Crypto closes | MCP crypto trade history and orders | 1099-DA |
| Dividends, interest and other income | activity CSVs, by type (`axis/events.py`) | 1099-DIV, 1099-INT, 1099-MISC |
| Wash sales | Axis matching, starting from the vault's list | 1099-B box 1g (same account only) |
| Employer stock sales and vests | CSVs extracted from the plan reports | 1099-B |
| Pay and withholding | `tax/<year>/payslips.csv` in the vault, updated by the owner each quarter and after a vest or bonus | W-2 |
| 1099s | added to the vault by the owner | none |

- MCP realized P&L is raw. It does not adjust for wash sales.
- The activity CSVs hold no crypto rows. Event contracts show only as cash moved in or out.
- An activity type that is not in `axis/events.py` stops the import. Add it there with its meaning.
- Employer stock files are `library/derived/<ticker>/<ticker>_<kind>.csv`, where kind is `rsu_releases_<year>`, `rsu_lots_<date>`, `sales_<year>` or `next_vest`. Their columns are in `axis/employer.py`.
- The plan has already added its own wash-sale adjustments to some lots. Axis keeps them in a separate column. A sale's basis from the plan can include them too.
- The full tax estimate is `python -m axis.estimate <year>`. Its vault files and their columns are described in `axis/estimate.py`. Tax rules are one file per year, `axis/tax/rules_<year>.py`, with an official source for each value.
- Report the combined taxable total until per-account differences from share transfers are traced.

## 5. Wash-sale rules
- Match each loss across all accounts, including the Roth and employer stock vests, 30 days before and after.
- Stock losses match stock or call purchases of the same ticker.
- A replacement bought in the Roth makes the loss permanently disallowed.
- Label each match `certain` (same security) or `judgement` (different strike, expiry or similar fund). Show totals both ways.
- Leave crypto out of the matching under current rules; confirm at filing time.

## 6. Don't-buy-until list
- For each loss, list the ticker and the last day of its 30-day window. The current list is `tax/dont_buy_until.csv` in the vault.
- The list is for the owner, who decides what to do with it.

## 7. Private files
The vault is `~/Axis-Vault`, outside every git repo and open only to the owner's Mac user:
- `library/`: source files. Axis reads `raw/` and never changes it.
- `db/`: the Axis database, with account numbers cut to the last four digits.
- `reports/<year>/`: generated reports.
- `README.md`: map of the vault.
- `accounts.csv`: tracked accounts and how each one counts.
- `manual_accounts.csv`: balances no feed covers, in their own currency, with the exchange rate and its date.
- `goals.csv`: the owner's goals, each with an amount and a date to reach it by.
- `projection_assumptions.csv`: the yearly rates of the net worth projection in the low, middle and high case, with the reason for each. The owner changes them there, without code.
- `unvested_shares.csv`: `vest_date,shares,status,source`, one row per future vest, before withholding. Not there yet.
- `tax/<year>/`: one tax year's estimate, open items and reconciliation, with the same file names each year.
- `tax/dont_buy_until.csv`: open wash-sale windows across years.

Rules:
- Lists and figures go in CSVs; explanations go in short `.md` files. Each fact lives in one file.
- Structured data only (CSV, JSON, API). Extract a PDF or image to CSV, check its totals, then remove the original.
- New files go straight into `library/raw/` by Tailscale or AirDrop, not through Slack.
- Scripts parse files locally and print masked results.
- Known limit: anything running as the same Mac user, including Arc's agents, can read the vault.

Safeguards:
- [x] Code finds the vault through `AXIS_DATA_DIR`, and refuses a folder that is inside a git repo or open to other users.
- [x] Git ignores personal file types. A pre-commit check blocks them, along with SSNs and full account numbers.
- [ ] Robinhood login kept in macOS Keychain, or a file only the owner can read.
- [ ] Encrypted Time Machine backup to an external drive (owner).

## 8. Robinhood safety
- Axis gets its own client with a fixed list of read tools. Everything else is refused before any network call.
- Robinhood offers no read-only login, so that list is the only barrier. Tests must cover it.
- Axis signs in as its own client, `project-axis`. The login is `~/.axis/robinhood/login.json`, open only to the owner's Mac user. The owner signs in, while Arc is not trading.
- A refresh token works once. Refreshes hold a lock across processes and save the new pair before releasing it. A rejected refresh stops everything until the owner signs in again.
- Arc's check for other Robinhood clients reads agent config files. Never add Robinhood's server to one.
- After any change to the login, check that both Axis and Arc can still read accounts, before and after each refreshes.
- Banking and credit card tools are not on the list.
- `docs/robinhood_read_tools.json` describes each allowed tool and its inputs, as Robinhood listed them on 2026-12-25. Refresh it when building the client.

## 9. Build order
1. [x] Private repo, vault checks, commit check, read-only tool list, profile and channel routing.
2. [ ] Import CSVs, MCP history, crypto and employer stock into a local database.
3. [ ] 2026 report: realized by term, wash sales, carryover range. Settle `tax/2026/open_items.csv` in the vault.
4. [ ] Read-only Robinhood client and daily sync, compared with the CSV-built lots.
5. [x] Axis Tower app shell: five tabs with made-up data, then opened on the phone over Tailscale. Built early, alongside steps 2 to 4.
6. [ ] Don't-buy list for the owner.
7. [ ] Check against the 1099s, then TurboTax.
8. [ ] Net Worth tab.
9. [ ] Investments tab.
10. [ ] Taxes tab, including carryover used and remaining against targets. First tab to get real data.
11. [ ] Credit Cards tab.
12. [ ] Ops tab.
13. [ ] Automatic feed from Copilot Money, for steps 8, 9 and 11.

Steps 8 to 12 each start only after the owner approves that tab's plan on its card.

**The tax module is done when** the 2026 total reconciles to the broker's raw total with every difference named, and later to the 1099s.

## 10. Open decisions
1. Which `judgement` matches count as wash sales: option rolls to a different strike or expiry, and similar index funds. For the tax preparer.
2. 2027 quarterly and monthly targets.
3. Any other brokerage or spouse accounts?
4. The remaining questions on each tab's card (steps 8 to 12).
5. Whether AwardWallet supplies points balances (step 11).

## 11. Axis Tower
A view-only web app, added to the iPhone Home Screen from Safari.

- **Look:** the same theme, components and density as Arc Tower, designed for the phone first. The code is copied once; after that the two are separate.
- **Access:** Tailscale only, at `http://mac-mini:4004`, never the local network or the public internet. It runs as the Mac service `com.projectaxis.tower` from its own copy in `~/.axis/tower`. It has no login of its own, so any device on the owner's Tailscale network can open it. Ask the owner again before adding a device or person to that network.
- **Figures:** the app does no math. It shows what Axis code calculated, with the data date, an estimate label where needed and a clear mark on old data. Accounts show the last four digits only.
- **Made-up data** carries a visible label. Real data stays in the vault and is read when a page opens.

| Tab | What the owner asked for |
|---|---|
| Net Worth | All accounts and assets, without unvested shares. A separate projection may use unvested shares, salary and expenses. |
| Investments | Every investment by category, combined and per account. A grade for open and closed investments, and what went well or not. |
| Taxes | Capital gains and the full tax estimate. |
| Credit Cards | All points and rewards. Paying on time is not the focus. |
| Ops | Data health, tracked accounts, settings and reference information. |

- Grades follow written rules in code, so the same trade always gets the same grade. The owner agrees the rules first.
- Robinhood data comes from the Axis client. Other accounts come from Copilot Money if the automatic feed works, otherwise from exported files. Count each account once.
- Copilot Money is read through its connector in Claude Code, set up for this repo's folder only. Code saves the raw answers to the vault; a model never retypes a figure.
- `uv run python -m axis.copilot` makes one pull: five named read tools, no other connector, and no shell, file or web tools. It saves a new dated snapshot whole or nothing. `python -m axis.copilot_snapshot OLD NEW` compares two. Adding a tool needs the owner's approval.
- The pull runs every day at 5:00 am Pacific as a Hermes cron job, from its own copy in `~/.axis/copilot`. It posts in `#project-axis` only when a pull fails, the sign-in has expired, or the balances do not add up to net worth. A failed pull keeps the last good snapshot.
- The Net Worth tab shows the latest Copilot snapshot plus `manual_accounts.csv`, from 2025-01-01 on. Its rules and the account types it knows are in `axis/tower_net_worth.py`; an account type with no group is an error. A hand-kept account counts at the exchange rate in its row, as the same dollar amount on every day of the history. The app fetches no rates.
- The pull also saves every transaction since 2025-01-01, checked against Copilot's own count. The model asks for them, but the run stops before it reads the answers. Long reference numbers in descriptions are cut. An older snapshot without transactions still works.
- Under the chart, the change for the chosen range is split into money added (income less spending), vested employer shares, retirement contributions, unclassified, and "market change and anything not explained", which is an estimate. The lines add up to the change exactly. Moves between the owner's accounts and card payments count as zero, and tax payments count as spending. A transfer that fits no rule is unclassified. The rules are in `axis/tower_moves.py`. A year without vests or payslips in the vault is named, and stays inside the market change line.
- The Projection screen opens from the Net Worth card and is not a tab. It projects net worth through 2028-12-31 in a low, middle and high case, and compares each with the goal. Every figure on it is an estimate, and the Net Worth tab shows none of them. It starts from the latest balances, and from take-home pay and spending in the 12 months before. Without one of those, or the assumptions, there is no projection. Unvested shares, 401k contributions or April tax that the vault does not have are left out of every case and named. The calculation is `axis/projection.py`; where each input comes from is in `axis/tower_projection.py`.
- The Taxes tab shows 2026 and 2027, with 2025 as filed for comparison. Until step 10.3 it shows the estimate files already in the vault, unchanged. The owner updates payslip figures each quarter, and after a vest or bonus.
- Copilot does not list points or rewards, so those need another source.

## 12. Decisions
Add a row in the PR that makes the decision. If a decision changes, edit its row and the rules it affects in the same PR. Keep figures and tickers out.

| # | Date | Decision | Why |
|---|---|---|---|
| 1 | 2026-12-25 | Real figures and files stay in the vault; the repo holds code, rules and made-up test data | git history is hard to erase, even in a private repo |
| 2 | 2026-12-25 | Code calculates every tax figure; a model never does | a figure must be repeatable and traceable to its source |
| 3 | 2026-12-25 | Robinhood access is a fixed list of read tools | Robinhood offers no read-only login, so the list is the only barrier |
| 4 | 2026-12-25 | Arc and Axis share no data, code or logins | the owner decides what to share between them |
| 5 | 2026-12-25 | Wash-sale matches are marked `certain` or `judgement`, with totals both ways | the tax preparer settles the judgement calls |
| 6 | 2026-12-27 | One build card is worked on at a time. The next one starts while earlier PRs wait for approval, unless it depends on them or needs the owner. A PR merges only with the owner's approval: he merges it, or replies "Approved" and the agent merges it | his approval is the gate for merging, not for starting unrelated work, and he should not have to approve twice |
| 7 | 2026-12-26 | An unknown activity type stops the import | a guessed meaning could change a tax figure unnoticed |
| 8 | 2026-12-26 | Axis Tower copies Arc Tower's code once, then the two are separate | same look without a dependency |
| 9 | 2026-12-26 | Axis takes its working rules from what worked in Arc, without its experiment rules, split CI jobs or nightly full runs | Axis is smaller, and a private repo's CI uses a monthly allowance |
| 10 | 2026-12-26 | Axis Tower opens at `http://mac-mini:4004`, without https | the name is easier to type than the address, and Tailscale already encrypts the traffic |
| 11 | 2026-12-26 | Axis Tower may show real figures over Tailscale without a login | only the owner's iPhone and the Mac mini are on the network |
| 12 | 2026-12-26 | A tax value that is not published yet is marked missing, and a return that needs it is not calculated | last year's value would look like a real figure |
| 13 | 2026-12-26 | The daily Copilot pull does not warn about a large change in net worth | the owner chose no warning when asked |
| 14 | 2026-12-26 | The Net Worth chart and every range start on 2025-01-01 | the owner's choice; earlier Copilot history is not shown |
| 15 | 2026-12-26 | Copilot covers every account except one foreign bank deposit, kept by hand in the vault's `manual_accounts.csv` | the owner named the only account it does not cover |
| 16 | 2026-12-26 | Unvested shares stay out of net worth | they are not the owner's until they vest; a separate projection may use them |
| 17 | 2026-12-26 | The daily pull may use Copilot's read-only transactions tool, and no other new tool | it separates money added from market change; the owner knows the answers pass through the AI provider |
| 18 | 2026-12-27 | Every planned build card gets its Slack thread up front, and the gatekeeper posts board changes in the channel | the owner wants to see planned work and progress the way Arc's board shows them |
| 19 | 2026-12-27 | The net worth projection runs through 2028-12-31, in a low, middle and high case | the owner chose the next two years |
| 20 | 2026-12-27 | The projection has one goal, an amount by the end of 2027, kept in the vault's `goals.csv` | the owner's goal; the amount is private |
| 21 | 2026-12-27 | Axis proposes the projection's growth, salary and spending rates, each with a reason, in the vault's `projection_assumptions.csv` | the owner asked for what is reasonable to expect, and can change a rate without code |
