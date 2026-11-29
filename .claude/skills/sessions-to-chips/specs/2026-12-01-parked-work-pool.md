# Overseer parked-work pool: join new requests to parked work, fuse them into one cut

Founder direction, 2026-11-29: gather refused work, measure each new spec, idea or fix against it, and fuse them,
so "the codebase only changes once we accumulate enough reasons to work on something". The founder approved the
design built here: a pool view, a join verb, fused starts, a judged threshold, and a skip for urgent work.

**After this change, a request that repeats parked or killed work becomes evidence on that item, not new work.**
Each item shows its reasons, tracks and customers; starting it stays a judgment, and one cut covers every request.

## What exists, and what is missing

| Need | What exists | Gap |
|------|-------------|-----|
| A pool of refused work | `admissions.jsonl` keeps every park with `reason` and `revisit_when` and every kill with `reason`, incl. 28 census parks | The index shows parks in a collapsed `details` (`template.html:902`), with no evidence |
| Matching and joining | `request` prints `prior:` for the same ticket (`admit.py:143-144`); `_file` joins a second requester to an open id (`admit.py:145-173`) | Only same ticket, only while `pending` or `timed-out`. Nothing joins a request to a parked or killed item |
| A count and a start rule | None | No item shows how often it came up; no record that one start covered several requests |
| Room in the writer | `admit.py` | 829 lines, already over the 800-line cap |

## Design

### 1. Module shape: one owner per rule

| Rule | Owner | Notes |
|------|-------|-------|
| The `join` row, the new keys, the `joined` state, the authority rule | `admit_schema.validate_row`, `admit_schema.state`, `admit_schema.controller` (new) | Schema and derived state stay in one file |
| Membership of a request in a pool item | `admit_schema.member(led, rid, pid)` (new) | The only membership predicate. `evidence` and `_fused` both call it |
| The evidence count | `admit_schema.evidence(led, world, aid)` (new) | Pure over its inputs. Every view and writer calls it. No second counter exists |
| The join writer | `admit.join` (new), CLI `admit.py join` | `admit.py` stays the ledger's only writer |
| The fused start, delivery | `admit.decide`, `admit.ruling`, `admit._deliver` | `fused` comes from `admit._fused(led, aid)` under the lock (§7) |
| The pool view | `admit_views.pool(led, world, now, all_=False)` (new), CLI `admit.py pool` | Read-only |
| Role-load block, page model | `admit_views.admissions_block`, `admit_views.page_model` | Moved from `admit.py`, then changed |

**The split.** `admit_views.py` (new, about 280 lines) takes the read-only views out of `admit.py`:
`admissions_block`, `page_model`, `goal_lines`, `_item`, `_now_lines`, `_capped`, `own_ids`, `_family`,
`_manifests`, `queue_ids`, `standing`, plus the new `pool`. It never imports `admit`. `mine`, `show`, `queue`,
`rulings` and the CLI stay in `admit.py` and import the helpers back. `role_brief` and `state_index` call
`admit_views`. The old definitions are deleted, not copied. `admit_schema.customer_keys(programs)` (new) reads the
goal page beside `read_week` (§10).

### 2. The ledger rows

Append-only, written by `admit.py` under `admissions.jsonl.lock`, validated strictly. No row is ever edited. A
malformed row still makes every writer refuse (`refuse_writes`), as today.

**New verb `join`**, the Overseer's fifth answer to a pending request. The row sits on the request's id. Keys:
`ts`, `id` (the request), `verb`, `session`; `decided_by: overseer` R; `reason` R (one line: why this is the same
work); `into` R (the pool item's id, never the row's own); `customer` O; `supersede` O. **`ruling` gains
`verdict: join`**, with `into` R and `customer` O; an opening ruling cannot join. A join's `customer` overrides
its request's, whether or not the request named one.

**New optional keys.** `customer` on `request` (`--customer <key>`, §10). On a start (`admit`, `amend`, or a
ruling with verdict `admit` or `amend`): `fused`, the ids `_fused` returned, computed by the writer, never set by a
flag, absent when empty; and, when `fused` is present, `owner` R (one terminal program) and `cut_ticket` R, with
`ceiling.cut` R. `skip_pool` (`customer-broken` or `money`, §9) on `admit` and a ruling with verdict `admit` only.

