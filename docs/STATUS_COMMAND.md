# `!axis` status command

Type `@hermes !axis` in `#project-axis`. Inside a thread Hermes is already in, `!axis` is enough.

- `!axis`: progress, open PRs, what needs the owner and what is next
- `!axis all`: also every step with its cards and their PRs
- `!axis 2`: one step with its cards
- `!axis 2.1`: one card

It only reads. Open tax items show the topic and who settles them, never the detail or a figure.

## Board
The steps in `docs/PLAN.md`, the cards under them and the owner's tasks are on the `project-axis` Hermes board.
- Title cards `Step 2.1 · Name`, so they group under step 2. A step closes after its cards.
- Leave cards unassigned. Hermes starts an agent on any ready card that has an assignee.
- Set the tenant on every new card: `owner` for tasks only the owner can do, `build` for the rest. Without one, a card copies its parent's.
- Never put figures, holdings or account numbers on a card. Tax items stay in the vault's `open_items.csv`.

## PRs
- Every PR belongs to a card. End its description with `Card: <id>`, and put the id in the branch name: `feat/<id>-name`.
- `!axis` reads PRs from GitHub and shows them on their card. The card is in progress while a PR is open.
- After the merge: `hermes kanban --board project-axis complete <id> --summary "PR <number>: ..."`. Close the card only when all its work is merged.

## Install or update
The plugin belongs to the `axis` profile, so it works only in channels routed to that profile.

    cp -R hermes/plugins/axis-status ~/.hermes/profiles/axis/plugins/
    hermes -p axis plugins enable axis-status --no-allow-tool-override
