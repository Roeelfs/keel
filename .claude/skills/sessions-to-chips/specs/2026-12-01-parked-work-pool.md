# Overseer parked-work pool: join new requests to parked work, fuse them into one cut

Founder direction, 2026-11-29: gather refused work, measure each new spec, idea or fix against it, and fuse them,
so "the codebase only changes once we accumulate enough reasons to work on something". The founder approved the
design built here: a pool view, a join verb, fused admits, a judged threshold with visible counts, and a skip for
customer-broken work and money errors.

**After this change, a request that repeats parked or killed work becomes evidence on that item, not new work.**
Each item shows its reasons, tracks and customers; starting it stays a judgment, and one cut covers every request.

## What exists, and what is missing

| Need | What exists | Gap |
|------|-------------|-----|
| A pool of refused work | `admissions.jsonl` keeps every park and kill with `reason` and `revisit_when`, incl. 28 census parks | The index shows parks in a collapsed `details` (`template.html:902`), with no evidence |
| Matching and joining | `request` prints `prior:` for the same ticket (`admit.py:143-144`); `_file` joins a second requester to an open id (`admit.py:145-173`) | Only same ticket, only while `pending` or `timed-out`. Nothing joins a request to a parked or killed item |
| A count and a start rule | None | No item shows how often it came up; no record that one admit covered several requests |
| Room in the writer | `admit.py` | 829 lines, already over the 800-line cap |

## Design

### 1. Module shape: one owner per rule

| Rule | Owner | Notes |
|------|-------|-------|
| The `join` row, `fused`, `skip_pool` and `customer` keys; `joined` state | `admit_schema.validate_row`, `admit_schema.state` | The schema and derived state stay in one file |
| The evidence count for one pool item | `admit_schema.evidence(led, aid)` (new) | Pure. Called by every view and by the join and fused-admit writers. No second counter exists |
| Customer keys | `admit_schema.customer_keys(programs)` (new) | Reads the goal page's `## Customers` section, beside `read_week` |
| The join writer | `admit.join` (new), CLI `admit.py join` | `admit.py` stays the ledger's only writer |
| The fused admit | `admit.decide` and `admit.ruling` | Both compute `fused` under the lock through one helper, `admit._fused(led, aid)` |
| Delivery to joined requesters | `admit._deliver` | One extra recipient set: requesters of every fused request |
| The pool view | `admit_views.pool(led, now, all_=False)` (new), CLI `admit.py pool` | Read-only |
| The role-load block and the page model | `admit_views.admissions_block`, `admit_views.page_model` | Moved from `admit.py`, then changed |

**The split.** `admit_views.py` (new, about 260 lines) takes the read-only views out of `admit.py`:
`admissions_block`, `page_model`, `goal_lines`, `_item`, `_now_lines`, `_capped`, `own_ids`, `_family`,
`_manifests`, `queue_ids`, `standing`, plus the new `pool`. It never imports `admit`. `mine`, `show`, `queue`,
`rulings` and the CLI stay in `admit.py` and import the helpers back. `role_brief` and `state_index` call
`admit_views`. The old definitions are deleted, not copied.

### 2. The ledger rows

Append-only, written by `admit.py` under `admissions.jsonl.lock`, validated strictly. No row is ever edited.

**New verb `join`**, the Overseer's fifth answer to a pending request. The row sits on the request's id. Keys:
`ts`, `id` (the request), `verb`, `session`; `decided_by: overseer` R; `reason` R (one line: why this is the same
work); `into` R (the pool item's id, never the row's own); `customer` O (when the request did not say);
`supersede` O. **`ruling` gains `verdict: join`**, with `into` R and `customer` O; an opening ruling cannot join.

**New optional keys.** `customer` on `request` (`--customer <key>`, §3). `fused` on `admit`, `amend` and a ruling
with verdict `admit` or `amend`: the request ids joined into the item when the decision was written, computed by
the writer, never set by a flag, absent when none. `skip_pool` (`customer-broken` or `money`, §9) on `admit` and a
ruling with verdict `admit` only.