**Derived state.** `join` is a decision verb, so the last-decision *D* rule covers it: *D* a join, or a ruling with
verdict `join`, gives state `joined` and effective verdict `join`, between the verb states and `timed-out` in the
unchanged precedence order. A joined request never times out. `appeal` and `withdraw` accept `joined`; an appeal
sets state `appealed` and leaves *D* the join. `label` prints `joined → <into> (by overseer)` or `(ruled)`.

**Authority comes from the controlling row.** `controller(rows)` is *D*'s `decided_by`, or `founder` when *D* is a
ruling. Under the lock, every Overseer mutation (join, admit, amend, park, kill, with or without `--supersede`)
refuses when *D* is a ruling, whatever state the id displays. Only `ruling` changes a founder-controlled id.

**Every surface that lists the verbs gains `join`:** `DECISIONS`, `STATE_OF`, `_doorbell_overseer`'s decide line,
`_view.ruling_cmd`, `_item.command`, the Overseer's batch instructions, and the CLI help. A `ruling: join` is a
standing ruling, so `standing` and `rulings` list it like any other. The `_file` receipt `filed: "joined"` keeps
its meaning, "added as a requester to an open id", and is documented as distinct from `state: "joined"`.

**Views.** Views that hold the whole ledger print a joined id with its target's label and counts. `queue`
drops a joined id, since it is answered; the target's state never changes on a join.

- `show --id <pool item>`: its rows, the deciding actor, its reason and revisit condition, `evidence: …`, then per
  joined request `- <id> <ticket> <track> [counted | not counted: same ticket | same requester] — <what>`.

### 3. Membership and evidence

**Membership.** `member(led, R, P)` holds when R's state is `joined`, *D* on R is a join into P, and no earlier
start row on P lists R in `fused`. Appealed and withdrawn requests are out. Membership never follows a chain: if
P is later joined into Q, P's members stay P's and add nothing to Q.

**One snapshot per calculation.** `evidence(led, world, aid)` uses the caller's `World`, built once per command or
render, and takes requests in ledger line order, never by `ts`. Each render builds evidence and the reverse index
from `fused` ids to requesters in one pass.

- **Reasons.** The item holds reason 1, owned by its own requesters (none for a census ruling). A member adds one
  reason when its ticket is new to the set **and** none of its requesters already holds a reason. A requester is
  the program's current fold family (`_same_requester` rules), else the session. A member with several `request`
  rows adds at most one reason and counts all its requesters. **Requests** counts every member, counted or not.
- **Tracks.** Distinct `track` values across the item and every request row of every member, excluding `none`.
- **Customers.** Distinct keys across the item and its members' request rows, a join's key overriding. Members
  and an item with no key print as unknown: `1 customer (+2 unknown)`.
- **Last evidence.** The newest member's join `ts`, else the item's decision.

### 4. The pool view: `admit.py pool [--all] [--json]`

The pool is every id whose effective verdict is `park` or `kill` and whose state is `parked`, `killed`,
`appealed`, or `ruled` with verdict `park` or `kill`. Joined and withdrawn ids are never pool items. A join onto
a kill says the need came back, so a wrong kill becomes visible; reopening follows the writer rules.

**One line per item**, at most 160 characters: `- adm-P kind ticket track [NEXT|PARKED|killed] 3 reasons,
2 tracks, 1 customer, 4 requests, last 2d — <what, else the decision reason, 50 chars>; revisit: <40>` (the last
part on parks). The header names the drill-down: `details: admit.py show --id <id>`. **Order:** reasons, then
customers, then tracks, all descending; then last evidence, newest first; then id.

**Size bound.** The default view keeps every item with a member, every parked item, and every kill decided in the
last 90 days, then cuts at 80 lines after ordering. One line counts what it hid by class: `+N more (K older kills,
M past 80 lines): admit.py pool --all`. An empty pool prints `Pool (0)`. The 65 census rows today give 28 lines.
The default view is for triage: before deciding a request matches nothing, the Overseer reads `pool --all` once
per batched wake whenever the default view hid anything.

