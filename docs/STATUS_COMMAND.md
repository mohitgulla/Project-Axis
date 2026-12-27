# `!axis` status command

Type `@hermes !axis` in `#project-axis`. Inside a thread Hermes is already in, `!axis` is enough.

- `!axis`: build progress, open PRs, what is next, and open tickets with who or what each is waiting on
- `!axis all`: also every step with its cards and their PRs
- `!axis 2`: one step with its cards
- `!axis 2.1`: one card

It only reads. Every row is a card on the board. Tax tickets take their topic and who settles them from the vault, never the detail or a figure.

## Board
The steps in `docs/PLAN.md`, the cards under them and the owner's tasks are on the `project-axis` Hermes board.
- Title cards `Step 2.1 · Name`, so they group under step 2. A step closes after its cards.
- Leave cards unassigned. Hermes starts an agent on any ready card that has an assignee, and the gatekeeper sets it when it is a card's turn.
- Add a line `Start: by hand, <reason>` to a card that needs the owner, or that someone is working on outside the queue. The gatekeeper never starts it. Once it is ready, `!axis` lists it as held with its latest comment or that reason, and the gatekeeper asks the owner once.
- When the owner has answered, add the answers to the card and remove the line, and the card starts on its own. To work on it by hand instead, claim it, so it shows as in progress and holds the queue: `hermes kanban --board project-axis claim <id> --ttl 604800`. When its PR is open, block it so the next card can start: `block <id> "waiting for the owner to merge PR <number>"`.
- Set the tenant on every new card: `build` for build work, `owner` for everything else. Without one, a card copies its parent's.
- `owner` tickets never count in build progress. Make one `ready` when the owner can act now, or `blocked` with a comment that reads well after "waiting on". Link it to a build card only if that card really cannot finish without it.
- Never put figures, holdings or account numbers on a card.
- Each open row in the vault's `open_items.csv` has an `owner` ticket titled `Tax 2026 #3 · Plain name`, with no ticker or figure. The vault row stays the record. `!axis` says when a ticket is missing or its row is settled.

## PRs
- Every PR belongs to a card. End its description with `Card: <id>`, and put the id in the branch name: `feat/<id>-name`.
- `!axis` reads PRs from GitHub and shows them on their card. The card is in review while a PR is open, or in progress while it is a draft.
- The gatekeeper closes the cards it started. For any other card, after the merge: `hermes kanban --board project-axis complete <id> --summary "PR <number>: ..."`. Close the card only when all its work is merged.

## Automatic start
The owner's approval is the gate: he merges the PR, or replies "Approved" in its thread and the agent there merges it. One card is worked on at a time, highest priority first. The gatekeeper starts it by assigning it to `axis`. The next card does not wait for that approval.
- A card starts when it is `ready`, everything it depends on is done and merged, and no other card is being worked on. PRs waiting for approval and cards waiting for an answer do not hold it, so several PRs can be open at once.
- The agent working on the card opens a PR and stops. The next card that does not depend on it starts within a few minutes. After the merge the gatekeeper closes the card, which frees the cards that depend on it.
- A card marked done without a PR holds the queue and is flagged.
- When an agent needs an answer, the gatekeeper posts its question. Add the answer as a comment, then `hermes kanban --board project-axis unblock <id>`. Do the same for changes to an open PR.
- Hermes runs one agent at a time across all boards, so an Axis card can wait for an Arc card, and the other way round.
- To pause, run `hermes -p axis cron pause <job id>`. A card already started keeps going.

## Gatekeeper
`hermes/scripts/axis_board_gatekeeper.py` runs on a schedule, without a model, and posts in `#project-axis` only when something changed.
- Opens one thread per unfinished build card as soon as the card is on the board, so planned work is visible up front. Step cards that have cards under them and owner tasks get none.
- Posts one short update in the channel when tickets are added, a card starts or is done, or a PR opens, merges or closes.
- Asks the owner once about a held card: a flag in the channel, and the card's text in its thread.
- Posts in the thread when a PR opens, merges or closes, and marks the thread when the card is done.
- Flags once: a PR with no card, a card marked done with an open PR, a PR whose card still needs other cards, a card with an assignee that should not start on its own, and a started card that is stuck.
- Flags a check that is failing on `main`, once per failure.
- Never merges a PR. It changes the board only to start and close cards. It sees PRs in this repo only, so Arc PRs do not appear.
- After five failed runs in a row it says so once.

## Install or update
The plugin belongs to the `axis` profile, so it works only in channels routed to that profile.

    cp -R hermes/plugins/axis-status ~/.hermes/profiles/axis/plugins/
    hermes -p axis plugins enable axis-status --no-allow-tool-override

The gatekeeper uses the plugin's code, so install the plugin first. Try it with `--dry-run`, which sends and changes nothing:

    mkdir -p ~/.hermes/profiles/axis/scripts
    cp hermes/scripts/axis_board_gatekeeper.py ~/.hermes/profiles/axis/scripts/
    python3 ~/.hermes/profiles/axis/scripts/axis_board_gatekeeper.py --dry-run
    hermes -p axis cron create "every 2m" --name axis-board-gatekeeper --script axis_board_gatekeeper.py --no-agent --deliver slack:C0CV89Q5F39
