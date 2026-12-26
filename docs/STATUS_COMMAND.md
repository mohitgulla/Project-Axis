# `!axis` status command

Type `@hermes !axis` in `#project-axis`. Inside a thread Hermes is already in, `!axis` is enough.

- `!axis`: progress, open PRs, what needs the owner and what is next
- `!axis all`: also steps waiting on other steps, and finished steps
- `!axis 2`: one step

It only reads. Open tax items show the topic and who settles them, never the detail or a figure.

## Board
Build steps and owner tasks are cards on the `project-axis` Hermes board.
- Leave cards unassigned. Hermes starts an agent on any ready card that has an assignee.
- Put the card id in the branch name, so the card shows as in progress while its PR is open.
- After the merge: `hermes kanban --board project-axis complete <id> --summary "..."`.
- Owner tasks use the tenant `owner`.
- Never put figures, holdings or account numbers on a card. Tax items stay in the vault's `open_items.csv`.

## Install or update
The plugin belongs to the `axis` profile, so it works only in channels routed to that profile.

    cp -R hermes/plugins/axis-status ~/.hermes/profiles/axis/plugins/
    hermes -p axis plugins enable axis-status --no-allow-tool-override
