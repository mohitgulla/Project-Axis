# Project Axis: agent rules

Read `docs/PLAN.md` first; it is the plan of record. Real figures, holdings and open tax items are in the vault: start with `$AXIS_DATA_DIR/README.md`, then `tax/<year>/README.md`.

## Decisions
- If a card needs a decision that `docs/PLAN.md` does not cover, stop and ask on the card. Do not pick a default.
- Record a decision in section 12 of the plan, with its reason. Update every rule it changes, here and in the plan, in the same PR.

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
- One card, one branch, one PR. Start from the latest `main`, after the PRs the card depends on have merged.
- `make check` must pass. Never force-push.
- Never merge without the owner's approval. When he replies "Approved" to a PR, merge the commit he approved: `gh pr merge <number> --merge --match-head-commit <sha>`. CI must have passed on it. If commits were added after he approved, ask again.
- Do not merge while a check on `main` is failing, unless the PR is the fix.
- Every code change has tests. Tests pass in fixed dates and never depend on today's date.
- Also run the change for real before asking for a merge. For anything that reads or writes the vault, use a private copy outside every repo, then delete it. The PR gives counts and pass or fail only.
- A skipped test is not a pass. Say what was not checked.
- Every PR belongs to a card on the `project-axis` board, which feeds `!axis`. End the PR description with `Card: <id>`. Rules: `docs/STATUS_COMMAND.md`.