**`--json`** prints `{"ok": true, "items": [...], "hidden": N}`; each item carries only `id`, `kind`, `ticket`,
`track`, `state`, `reasons`, `tracks`, `customers`, `unknown_customers`, `requests` and `last`.

### 5. Join mechanics

```
admit.py join --program overseer --id <request> --into <pool item> --reason "<line>" [--customer <key>] [--supersede "<why>"]
admit.py ruling --id <request> --verdict join --into <pool item> --quote "<founder's words>" --reason "<line>" [--customer <key>]
```

**Who may join.** The Overseer, on a `pending` request, through `decide`'s checks: `--program overseer`, not a
requester of the id, refused on `timed-out`, `appealed` and founder-controlled ids, `--supersede` to re-answer. The
founder, by ruling, on any non-withdrawn request; that is the only way to join a timed-out request.

**What the writer refuses,** reading the ledger inside the lock that covers the append: a target not in the pool
at that read, a target equal to the request, an unknown id, a request that is itself a pool item with members, and
a `review` request whose ticket equals the target's ticket. That last join would send the review gate back to
the same request after the start; such a review is decided through the gate directly.

**What the requester receives.** The verdict payload through `_deliver`, or `ledger-only`: `[admission R] joined
into adm-P (<ticket>, ruled: park) by overseer: <reason>; adm-P now has 3 reasons, 2 tracks, 1 customer, 4
requests; this request counted | did not count (<why>); next: stop; you are told when adm-P starts; appeal or
withdraw: admit.py appeal|withdraw --id R …`. A join answers the request, so its deadline no longer applies.

**Undoing a wrong join.** The Overseer re-decides with `--supersede "<why>"` when it controls the join; the founder
does it by ruling; the requester may `appeal` or `withdraw`. Each takes R out of membership, so it drops from all
four counts and from any later `fused`. Nothing is edited.

### 6. What the review gate does with a joined review request

`gate_view` resolves the answering id as today (spec 2026-11-30 §3). A joined review request reads `joined`:
`admits` is false, and nothing is filed, since `joined` is not `none`, `pending` or `timed-out`. `_view` gains
`joined: {into, by, state, label, ticket, reasons, tracks, customers}`, set only in that state.

`stage.stop_lines` gains a `joined` branch, and the review stops at `why-gate` and at `prepare --prior` alike.
Target in the pool: `admission: R joined into adm-P (<label>; 3 reasons, 2 tracks, 1 customer): <reason>`,
`this review waits with adm-P`, the appeal command for a requester, and the override line. Target started:
`admission: R joined into adm-P, started by <who>; owner <owner>, cut ticket <cut_ticket>`. The founder override
works unchanged: its `ruling --id R --verdict admit` replaces the join as *D*, so R leaves membership.

### 7. Fused start

Starting a pool item is an `admit` or `amend` with `--supersede "<why>"` on an item the Overseer controls, or a
founder `ruling` on a founder-controlled item, census rows included. **The row:** one decision on the item with
`fused: [R1, R2, …]` from `_fused` (every current member), `owner`, `cut_ticket` and `ceiling.cut`. Nothing is
written on the members; they stay `joined`.

**The owner is resolved before anything is announced.** `--owner <program>` must resolve through `_owner` to one
terminal program. If it does not, the writer refuses, and the Overseer settles ownership through the
coordination flow first.

**The review is admitted through the existing gate.** The owner runs `stage.py why-gate --run <run> --spec <fused
spec> --root <root> --ticket <cut ticket> --track <track>`, which files a review request on the cut ticket or finds
a qualifying admission or census ruling there; the Overseer decides it, and the owner reruns. The fused spec
carries an unenforced `Fuses:` line naming every fused id.

**Who learns.** `_deliver` resolves each requester of the item and of every fused request (and, for a census item
with no requester, the programs binding its ticket) to a destination first, then deduplicates destinations. Each
destination gets one message listing every covered id: `[admission adm-P] started (admit by <who>) and covers
your R1, R2: <reason>; owner <owner>; cut ticket <cut_ticket>; ceiling <ceiling>; next: do not start these
separately`.