**Derived state.** `join` is a decision verb, so the last-decision *D* rule covers it: *D* a join, or a ruling with
verdict `join`, gives state `joined` and effective verdict `join`, between the verb states and `timed-out` in the
unchanged precedence order. A joined request never times out. `label` prints `joined → <into>`; views that hold
the whole ledger add the target's label and counts.

- `show --id <request>`: `adm-R joined → adm-P (ruled: park; 3 reasons, 2 tracks, 1 customer)`, then every row.
- `show --id <pool item>`: its rows, `evidence: 3 reasons, 2 tracks, 1 customer, 4 requests`, then per joined
  request `- <id> <ticket> <track> [counted | not counted: same ticket | same requester] — <what>`.
- `mine`: `[joined → adm-P]` with P's counts, every week while P is in the pool, then in the week P starts.
- `queue`: a joined id is answered, so it leaves the queue. The target's state never changes on a join.

### 3. What counts as one piece of evidence

`evidence(led, aid)` reads the item's own subject row and every request whose current *D* is a join into `aid`.
A request whose join was superseded, or which was withdrawn, is not in the set. Requests are taken in join order.

- **Reasons.** The item itself is reason 1. A joined request adds one reason when its ticket is new to the set
  **and** its requester has not already added a reason to this item. The requester is the program's fold family
  (`_same_requester` rules), else the session. So a second request on the same ticket adds nothing, from any
  session. A second request from the same session or program adds nothing, on any ticket. Both are still listed.
- **Requests.** Every joined request, counted or not.
- **Tracks.** Distinct `track` values across the item and every joined request, excluding `none`.
- **Customers.** Distinct customer keys across the item and its joined requests; a join's `customer` beats its
  request's. **Last evidence:** the newest join's `ts`, else the item's decision.

**Customer keys never name a customer.** The ledger stores an opaque key matching `^c\d{1,3}$`. The only
key-to-name table is a `## Customers` section on the machine-local, founder-written goal page, one `- c1: <name>`
line each; it is never in this repo. A `--customer` key not on the goal page is refused. Views print counts only.
Fixtures use made-up keys.

### 4. The pool view: `admit.py pool [--all] [--json]`

The pool is every id whose effective verdict is `park` or `kill` and whose state is `parked`, `killed`, or
`ruled` with verdict `park` or `kill`. Joined and withdrawn ids are never pool items.

**One line per item**, at most 160 characters: `- adm-P kind ticket track [NEXT|PARKED|killed] 3 reasons,
2 tracks, 1 customer, 4 requests, last 2d — <what, 60 chars>; revisit when: <60 chars>` (the last part on parks).

**Order.** Reasons, then customers, then tracks, all descending; then last evidence, newest first; then id. The
most evidenced work is read first.

**Size bound.** The default view prints every item with at least one join, every parked item, and every killed
item decided in the last 90 days, up to 80 lines. The rest is one line: `+N more (older kills with no evidence,
or past 80 lines): admit.py pool --all`. `--all` prints every item. The 65 census rows today give 28 lines.

**Killed items take joins.** A join onto a kill says the need came back, so a wrong kill becomes visible. Reopening
follows the existing writer rules: the Overseer supersedes its own kill; a ruled kill needs a founder ruling.

### 5. Join mechanics

```
admit.py join --program overseer --id <request> --into <pool item> --reason "<line>" [--customer <key>] [--supersede "<why>"]
admit.py ruling --id <request> --verdict join --into <pool item> --quote "<founder's words>" --reason "<line>" [--customer <key>]
```

**Who may join.** The Overseer, on a `pending` request, through `decide`'s existing checks: `--program overseer`,
not a requester of the id, refused on `timed-out`, `appealed` and `ruled` ids, `--supersede` to re-answer. The
founder, by ruling, on any non-withdrawn request; that is the only way to join a timed-out request. Both refuse a
target that is not in the pool, a target equal to the request, and an unknown id.

