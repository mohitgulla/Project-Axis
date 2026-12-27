# Project Axis

Personal finance tracking. Tax is the first module: tax lots, realized gains, wash sales and capital loss carryover.

This repo holds code, rules and made-up test data only. Personal files live outside it, in the folder named by `AXIS_DATA_DIR`.

    make setup    # turns on the pre-commit check and installs dependencies (needs uv and Node)
    make check    # lint, tests, browser tests and the private-data check
    make audit    # known vulnerabilities in the dependencies

Open Axis Tower, the web app, at http://127.0.0.1:4004. The Net Worth and Taxes tabs read the vault; the other tabs show made-up data for now:

    make web
    AXIS_DATA_DIR=~/Axis-Vault uv run python -m axis.tower

Run it as a Mac service for the phone, on the Tailscale address only. It opens at http://mac-mini:4004. Install it only with the owner's approval. Run the same command after a merge to update it; `--uninstall` removes it:

    git fetch && scripts/install_tower.sh

Load the Robinhood activity CSVs into the vault database. It is safe to run again. It prints counts, dates and every event that is still open with the reason. It never prints amounts or tickers:

    AXIS_DATA_DIR=~/Axis-Vault uv run python -m axis.activity

Load the employer stock vests, lots and sales. It is also safe to run again, and never prints share counts, amounts or tickers:

    AXIS_DATA_DIR=~/Axis-Vault uv run python -m axis.employer

Calculate a year's federal and California tax estimate, with each open question shown both ways. It reads `payslips.csv`, `estimate_inputs.csv` and `estimate_questions.csv` from the vault's `tax/<year>/` and writes to `reports/<year>/`. The columns are described in `axis/estimate.py`. It never prints an amount:

    AXIS_DATA_DIR=~/Axis-Vault uv run python -m axis.estimate 2026

Sign in to Robinhood. Only the owner does this, in a browser on the Mac mini, while Arc is not trading. `status` reads the saved login and `check` lists the accounts it can read, by last four digits:

    uv run python -m axis.robinhood_login login
    uv run python -m axis.robinhood_login status
    uv run python -m axis.robinhood_login check

Pull balances, holdings, net worth history and transactions from Copilot Money into a new dated snapshot in the vault:

    AXIS_DATA_DIR=~/Axis-Vault uv run python -m axis.copilot

A Hermes cron job does the same every day at 5:00 am Pacific. It posts in `#project-axis` only when a pull fails or its balances do not add up. Update the installed copy after a merge that changes the pull:

    git fetch && scripts/install_copilot_pull.sh

Create the job once, with the owner's approval:

    hermes -p axis cron create "0 5 * * *" --name axis-copilot-pull --script axis_copilot_pull.py --no-agent --deliver slack:C0CV89Q5F39

Plan: `docs/PLAN.md`. App design: `docs/TOWER_DESIGN.md`. Rules for agents: `AGENTS.md`.