**A missed start is found at the next role load.** The reverse index maps each start's `fused` ids to their
requesters through current fold families, session-only requesters included. A manager's block shows a `Covered by
a start (N)` group, and `mine --all` lists the same ids, for as long as the covering start is the item's *D*,
across week boundaries, each with `admit.py show --id <P>` to drill down.

**After a start.** The item leaves the pool, and a join onto it is refused. `fused` is the historical record of
who a start covered and who was told; views print each fused request's current state beside it, and a fused
request withdrawn later is never messaged again. An item parked again re-enters the pool at its own reason plus
members joined after the start; ids in an earlier `fused` never count again or get a second message.

### 8. The threshold rule

There is no number. The Overseer judges with the counts in front of it; no code starts an item at a count. A
founder threshold policy would be a `Revised:` line on the goal page, which `admit.py` does not parse. None is set.
The counts rank the pool; they do not prove value. The bake measures avoided cuts, lanes, spend and wait.

### 9. What skips the pool

Work broken for a current customer and money errors are admitted at once, never joined. The Overseer classifies
urgency **before** it reads the pool for a match.

- **Pending id:** `admit.py admit --program overseer --id <id> --skip-pool customer-broken|money --reason "…"`.
- **Timed-out, appealed or founder-controlled id:** the Overseer puts it to the founder at once, and relays the
  answer as `ruling --verdict admit --skip-pool …` with the founder's quoted words.
- **A review stopped by a standing census park:** `ruling --new --kind review --skip-pool …`; the park stands.
- **The gate's override:** `why-gate --admission-override` accepts `--skip-pool <class>` and carries it into its
  ruling and receipt. The requester reruns the checkpoint that stopped.

The writer refuses `skip_pool` on an id that was ever a pool item: starting one is a fused start. The `skip_pool`
key is the record. The decided list marks it, and the weekly report counts each class from the decision rows.

### 10. Customer keys and disclosure

The ledger stores an opaque key matching `^c[1-9]\d{0,2}$`, with no leading zero. The only key-to-name table is a
`## Customers` section on the machine-local, founder-written goal page, one `- c1: <name>` line each; it is never
in this repo. `customer_keys` returns the set of valid keys and never a name. A `--customer` key not on the page is
refused, as is any key when the page or its section is missing; no refusal contains a name. A key later removed
from the page still counts: views count ledger keys and never re-check the page.

**Where a key may appear:** the ledger, `show --id` and `show --json`. Every other output prints counts only:
`pool` and `pool --json`, the page JSON and HTML, the role-load block, receipts, messages, refusals and the weekly
report. Fixtures use made-up keys and a made-up name.

### 11. The Overseer's duty change and the index page

`references/overseer.md`:

- "Read only three things" becomes four: the goal page, the week file, the queue and the pool (ship 1).
- Classify urgency first (§9); then join a request that matches a pool item (§4, §5); start items on evidence,
  and put founder-controlled ones to the founder with their counts (§7). The weekly report counts joins, fused
  starts and both skip classes (ship 2). One `## Changes` line per ship; the Overseer re-acks.

`template.html`, Admissions: the parked `details` becomes **Pool**, read from the page payload's `pool` key on
first render and on every reload, like the other admissions keys. The top 10 items in pool order are visible, each
with one counts pill (`3 reasons · 2 tracks · 1 customer · 4 requests`), its rank or `killed`, and its revisit
condition; the rest are collapsed. Decided this week marks `joined → adm-P`, `fused N` and `skip: <class>`.

`admissions_block`: the Overseer gains `Pool (N), read before deciding:` (top 10, `+N more: admit.py pool --all`).
A manager's `Parked` becomes `Parked or joined` with each target's counts, plus `Covered by a start` (§7).

### 12. Census rows

The 28 census `park` rulings are pool items from day one, with no migration: the pool is derived. A join onto one
is an ordinary join. Its evidence starts at 1 reason, its track unless `none`, and no customer. Starting one is a
founder ruling, which computes `fused` like any start.

## Rollout

Every ledger reader must understand a row shape before the first such row is appended: an older `gate` refuses
the whole ledger on an unknown row, blocking unrelated reviews. So the change ships in two ordered steps. No build
lane for either ship starts before the founder's build go-ahead is recorded as a quoted `ruling` row.