**What the requester receives.** The verdict payload through `_deliver`, or `ledger-only`: `[admission R] joined
into adm-P (<ticket>, ruled: park) by overseer: <reason>; adm-P now has 3 reasons, 2 tracks, 1 customer, 4
requests; this request counted | did not count (<why>); next: stop; you are told when adm-P starts; appeal or
withdraw: admit.py appeal|withdraw --id R …`. A join answers the request, so its deadline no longer applies.

**Undoing a wrong join.** The Overseer re-decides the request with `--supersede "<why>"` (a join into the right
item, or any verdict); the founder does it by ruling; the requester may `appeal` or `withdraw` it (both now accept
`joined`). Then the request's *D* is no longer that join, so it drops out of the item's count. Nothing is edited.

### 6. What the review gate does with a joined review request

`gate_view` resolves the answering id as today (spec 2026-11-30 §3). A joined review request reads `joined`:
`admits` is false, and nothing is filed, since `joined` is not `none`, `pending` or `timed-out`. `_view` gains
`joined: {into, state, label, ticket, reasons, tracks, customers}`, set only in that state.

`stage.stop_lines` gains a `joined` branch, and the review stops. Target in the pool: `admission: R joined into
adm-P (<label>; 3 reasons, 2 tracks, 1 customer): <reason>`, `this review waits with adm-P`, the appeal command
for a requester, and the override line. Target started: `admission: R joined into adm-P, which started (<label>):
this work is adm-P's cut; review adm-P's spec under ticket <ticket>`.

The founder override works unchanged. It writes `ruling --id R --verdict admit`, which replaces the join as *D*,
so R leaves the item's count.

### 7. Fused admit

Starting a pool item is an `admit` or `amend` with `--supersede "<why>"` for an item the Overseer parked or
killed, or a founder `ruling` for a ruled item, census rows included. **Rows written:** one decision row on the
item carrying `fused: [R1, R2, …]`, computed under the lock by `_fused`. Nothing is written on the joined
requests; they stay `joined`, and their target's label now reads `admitted` or `ruled: admit`.

**Who learns.** `_deliver` messages each requester of the item, as today, plus each requester of a fused request,
once per recipient. A fused requester's message reads:
`[admission adm-P] started (admit by <who>) and covers your R1, R2: <reason>; ceiling <ceiling>; next: do not
start these separately; adm-P's owner builds one change`.

**How the cut names them.** The writer prints every fused id with its `what`, and the fused item's spec carries a
`Fuses:` line naming them. Nothing enforces that line: there is no gate on specs.

After the start, the item leaves the pool, and a join onto it is refused. A later request is a new request.

### 8. The threshold rule

There is no number. The Overseer judges, with the counts in front of it in `admit.py pool`, its role-load block and
the index; no code admits at a count. A standing founder threshold policy would be a `Revised:` line on the goal
page, which the Overseer reads and `admit.py` does not parse. This spec sets none.

### 9. What skips the pool

Work broken for a current customer and money errors are admitted at once, never joined. The Overseer runs
`admit.py admit --program overseer --id <id> --skip-pool customer-broken|money --reason "…"` in the turn it sees
the request; the founder's form is `ruling --verdict admit --skip-pool …`. The `skip_pool` key is the record; the
decided list marks it and the weekly report counts it.

### 10. The Overseer's duty change and the index page

`references/overseer.md`:

- "Read only three things" becomes four: the goal page, the week file, the queue and the pool (`admit.py pool`).
- **Read the pool before every decision.** If a queued request is the same work as a pool item, `join` it.
- **Start pool items on evidence.** When the counts justify it, admit the item fused. For a ruled item, census
  rows included, put it to the founder with its counts and relay the answer as a ruling.
- The customer-broken and money bullet names `--skip-pool`. One `## Changes` line; the Overseer re-acks.

`template.html`, Admissions: the parked `details` becomes **Pool**. The top 10 items in pool order are visible,
each with one counts pill (`3 reasons · 2 tracks · 1 customer · 4 requests`), its rank or `killed`, and its revisit
condition; the rest are collapsed. Decided this week marks `joined → adm-P`, `fused N` and `skip: <class>`.

