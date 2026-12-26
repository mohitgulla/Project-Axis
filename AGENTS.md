# Project Axis: agent rules

Read `docs/PLAN.md` first; it is the plan of record. Real figures, holdings and open tax items are in the vault: start with `$AXIS_DATA_DIR/README.md`, then `tax/<year>/README.md`.

## Private data
- Never put real figures, holdings, account numbers or personal files in this repo, a commit message, a PR or an issue. Tests use made-up data.
- Open the vault only through `axis.vault.open_vault()`. Never edit `library/raw/`.
- Scripts parse files locally and print masked summaries. Show accounts by last four digits only.
- Do not post the vault notes or source files in Slack. New files go straight into `library/raw/`.
- Never skip the pre-commit check. If it blocks something, remove the data.

## Robinhood
- Read only: no orders, cancels or exercises. Pass every tool name through `require_read` before the request.
- Adding a tool to `READ_TOOLS` needs the owner's approval.
- Leave Project Arc's code, login and guard alone. Arc and Axis do not depend on each other: no shared data, no links, nothing sent to Arc.

## Tax figures
- Code calculates every figure; a model never does. Use `Decimal` and New York dates.
- Put tax calculations in `axis/tax/`. `make check` requires a test for every branch there. Add randomized tests (`hypothesis`) for rules that must always hold.
- Only the modules listed in `tests/test_boundaries.py` may use the network or the clock. Calculations take dates as inputs.
- Label estimates as estimates. Show judgement calls both ways and leave the decision to the tax preparer.
- Name the cause of every difference between sources, or list it as open.

## Database
- Change a table by adding a step to `axis/migrations.py`. Never edit a merged step.
- Imports must be safe to run again.

## Workflow
- `make check` must pass. Work on a branch and open a PR; the owner approves merges.
- Every PR belongs to a card on the `project-axis` board, which feeds `!axis`. End the PR description with `Card: <id>`. Rules: `docs/STATUS_COMMAND.md`.