- **Ship 1, compatible readers.** Every reader accepts every new row shape and key, and the gate and every view
  handle `joined`; no writer for them exists yet. The read-only pool view over today's parks and kills ships here.
- **Before ship 2:** the reader inventory shows every reader at or above ship 1, or isolated from the live ledger:
  installed skill links resolved to commits, every keel worktree, every `SPEC_REVIEW_ADMIT_PY` override. And the
  copied-ledger rehearsal passes: append each new shape to a copy, run an unrelated and a joined review at
  `why-gate` and `prepare --prior`, then repeat on ship 1's code.

**Rollback floor.** Ship 1 rolls back freely. After the first live append of a new shape, rollback goes to ship 1,
never below it. If any old reader cannot be upgraded or isolated, ship 2 does not merge.

## What is deleted or replaced

| File | Old | Becomes |
|------|-----|---------|
| `scripts/admit.py`, its docstring, `role_brief.py`, `state_index.py` | The read-only views (§1), `_parked_sort`, calls to `admit.admissions_block` and `admit.page_model` | Moved to `admit_views.py`; `_parked_sort` deleted for pool order; callers use `admit_views` |
| `page_model` | Key `parked` (parks only, rank order) | Key `pool` (parks and kills, evidence order, with counts). `parked` is deleted |
| `template.html` | Parked `details` | The Pool list (§11) |
| `admissions_block` | `Parked (N)` group | `Parked or joined (N)`, `Covered by a start (N)`; the Overseer's Pool group |
| `decide` | Refuses on display state `ruled` | Refuses when the controlling row is a ruling (§2) |
| `references/overseer.md` | Three reads; the hand-admit bullet | Four reads; urgency first; join and start duties; `--skip-pool` |
| `references/manager-contract.md` §Admissions | Verbs and derived states without a join | Adds `join`, `joined`, `pool` and the fused start, in one bullet |
| `spec-review/reference.md` §Admission check | The states table | Adds `joined`, with the next step at both checkpoints |
| `specs/2026-11-29-overseer-admission.md` §3 and §9 | The states table; the parked list on the page | Marked superseded by this spec, one line each |

## Ships

| Ship | Scope items | Files and contracts | blockedBy | Dependency |
|------|-------------|---------------------|-----------|------------|
| 1 readers | The views split, readers for every new row shape, membership, evidence, the pool view, the gate's joined branch, page and block, the fourth read | Ship 1 `expected_files`; the row schema (§2), the evidence rule (§3), the `gate` view's `joined` key (§6) | - | none |
| 2 writes | `join`, fused starts with owner and cut ticket, `--customer`, `skip_pool`, delivery dedup, the duties | Ship 2 `expected_files`; the writer rules (§5, §7, §9) | 1 readers | contract |

### Ship 1 files

```yaml
expected_files:
  - .claude/skills/sessions-to-chips/scripts/admit.py              # views moved out; decide authority rule
  - .claude/skills/sessions-to-chips/scripts/admit_schema.py       # join row and keys, joined state, controller, member, evidence, customer_keys
  - .claude/skills/sessions-to-chips/scripts/admit_views.py        # new: pool, block, page model, reader helpers
  - .claude/skills/sessions-to-chips/scripts/test_admit.py         # imports and parked-key assertions follow the move
  - .claude/skills/sessions-to-chips/scripts/test_admit_pool.py    # new
  - .claude/skills/sessions-to-chips/scripts/role_brief.py
  - .claude/skills/sessions-to-chips/scripts/state_index.py
  - .claude/skills/sessions-to-chips/references/state-viewer/template.html
  - .claude/skills/sessions-to-chips/references/overseer.md        # the fourth read
  - .claude/skills/sessions-to-chips/specs/2026-11-29-overseer-admission.md
  - .claude/skills/spec-review/scripts/stage.py                    # stop_lines joined branch
  - .claude/skills/spec-review/scripts/test_admission_gate.py
  - .claude/skills/spec-review/reference.md
```

### Ship 2 files

