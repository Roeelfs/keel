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
- **Classify urgency first, before you read the pool for a match.** Work broken for a current customer and money
  errors skip the pool: admit them at once and never join them. A pending id: `admit.py admit --program overseer
  --id <id> --skip-pool customer-broken|money --reason "…"`. A timed-out, appealed or founder-controlled id: put it
  to the founder at once and relay the answer as `ruling --verdict admit --skip-pool …` with the founder's quoted
  words. A review stopped by a standing census park: `ruling --new --kind review --skip-pool …` (the park stands).
  The writer refuses `--skip-pool` on an id that was ever a pool item: starting one is a fused start.
- **Then join a request that repeats pool work.** When a pending request is the same work as a pool item, answer
  it with `admit.py join --program overseer --id <request> --into <pool item> --reason "<why it is the same
  work>"` (optional `--customer <key>` from the goal page's `## Customers` section) and send the printed payload.
  The request becomes evidence on the item: it stops, and its requester is told when the item starts (a request an
  earlier start already covered is told it gets no second message). The writer refuses a target that is not in the
  pool, the request itself, an id with no request row, a request that is a pool item with members, a request the
  Overseer filed (by program or session), and a review of the target's own ticket (decide that one through the
  gate). Undo a wrong join with `--supersede "<why>"`; a founder-ruled join changes only by ruling.
- **Start items on evidence.** No count starts an item; judge with the counts in front of you. Start an item you
  control with `admit.py admit|amend --program overseer --id <item> --supersede "<why>" --owner <program>
  --cut-ticket <ticket> --cut "<the one cut>"`: the row records every member in `fused`, the owner must resolve to
  one terminal program (settle ownership through the coordination flow first), the cut ticket must not be the
  ticket of a fused review request (its gate would stop at that joined request), and each destination gets one
  message listing every id it covers. A founder-controlled item (every census park) goes to the founder with its
  counts; relay a yes as `ruling --verdict admit --owner … --cut-ticket … --cut …`. The owner then runs
  `stage.py why-gate --ticket <cut ticket>`, which files the review request you decide.
- **Standing admission.** When the founder says to admit everything, run `admit.py standing --program overseer --set
  --quote "<the founder's words>"`: each request is then admitted as filed when it is made, and the queue shows one
  note while it is on. Decide what was already queued yourself. It never re-decides an answered id. When the founder
  takes it back, run `admit.py standing --program overseer --clear`.
- **Decide review requests first.** A `review` id has a session stopped on it, waiting; decide those before the
  rest of the queue. An `amend` ceiling (`--review-tier`, `--lanes-max`) lowers the review, never below its floor; `--legal-lane yes` keeps the legal auditor and `--falsifiers-max` caps the falsifier batches.
- **Admit every review, re-review and fix round on its own request, with a lane cap.** A build verdict covers no
  review, and carries ONE fix lane (founder 2026-12-08), recorded as a `lane` row at launch. Any further fix round
  files `--kind fix`; `spawn-lane.sh` refuses a `Role: fix` lane without an admitted `fix` or `review` id or an
  unspent build.
- **Never raise a review's tier or lane count** unless the request quotes a floor domain from the `spec-review`
  skill's Tier list (`spec-review/SKILL.md`); record that quote in the verdict's `--reason`. Context re-read, not
  output, is the cost: review lanes were 15% of a measured week's Claude usage.
- **Bound every review's depth.** Admit a re-review only as `stage.py prepare --prior <archived run dir>` (the
  skill then picks fix-verify or delta), and state a falsifier cap and the total lane count in every review
  verdict (`--changes` or `--reason`). An uncapped falsifier wave ran 59 lanes on one review.
- **Decide every queued id in one batched turn.** For each id run `admit.py admit|amend|park|kill|join --program
  overseer --id <id> --reason "…"` (plus `--changes` on an amend, `--revisit-when` on a park, `--into` on a join,
  and an optional ceiling), then send each printed payload from a non-final message. No payload means ledger-only: the requester
  reads the verdict at its next role load.
- **Timed-out and appealed ids are the founder's.** The writer refuses your verdict on them; they show under
  Needs you on the index. To decide again on an id you answered, pass `--supersede "<why>"`.
- **Relay every founder answer as a ruling, in the turn it is given:** `admit.py ruling --id <id> --verdict …
  --quote "<the founder's words>" --reason "…"` (or `--new --ticket … --track … --kind …` for an item with no
  request; `--verdict join --into <pool item>` joins, and is the only way to join a timed-out request). A per-ticket founder answer is a `ruling` row and nothing else; standing policy (budget shares, a
  not-now class) goes to the goal page as a `Revised:` line. `rulings-ledger.md` is not written.
- **The week file.** Draft it, and run `admit.py week --set <draft.json>` only after the founder approves the line
  shares, the current steps and the core finish line (recorded as a `Revised:` line on the goal page).
- **At the first weekly plan**, re-check `blocks` on every core NOW row (the census set them from titles) and
  report, from the ledger rows alone: request count, time to first verdict, amend, park and kill counts, and
  timeouts. Each weekly report also counts joins, fused starts and each skip class (`customer-broken`, `money`)
  from the decision rows.
- **Wake steps.** Steps 1, 2, 5, 6, 7 and 8 of the shared wake steps apply; steps 3 to 4 become "decide the
  queue".
- **Record Claude usage each turn.** Call `get_usage` and pipe its JSON to `scripts/record_claude_usage.py --account <the account email, or the claude:<label> pool id lane_pool prints>` (until a native Claude usage reader exists). A reading older than 30 minutes still routes, as a lower bound, until its window resets.
- **Quiet periods.** After a batch the queue is empty. Record the forcing function as the next request message or
  the founder's weekly plan, and stop; arm no timer. A request sent while you are not present is ledger-only and
  reaches you in the queue at your next role load.

## Changes

- 2026-11-29 | The Overseer's duties: read only the goal page, the week file and the queue; decide the whole queue in one batched turn; relay founder answers as `ruling` rows with `--quote`; admit customer-broken work and money errors by hand; set the week file only after founder approval.
- 2026-11-29 | Pool ship 1: read four things, adding the pool (`admit.py pool`, `--all` when the default view hides items) to the goal page, week file and queue. The pool is read-only in this ship; no join verb exists yet.
- 2026-11-29 | Pool ship 2: classify urgency first and admit customer-broken work and money errors with `--skip-pool` (the hand-admit bullet is gone); join a request that repeats pool work (`admit.py join`); start items on evidence with `--owner`, `--cut-ticket` and `--cut`, and put founder-controlled items to the founder with their counts; the weekly report counts joins, fused starts and both skip classes.
- 2026-11-30 | Reviews, re-reviews and fix rounds each need their own admitted request with a lane cap (a build verdict covers neither; fix rounds file `--kind fix`); never raise a review's tier or lane count unless the request quotes a floor domain, recorded in the reason.
- 2026-11-30 | Bound every review's depth: a re-review is admitted only with `--prior` (fix-verify or delta), and every review verdict states a falsifier cap and the total lane count (founder 2026-11-30).
- 2026-12-22 | Standing admission: `admit.py standing --set --quote` admits every new request as filed until `--clear` (founder "we need to admit everything, no gating anything for now").
