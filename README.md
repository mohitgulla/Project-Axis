# Project Axis

Personal finance tracking. Tax is the first module: tax lots, realized gains, wash sales and capital loss carryover.

This repo holds code, rules and made-up test data only. Personal files live outside it, in the folder named by `AXIS_DATA_DIR`.

    make setup    # turns on the pre-commit check and installs dependencies
    make check    # lint, tests and the private-data check

Load the Robinhood activity CSVs into the vault database. It is safe to run again. It prints counts, dates and every event that is still open with the reason. It never prints amounts or tickers:

    AXIS_DATA_DIR=~/Axis-Vault uv run python -m axis.activity

Load the employer stock vests, lots and sales. It is also safe to run again, and never prints share counts, amounts or tickers:

    AXIS_DATA_DIR=~/Axis-Vault uv run python -m axis.employer

Plan: `docs/PLAN.md`. Rules for agents: `AGENTS.md`.