```yaml
expected_files:
  - .claude/skills/sessions-to-chips/scripts/admit.py              # join, _fused, owner, skip-pool, _deliver dedup, CLI
  - .claude/skills/sessions-to-chips/scripts/test_admit_pool.py
  - .claude/skills/sessions-to-chips/references/overseer.md        # urgency first, join and start duties, weekly counts
  - .claude/skills/sessions-to-chips/references/manager-contract.md # join, joined, pool, fused start
  - .claude/skills/spec-review/scripts/stage.py                    # --skip-pool on --admission-override
  - .claude/skills/spec-review/scripts/test_admission_gate.py
```

## Tests

Stdlib `unittest`, temp programs dirs via `WORK_STATE_PROGRAMS`, a temp goal page with made-up keys and a made-up
customer name, and a fake session index, as in `test_admit.py`. Each discovery suite runs in its own process with
the store layout set before imports and the live programs dir write-denied; a disposable fallback ledger stays
byte-identical through both joined-stop checkpoints.

**Ship 1.** `test_admit_pool.py` (new), rows written directly to the temp ledger:

1. `test_1_every_new_row_shape_validates_and_join_keys_are_refused_on_other_verbs`.
2. `test_2_joined_request_leaves_the_queue_never_times_out_and_show_prints_target_and_who`.
3. `test_3_ticket_once_requester_once_and_the_items_own_requester_holds_reason_one`.
4. `test_4_multi_request_member_adds_all_tracks_and_customers_and_at_most_one_reason`.
5. `test_5_same_second_joins_count_in_ledger_order_and_a_later_fold_uses_the_snapshot`.
6. `test_6_appealed_withdrawn_or_superseded_member_drops_from_all_four_counts`.
7. `test_7_no_transitive_membership_when_the_target_is_joined_elsewhere`.
8. `test_8_pool_holds_parked_appealed_ruled_park_and_killed_in_evidence_order`.
9. `test_9_default_pool_cuts_after_order_counts_hidden_by_class_and_all_finds_item_past_80`.
10. `test_10_counts_are_identical_across_cli_page_role_load_and_fused`.
11. `test_11_overseer_mutation_on_a_founder_join_is_refused_and_ledger_bytes_unchanged`.
12. `test_12_customer_name_never_appears_outside_ledger_and_show_including_refusals`.
13. `test_13_page_payload_has_pool_in_evidence_order_no_parked_key_and_block_fits_budget`.
14. `test_14_views_module_never_imports_admit_and_old_definitions_are_gone`.

`test_admit.py`: the `parked` assertions at `:401`, `:506` and `:586` require `pool` and assert `parked` absent; the
patch at `:554` targets `admit_views.page_model`; the case at `:528-541` gains a pool-overflow fixture.
`test_admission_gate.py` gains `test_22_joined_review_stops_at_why_gate_and_prepare_and_files_nothing` and
`test_23_joined_to_a_started_item_names_owner_and_cut_ticket`.

**Ship 2.** `test_admit_pool.py`:

15. `test_15_join_needs_overseer_a_pending_request_and_a_pool_target_never_itself`.
16. `test_16_join_refuses_same_ticket_review_target_with_members_and_started_target_inside_lock`.
17. `test_17_founder_ruling_joins_a_timed_out_request_and_a_requester_may_appeal_or_withdraw`.
18. `test_18_customer_key_off_the_page_or_with_no_section_is_refused_without_a_name`.
19. `test_19_fused_start_needs_a_resolved_owner_and_cut_ticket_and_records_members`.
20. `test_20_folded_requesters_on_one_destination_get_one_message_listing_every_id`.
21. `test_21_missed_start_shows_at_monday_role_load_after_friday_start_and_fold`.
22. `test_22_reparked_item_never_recounts_or_remessages_earlier_fused_ids`.
23. `test_23_skip_pool_on_pending_ruling_and_override_and_refused_on_a_pool_item`.

`test_admission_gate.py` gains `test_24_override_carries_skip_pool_into_ruling_and_receipt` and
`test_25_fused_start_review_is_filed_on_the_cut_ticket_and_admitted_through_the_gate`.

## Acceptance

