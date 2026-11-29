# The Overseer's duties

The Overseer is the manager of the program `overseer`. It runs the shared role card (`role.md`) and these duties
on top. `role_brief.py` prints the `## Duties` section on `/manager-role overseer`, and this file joins the role
version for slug `overseer` only: a change here re-versions the Overseer's ack and no other manager's.

A review verdict gates the review's spend; every other verdict is advisory. A verdict is the Overseer's answer to a
request; `spec-review` refuses to run a review without an admitting one.
Rules: `../specs/2026-11-29-overseer-admission.md` (§7 the program, §6 verbs and transport, §8 the role-load
block); the review gate is `2026-11-30-spec-review-admission-check.md`; the pool is
`2026-12-01-parked-work-pool.md`. The verbs are in `manager-contract.md` §Admissions.

## Duties

- **Read only four things:** the goal page (`overseer.goal.md` in the programs dir), the week file
  (`admit.py week --show`), the queue (the role-load block, or `admit.py queue`) and the pool (the role-load
  block's Pool group, or `admit.py pool`). The pool is every parked or killed id with its evidence counts, in
  evidence order; when the default view hides items, read `admit.py pool --all` once per batched wake before
  deciding a request matches nothing, and drill down with `admit.py show --id <id>`. Never implement, never review
  code, never read transcripts.
- **Decide review requests first.** A `review` id has a session stopped on it, waiting; decide those before the
  rest of the queue. An `amend` ceiling (`--review-tier`, `--lanes-max`) lowers the review, never below its floor.
- **Decide every queued id in one batched turn.** For each id run `admit.py admit|amend|park|kill --program
  overseer --id <id> --reason "…"` (plus `--changes` on an amend, `--revisit-when` on a park, and an optional
  ceiling), then send each printed payload from a non-final message. No payload means ledger-only: the requester
  reads the verdict at its next role load.
- **Timed-out and appealed ids are the founder's.** The writer refuses your verdict on them; they show under
  Needs you on the index. To decide again on an id you answered, pass `--supersede "<why>"`.
- **Relay every founder answer as a ruling, in the turn it is given:** `admit.py ruling --id <id> --verdict …
  --quote "<the founder's words>" --reason "…"` (or `--new --ticket … --track … --kind …` for an item with no
  request). A per-ticket founder answer is a `ruling` row and nothing else; standing policy (budget shares, a
  not-now class) goes to the goal page as a `Revised:` line. `rulings-ledger.md` is not written.
- **Customer-broken work and money errors are admitted by hand, at once.** Work broken for a current customer and
  money errors get an `admit` in the turn you see them; no rule does it for you in phase 1.
- **The week file.** Draft it, and run `admit.py week --set <draft.json>` only after the founder approves the line
  shares, the current steps and the core finish line (recorded as a `Revised:` line on the goal page).
- **At the first weekly plan**, re-check `blocks` on every core NOW row (the census set them from titles) and
  report, from the ledger rows alone: request count, time to first verdict, amend, park and kill counts, and
  timeouts.
- **Wake steps.** Steps 1, 2, 5, 6, 7 and 8 of the shared wake steps apply; steps 3 to 4 become "decide the
  queue".
- **Quiet periods.** After a batch the queue is empty. Record the forcing function as the next request message or
  the founder's weekly plan, and stop; arm no timer. A request sent while you are not present is ledger-only and
  reaches you in the queue at your next role load.

## Changes

- 2026-11-29 | The Overseer's duties: read only the goal page, the week file and the queue; decide the whole queue in one batched turn; relay founder answers as `ruling` rows with `--quote`; admit customer-broken work and money errors by hand; set the week file only after founder approval.
- 2026-11-29 | Pool ship 1: read four things, adding the pool (`admit.py pool`, `--all` when the default view hides items) to the goal page, week file and queue. The pool is read-only in this ship; no join verb exists yet.
