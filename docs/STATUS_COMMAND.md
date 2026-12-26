# `!axis` status command

Type `@hermes !axis` in `#project-axis`. Inside a thread Hermes is already in, `!axis` is enough.

- `!axis`: build progress, open PRs, what is next, tickets for the owner and tickets waiting on others
- `!axis all`: also every step with its cards and their PRs
- `!axis 2`: one step with its cards
- `!axis 2.1`: one card

It only reads. Every row is a card on the board. Tax tickets take their topic and who settles them from the vault, never the detail or a figure.

## Board
The steps in `docs/PLAN.md`, the cards under them and the owner's tasks are on the `project-axis` Hermes board.
- Title cards `Step 2.1 · Name`, so they group under step 2. A step closes after its cards.
- Leave cards unassigned. Hermes starts an agent on any ready card that has an assignee.
- Set the tenant on every new card: `build` for build work, `owner` for everything else. Without one, a card copies its parent's.
- `owner` tickets never count in build progress. Make one `ready` when the owner can act now, or `blocked` with a comment saying what it waits for. Link it to a build card only if that card really cannot finish without it.
- Never put figures, holdings or account numbers on a card.
- Each open row in the vault's `open_items.csv` has an `owner` ticket titled `Tax 2026 #3 · Plain name`, with no ticker or figure. The vault row stays the record. `!axis` says when a ticket is missing or its row is settled.

## PRs
- Every PR belongs to a card. End its description with `Card: <id>`, and put the id in the branch name: `feat/<id>-name`.
- `!axis` reads PRs from GitHub and shows them on their card. The card is in review while a PR is open, or in progress while it is a draft.
- After the merge: `hermes kanban --board project-axis complete <id> --summary "PR <number>: ..."`. Close the card only when all its work is merged.

## Install or update
The plugin belongs to the `axis` profile, so it works only in channels routed to that profile.

    cp -R hermes/plugins/axis-status ~/.hermes/profiles/axis/plugins/
    hermes -p axis plugins enable axis-status --no-allow-tool-override