`admissions_block`: the Overseer's block gains `Pool (N), read before deciding:` with the top 10 and `+N more:
admit.py pool`. A manager's `Parked` group becomes `Parked or joined`, with each target's counts.

### 11. Census rows

The 28 census `park` rulings are pool items from day one, with no migration: the pool is derived. A join onto one
is an ordinary `join --into adm-20261129-NNN`. Its evidence starts at 1 reason, the census ticket, plus its track
unless `none`, and no customer. Starting one is a founder ruling, which computes `fused` like any start.

## What is deleted or replaced

| File | Old | Becomes |
|------|-----|---------|
| `scripts/admit.py`, its docstring, `role_brief.py`, `state_index.py` | The read-only views (§1), `_parked_sort`, calls to `admit.admissions_block` and `admit.page_model` | Moved to `admit_views.py`; `_parked_sort` deleted for pool order; callers use `admit_views` |
| `page_model` | Key `parked` (parks only, rank order) | Key `pool` (parks and kills, evidence order, with counts). `parked` is deleted |
| `template.html` | Parked `details` | The Pool list (§10) |
| `admissions_block` | `Parked (N)` group | `Parked or joined (N)`; the Overseer's Pool group |
| `references/overseer.md` | Three reads; the hand-admit bullet | Four reads; two duties; `--skip-pool` |
| `references/manager-contract.md` §Admissions | Verbs and derived states without a join | Adds `join`, `joined`, `pool` and the fused start, in one bullet |
| `spec-review/reference.md` §Admission check | The states table | Adds `joined` |
| `specs/2026-11-29-overseer-admission.md` §3 and §9 | The states table; the parked list on the page | Marked superseded by this spec, one line each |

## Files

```yaml
expected_files:
  - .claude/skills/sessions-to-chips/scripts/admit.py              # join, fused, skip-pool, CLI; views moved out
  - .claude/skills/sessions-to-chips/scripts/admit_schema.py       # join verb, keys, joined state, evidence, customer_keys
  - .claude/skills/sessions-to-chips/scripts/admit_views.py        # new: pool, block, page model, reader helpers
  - .claude/skills/sessions-to-chips/scripts/test_admit.py         # imports follow the move; existing tests pass
  - .claude/skills/sessions-to-chips/scripts/test_admit_pool.py    # new
  - .claude/skills/sessions-to-chips/scripts/role_brief.py
  - .claude/skills/sessions-to-chips/scripts/state_index.py
  - .claude/skills/sessions-to-chips/references/state-viewer/template.html
  - .claude/skills/sessions-to-chips/references/overseer.md
  - .claude/skills/sessions-to-chips/references/manager-contract.md
  - .claude/skills/sessions-to-chips/specs/2026-11-29-overseer-admission.md
  - .claude/skills/spec-review/scripts/stage.py                    # stop_lines joined branch
  - .claude/skills/spec-review/scripts/test_admission_gate.py
  - .claude/skills/spec-review/reference.md
