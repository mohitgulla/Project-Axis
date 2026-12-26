# Project Axis: plan

This version has no real figures. The full plan is in the private vault.

## Goal
- Show tax lots, realized gains and losses, wash sales, dividends and interest across all tracked accounts.
- Prepare the 2026 return: import the official 1099 into TurboTax, then check it against Axis.
- In 2027, use the capital loss carryover against gains, with quarterly and monthly targets the owner sets.

## Principles
- Deterministic math, local data, tests. Structured data only (CSV, JSON, API).
- Taxable accounts count in the totals. IRA accounts are used for wash-sale matching only.
- Employer stock sales count in the totals; vests count as acquisitions.

## Data sources
- Open stock lots and per-trade P&L: Robinhood MCP, checked against lots rebuilt from activity CSVs.
- Option contracts: MCP option orders. Expiries and assignments: activity CSVs.
- Short or long term: rebuilt lots, confirmed on the 1099-B.
- Crypto: MCP only; the activity CSVs hold no crypto rows. Confirmed on the 1099-DA.
- Dividends and interest: activity CSVs, confirmed on the 1099s.
- Employer stock: CSVs extracted from the plan reports.

## Wash-sale rules
- Match each loss across all accounts, 30 days before and after.
- A replacement bought in an IRA makes the loss permanently disallowed.
- Label each match `certain` (same security) or `judgement` (different strike, expiry or similar fund) and show totals both ways.

## Build order
1. [x] Private repo, vault checks, commit check, read-only tool list.
2. [ ] Import CSVs, MCP history, crypto and employer stock into a local database.
3. [ ] 2026 report: realized by term, wash sales, carryover range.
4. [ ] Read-only Robinhood client and daily sync. First confirm its login does not disturb Arc's session.
5. [ ] Tailscale web page: carryover used and remaining, against targets. Arc Tower links to it.
6. [ ] Don't-buy-until list for Arc (needs separate approval in Arc).
7. [ ] Check against the 1099s, then TurboTax.

**Done when** the 2026 total reconciles to the broker's raw total with every difference named, and later to the 1099s.