| Deliverable | Proof |
|-------------|-------|
| Code and tests, each ship | Parity, as in the phase 2 spec: `python3 -m unittest discover` in `sessions-to-chips/scripts/` and `spec-review/scripts/`, on base and candidate with one interpreter, fails the same ids for the same reasons, and every new test passes. `wc -l admit.py` is under 800 |
| Cost, ship 1 | On a fixture of more than 80 items with multi-requester ids and an overflowing queue, base vs candidate: cold and warm `role_brief.admissions_lines` for a manager and for the Overseer within 250 ms and 4 KiB; `state_index.build_index`, the index render under the writer lock and `build_overview.read_rows`, each reported separately and each within 20% of base |
| Pool on the live ledger, ship 1 | `admit.py pool` lists the 28 census parks at 1 reason each, no skipped rows; `/manager-role overseer` prints the Pool group and the ack re-versions |
| Rehearsal, before ship 2 | The reader inventory and the copied-ledger run (§Rollout), with paths, commits and outputs recorded on the pool ticket |
| **Live proof**, ship 2 | Through the installed skill path after the merge and pull. A real manager files a real request that repeats a real census park. The running `[Manager] Overseer` reads `admit.py pool`, runs `join --into adm-20261129-NNN`, and sends the payload. The requester's next role load shows the join with the count; `show` on the census id lists it as counted at 2 reasons; the index's Pool section, read through `chrome.sh content`, shows the item first. Then the founder authorizes a start: the ruling names an owner and cut ticket, `fused` lists the join, each destination gets one message (or `ledger-only` recovered at the next role load), the requester's reload shows `Covered by a start`, and the page refreshes. The pool ticket records session ids, skill dir and commit, ids and rows, receipts, and the page before and after. Until a founder-authorized start exists, start proof is recorded there as outstanding and ship 2 is not done. A run from a worktree is a rehearsal and is labelled so |

## Non-goals

- No gate on specs or builds, and no dispatch hook. Only the existing review gate reads the joined state.
- No similarity score, no embeddings, no new store. Matching is the Overseer reading the pool.
- No automatic start at any count, and no threshold in code.
- Known limit: only work that reaches the ledger is gathered; an unrequested idea or a tracker-only park is not.

## Unknowns

1. Every ledger reader can be upgraded or isolated (installed links, keel worktrees, `SPEC_REVIEW_ADMIT_PY`); 2h; blocks ship 2.
2. Each census park resolves to one terminal owner, or names its coordination route; 2h; blocks the first fused start.
3. Pool evidence fits the role-load and index cost targets (§Acceptance benchmark); 2h; blocks ship 1's merge.

## Spec-review tier

Light: internal tooling over local files, no gate fired; customer names stay off the ledger by construction.

## Decisions taken

- The join row sits on the request's id; evidence is derived. No `unjoin` verb: undo is `--supersede`, appeal or
  withdraw. Authority comes from the controlling row, never from the displayed state.
- Killed and appealed items stay in the pool; a pool item with members cannot itself be joined. Order is ledger
  line order. A start with no resolvable owner is refused.
- Views move to `admit_views.py` (800-line cap). Bounds: 80 lines after ordering, 90 days for old kills, top 10 in
  the block and on the page; cost held within 20% of base. `pool --json` is an allowlisted count summary.
- The `_file` receipt value `joined` keeps its meaning; a `ruling: join` is a standing ruling. Pool writes are
  absent, not flagged off, until ship 2.

## Founder decisions owed

1. **Customer keys.** Recommended: opt-in opaque keys on the goal page; names never leave it; outputs other than
   the ledger and `show` print counts. *Decided by the founder on 2026-11-29: yes.*
2. **Who starts a founder-ruled pool item.** Recommended: you, by ruling, on the Overseer's counts; the Overseer
   may join to it but not start it. *Decided by the founder on 2026-11-29: yes.*
3. **The build go-ahead.** Recommended: a quoted `ruling` on a build admission with your dated words and scope,
   linked from the pool ticket, before any build lane. *Decided by the founder on 2026-11-29: yes.*
4. **The rollout.** Recommended: compatible readers first with no pool writes; writes after the rehearsal and the
   reader inventory; writes stay off if any old reader cannot be isolated. *Decided by the founder on 2026-11-29: yes.*
5. **A same-ticket join of a review request.** Recommended: refuse it; decide it through the gate. *Decided by the founder on 2026-11-29: yes.*