```

## Tests

Stdlib `unittest`, temp programs dirs via `WORK_STATE_PROGRAMS`, a temp goal page with made-up customer keys and a
fake session index, as in `test_admit.py`. Nothing touches the live programs dir. `test_admit_pool.py` (new):

1. `test_1_join_row_requires_into_and_refuses_join_keys_on_other_verbs`.
2. `test_2_join_needs_overseer_a_pending_request_and_a_pool_target_never_itself`.
3. `test_3_joined_request_leaves_the_queue_never_times_out_and_show_prints_the_target`.
4. `test_4_reasons_count_a_ticket_once_and_a_requester_once`.
5. `test_5_tracks_skip_none_and_customers_count_keys_with_join_beating_request`.
6. `test_6_customer_key_not_on_the_goal_page_is_refused`.
7. `test_7_pool_holds_parked_ruled_park_and_killed_in_evidence_order`.
8. `test_8_default_pool_is_bounded_and_all_prints_every_item`.
9. `test_9_join_onto_a_census_ruling_counts_and_only_a_ruling_starts_it`.
10. `test_10_superseded_withdrawn_or_overridden_join_drops_out_of_the_count`.
11. `test_11_requester_may_appeal_or_withdraw_a_join`.
12. `test_12_founder_ruling_joins_a_timed_out_request`.
13. `test_13_fused_admit_records_joined_ids_and_messages_every_requester_once`.
14. `test_14_join_onto_a_started_item_is_refused`.
15. `test_15_skip_pool_only_on_an_admit_and_shown_in_decided`.
16. `test_16_page_model_pool_counts_and_overseer_block_top_ten_within_budget`.
17. `test_17_views_module_never_imports_admit_and_old_definitions_are_gone`.

`test_admission_gate.py` gains `test_22_joined_review_stops_files_nothing_and_names_the_target_counts` and
`test_23_joined_to_a_started_item_stops_and_names_its_ticket`. `test_admit.py` and `test_role_brief.py` pass with
only their imports changed.

## Acceptance

| Deliverable | Proof |
|-------------|-------|
| Code and tests | Parity, as in the phase 2 spec: `python3 -m unittest discover` in `sessions-to-chips/scripts/` and `spec-review/scripts/`, on base and candidate with one interpreter, fails the same ids for the same reasons, and every new test passes. `wc -l admit.py` is under 800 |
| Pool and duty on the live ledger | `admit.py pool` lists the 28 census parks at 1 reason each, no skipped rows; `/manager-role overseer` prints the Pool group and new duties, and the ack re-versions |
| **Live proof** | Through the installed skill path after the merge and pull. A real manager files a real request that repeats a real parked census item. The running `[Manager] Overseer` reads `admit.py pool`, runs `admit.py join --into adm-20261129-NNN`, and sends the payload. The requester's next role load shows `joined → adm-20261129-NNN` with the count. `admit.py show` on the census id lists the join as counted and prints 2 reasons. The index's Pool section, read through `chrome.sh content`, shows the item first with its counts. The pool ticket records both session ids, the skill dir and commit SHA, both ids and their rows, the message receipt, and the index before and after. A run from the worktree is a rehearsal and is labelled so |

## Non-goals

- No gate on specs or builds, and no dispatch hook. Only the existing review gate reads the joined state.
- No similarity score, no embeddings, no new store. Matching is the Overseer reading the pool.
- No automatic admit at any count, and no threshold in code.

## Known limit

Only work that reaches the ledger is gathered: an unrequested idea or a tracker-only park leaves no evidence.

## Ships

| Ship | Scope items | Files and contracts | blockedBy | Dependency |
|------|-------------|---------------------|-----------|------------|
| 1 | The views split, the `join` verb and `joined` state, evidence, the pool view, the fused admit, `skip_pool`, customer keys, the gate's joined branch, the duty and page changes | Everything in §Files; the `join` row (§2), the evidence rule (§3), the `gate` view's `joined` key (§6) | none | none |

One commit series. The verb and the gate's joined branch land together: today's `stop_lines` would print a
joined review as pending.

## Spec-review tier

Light: internal tooling over local files, no gate fired. Customer names stay off the ledger by construction (§3).

## Decisions taken

- The join row sits on the request's id; the target's evidence is derived. No `unjoin` verb: undo is
  `--supersede`, appeal or withdraw.
- The founder may join by ruling, the only path for a timed-out request.
- One reason per new ticket and per new requester; every request is listed.
- Killed items take joins; reopening follows the existing writer rules.
- `fused` is computed by the writer. `skip_pool` is a key on the admit row, not a verb.
- The read-only views move to `admit_views.py` (800-line cap). Pool bounds: 80 lines by default, 90 days for old kills, top 10 in the block and on the page.
- A joined review always stops; a started target names its ticket for the fused spec's own review.

## Founder decisions owed

1. **Customer keys on the goal page.** Recommended: yes. You add `## Customers` with one `- c1: <name>` line per
   current customer; only the opaque key enters the ledger. Without it every customer count stays 0.
2. **Who starts a ruled pool item, census parks included.** Recommended: you, by ruling, after the Overseer puts it
   to you with its counts. They were your decisions, and the writer already refuses an Overseer verdict on a ruled
   id. The alternative is a `Revised:` line letting the Overseer start a census park on evidence alone.
