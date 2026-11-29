# Overseer admission layer, phase 1: the ledger, the week file, the program, the page

Founder go-ahead for phase 1, 2026-11-29. The design was agreed on 2026-11-28 and 2026-11-29: one standing
Overseer session ranks and caps work above every manager, a decision exists only as a ledger row, and the
end goal is a first paying customer on each strategy track, with the tracks converging on one shared core.

Phase 1 builds the record and the view. **Nothing in phase 1 refuses, blocks or delays any spec review,
lane, Workflow or session.** A request is answered and shown; acting on the answer is the requester's choice
until the later gate phases land.

## What exists, and what is missing

| Need | What exists | Gap |
|------|-------------|-----|
| A ranked, budgeted admission record | Phase 0 output on disk: `overseer.goal.md` (founder-ruled goal page) and `admissions.jsonl` (65 founder-approved census rows, written by hand) | No writer, no schema, no derived state. The 65 rows fit no schema: `ts` is a bare date, five keys are `null`, `kind` is `census`, `rank` and `track: none` are outside the plan's row shape, and `ceiling` is `{note}` or `{}` |
| A weekly plan with budgets | Nothing | No week file, no NOW list a script can read, no budget lines |
| The Overseer as a program | The manager system: manifest, role load, mine checkpoint, switch-window gate, state page | No `overseer` program. A session titled `[Overseer]` would be invisible to every title-keyed tool: `program_family.py:33` treats only titles starting `[Manager]` as managers, and `wrapup_roster.py:48` defaults to that prefix |
| One place the founder sees plan, admissions and decisions owed | `index.state.html`, built by `state_index.build_index` (`state_index.py:117-184`) and drawn by `renderIndex` in `references/state-viewer/template.html:873-899` | No Plan, Admissions or Needs-you section |
| Each manager sees its admissions at every wake | `role_brief.brief` embeds `coordinate.peers_block` through `peers_lines` (`role_brief.py:347-355`) | Nothing about admissions or the week's NOW list |
| A message channel that survives an absent reader | `coordinate.py`: row first, `SendMessage` as the doorbell, ledger-only when the contact does not resolve | Its flock and JSONL read/append live inside `coordinate.py` as private code, so a second ledger would have to copy them |

## Design

### 1. Module shape: one owner per rule

| Rule | Owner | Notes |
|------|-------|-------|
| Re-entrant flock, validated JSONL append, tolerant JSONL read | `scripts/jsonl_ledger.py` (new, about 60 lines) | Extracted from `coordinate.py`: `_CoordLock`'s body becomes `jsonl_ledger.Lock(path)`, and `append_row`/`read_rows` keep their names and signatures but call `jsonl_ledger.append`/`read` with `validate_row`. `_CoordLock` is deleted; its two call sites take `jsonl_ledger.Lock(ledger_path(p) + ".lock")`. One copy of the lock and the line handling remains |
| Contact identity (who a message goes to) | `coordinate.World` | `World.contact(slug)` keeps its rules. Its id-matching tail (the `local_` prefix or cli token, exactly one hit in the session index) moves into a new `World.resolve(value)`, which `contact` calls after its presence check. `admit.py` calls `contact` for a program and `resolve` for a bare requester session |
| Admission row schema, its only writer, derived state, fast path, week-file schema and its only writer, the role-load block, the page model, the one-time seed migration | `scripts/admit.py` (new) | Imports `jsonl_ledger`, `coordinate` (for `World` only), `work_state_store` (`_check_keys`, `SchemaError`, `now_iso`, `parse_iso`, `read_manifest`), and lazily `render_state.write_index` |
| The page sections | `state_index.build_index` adds one key, `overseer`, from `admit.page_model`; `template.html` draws it | No other reader of the ledger or week file exists |
| The role-load print | `role_brief.admissions_lines`, beside `peers_lines` | Display only |
| The Overseer's duties | `references/overseer.md` (new) | The shared role card stays one file; the Overseer reads its duties from here |

**Lock order.** `admit.py` takes only `admissions.jsonl.lock`. It never takes `folds.lock`, the coordination lock or a
manifest lock, so it cannot join a cycle with `coordinate.py` or the engine. It reads manifests and the session
index without locks, and it refreshes the index page only after releasing its lock.

**Deleted paths.** `coordinate._CoordLock` and the duplicated bodies of `append_row`/`read_rows` (moved, not
copied). Nothing else is replaced: the ledger and week file are new.

### 2. The admission ledger

`~/.claude/orchestrator/programs/admissions.jsonl`, append-only, one JSON object per line, written only by
`admit.py` under an flock on `admissions.jsonl.lock`. The name does not end in `.json`, so manifest globs
(`work_state_store.read_all`, `program_family.load_manifests`) skip it.

**Ids.** An admission id is `adm-<YYYYMMDD>-<6 hex>` for new rows. The 65 seed rows keep their `adm-20261129-NNN`
ids. Validation regex: `^adm-\d{8}-(\d{3}|[0-9a-f]{6})$`. Several rows share one id: the row that opens it and
every later decision on it.

**Row schema.** Strict, validated by `admit.validate_row` through `work_state_store._check_keys`. An unknown key, a
key not allowed for the row's verb, a missing required key or a wrong type refuses the write. Nothing is stripped.

| Key | Type | Verbs (R required, O optional) |
|-----|------|-------------------------------|
| `ts` | RFC3339 UTC string | all R |
| `id` | string, regex above | all R |
| `verb` | `request`, `admit`, `amend`, `park`, `kill`, `appeal`, `ruling` | all R |
| `session` | writer's session id, may be `""` | all R |
| `program` | requester's program slug | `request` O, `appeal` O, opening `ruling` O |
| `ticket` | free string | `request` R, opening `ruling` R |
| `track` | a week-file line id, `core`, or `none` (`^[A-Za-z0-9_-]{1,32}$`) | `request` R, opening `ruling` R |
| `track_step` | string: the step this unblocks | `request` O, opening `ruling` O |
| `blocks` | list of line ids, may be empty | `request` R, opening `ruling` R |
| `kind` | `spec`, `review`, `build`, `burn`; plus `census` on an opening `ruling` only | `request` R, opening `ruling` R |
| `what`, `why_now`, `smallest_cut` | one-line strings | `request` R |
| `est_lanes` | int ≥ 1 | `request` R |
| `exempt` | `red-main`, `incident`, `ci-autofix`, `docs-only`, `burn` | `request` O |
| `fast_path` | string, the rule's outcome (§4) | `request` R |
| `decided_by` | `rule` or `overseer` on the four verdict verbs; `founder` on `ruling` | `admit`, `amend`, `park`, `kill`, `ruling` R |
| `verdict` | `admit`, `amend`, `park`, `kill` | `ruling` R |
| `reason` | string | `admit`, `amend`, `park`, `kill`, `ruling` R |
| `changes` | string: what to cut, include, or which tier | `amend` R; `ruling` R when `verdict` is `amend`; refused otherwise |
| `revisit_when` | string | `park` R; `ruling` R when `verdict` is `park`; refused otherwise |
| `ceiling` | object, below | `admit`, `amend`, `ruling` O |
| `rank` | `NOW`, `NEXT`, `PARKED`, `BURN` | `ruling` O |
| `quote` | the founder's words, verbatim | `ruling` R |
| `text` | the appeal's argument | `appeal` R |

An **opening `ruling`** is a ruling on an id with no earlier row: the founder decided an item directly, as in the
census. It carries the subject keys (`ticket`, `track`, `kind`, `blocks`, optional `track_step` and `program`).
A ruling on an existing id carries only decision keys; subject keys on it are refused.

`ceiling` keys, all optional, strict: `cut` (string), `review_tier` (`light`, `standard`, `critical`),
`lanes_max` (int ≥ 0), `legal_lane` (bool), `expires` (`YYYY-MM-DD`), `note` (string). `{}` is valid.

There is no `actual` key in phase 1. Per-ticket actuals are a later phase, and every seed row's `actual` is `null`.

**Writer rules.** A decision on an unknown id is refused. `admit`, `amend`, `park` and `kill` need
`--program overseer`, and are refused on an id whose state is `ruled` or `appealed` ("the founder holds it; only
`ruling` changes it"). `appeal` is accepted only from the requester (same `program`, or same `session` when the
request has no program), and only when the state is `amended`, `parked` or `killed`. A second `request` for a
ticket and kind that already has a `pending` or `timed-out` id writes nothing and returns that id.

### 3. Derived state

State is computed from an id's rows in file order, never stored. Let *D* be the last decision row (`admit`, `amend`,
`park`, `kill` or `ruling`) and *A* the last `appeal`. First match wins:

| State | Derived when | Shown in |
|-------|--------------|----------|
| `appealed` | *A* exists and no `ruling` follows it | Needs you |
| `ruled` | *D* is a `ruling` (shown with its verdict, e.g. `ruled: park`) | Admissions |
| `admitted`, `amended`, `parked`, `killed` | *D* is that verb (shown with `decided_by`) | Admissions |
| `timed-out` | no *D*, and the request is older than the answer window | Needs you |
| `pending` | no *D*, inside the window | Admissions |

"Answered" means any *D* exists. The **effective verdict** is *D*'s verb, or its `verdict` for a ruling; an appeal
does not change it until a ruling lands. The **answer window** is the week file's `answer_window_h`. With no valid
week file it is 24 h, and the Plan section says "default 24 h window: no valid week file". A passed
`ceiling.expires` or a `revisit_when` is shown as a note and never changes state in phase 1.

A row that fails validation or references an id with no opening row is skipped and counted. The count shows on the
page and in the role-load block; a bad line is never fatal.

### 4. The fast path

`admit.py request` evaluates one rule under the admissions lock, writes the `request` row with the outcome in
`fast_path`, and on a hit writes a second row in the same lock: `admit`, `decided_by: rule`, `reason` = the
`fast_path` text, `ceiling: {lanes_max: <est_lanes>}`. First match wins:

| Check | `fast_path` value |
|-------|-------------------|
| `--exempt burn` and the ticket is on the week's burn list | `hit: exempt burn (on the burn list)` |
| `--exempt burn` and it is not | `miss: exempt burn, but <ticket> is not on the burn list` |
| any other `--exempt <class>` | `hit: exempt <class> (self-declared)` |
| no valid week file | `off: no valid week file (<why>)` |
| week file is not the current ISO week | `off: week file is <id>, current week is <id>` |
| `track` is `none` | `miss: track none` |
| `track` names no line in the week file | `miss: track <t> is not a week-file line` |
| the ticket, or the request's program, is not on that line's NOW list | `miss: not on the <t> NOW list` |
| used + `est_lanes` > the line's `budget_lanes` | `miss: <t> budget <used>/<budget> lanes, request needs <n>` |
| otherwise | `hit: <t> NOW #<rank>, lanes <used + n>/<budget>` |

`core` requests use the `core` line. **Used lanes** on a line: over every id whose request `track` is that line,
whose effective verdict is `admit` or `amend`, and whose deciding row falls in the current ISO week, the sum of
`ceiling.lanes_max` when set, else the request's `est_lanes`. Census rulings carry no lane estimate, count 0, and
the Plan section says how many it skipped. Exempt classes other than `burn` are self-declared in phase 1; the
Admissions section lists every rule admit with its class, so they can be audited.

Two concurrent requests serialize on the lock, so the second sees the first's lanes. A timeout never admits.

### 5. The week file

`~/.claude/orchestrator/programs/overseer.week.json`. The basename has a dot before `.json`, so `read_all` and
`load_manifests` skip it as a variant snapshot. Its only writer is `admit.py week --set <draft.json>`, which
validates strictly (unknown key, missing key, wrong type, duplicate line id, missing `core` line, or a NOW or burn
entry with both or neither of `ticket`/`program` refuses) and installs it by temp file plus `os.replace` under
`admissions.jsonl.lock`. The Overseer drafts it; the founder approves the shares before it is set.

```json
{ "schema": "overseer-week/1",
  "week": "2026-W49",
  "set_at": "<RFC3339 UTC>", "session": "<writer session id>",
  "answer_window_h": 24,
  "lines": [
    { "line": "A", "finish_line": "<one line>", "current_step": "<one line>", "budget_lanes": 8,
      "now": [ { "ticket": "<id>", "note": "<one line>" }, { "program": "<slug>", "note": "<one line>" } ] },
    { "line": "core", "finish_line": "<one line>", "current_step": "<one line>", "budget_lanes": 10, "now": [] } ],
  "burn": [ { "ticket": "<id>", "note": "<one line>" } ] }
```

- `week` matches `^\d{4}-W\d{2}$`; the current week is Python's `isocalendar()` in UTC.
- `answer_window_h` is an int from 1 to 168. `budget_lanes` is an int ≥ 0. Budgets are lane counts in phase 1.
- `lines` holds exactly one `core` line and at least one front. The current goal has four fronts, so the file has
  five lines. `now` is in rank order; rank is the 1-based position.
- `admit.py week --show` prints the file and its validation result. It never edits.

### 6. Verbs and transport

Every verb takes `--session` (default `$CLAUDE_SESSION_ID`) and `--json`. Exit 0 on success, 1 on refusal, with
`refused: <reason>` on stdout.

```
admit.py request --ticket <id> --track <line|core|none> --kind spec|review|build|burn \
  --what "<line>" --why-now "<line>" --smallest-cut "<line>" --est-lanes <n> \
  [--program <slug>] [--track-step "<line>"] [--blocks A,B] [--exempt <class>]
admit.py admit|amend|park|kill --program overseer --id <adm-…> --reason "<line>" \
  [--changes "<line>"] [--revisit-when "<line>"] \
  [--cut "<line>"] [--review-tier light|standard|critical] [--lanes-max <n>] [--legal-lane yes|no] \
  [--expires YYYY-MM-DD] [--note "<line>"]
admit.py appeal --id <adm-…> --text "<argument>" [--program <slug>]
admit.py ruling --id <adm-…> --verdict admit|amend|park|kill --quote "<founder's words>" --reason "<line>" \
  [--changes …] [--revisit-when …] [ceiling flags] [--rank NOW|NEXT|PARKED|BURN]
admit.py ruling --new --ticket <id> --track <t> --kind <k> [--blocks …] [--track-step …] [--program …] <same decision flags>
admit.py mine --program <slug> | --session <id> [--all]
admit.py show --id <adm-…>
admit.py queue
admit.py week --set <draft.json> | --show
admit.py migrate-seed [--apply]
```

`mine` lists the caller's admissions with derived state. For `--program`, "mine" means rows whose `program` is the
slug, or whose `ticket` is bound in that program's manifest `bindings` (so census rows, which carry no program,
reach the manager that holds the ticket). `queue` lists every `pending`, `timed-out` and `appealed` id; it is the
Overseer's work list.

**Transport.** The row is the message; `SendMessage` is the doorbell, exactly as in `coordinate.py ask`. The verb
prints a payload only when the contact resolves, and the sender sends it from a non-final message of its turn.

| Event | Recipient | When the recipient does not resolve |
|-------|-----------|-------------------------------------|
| `request` with a fast-path miss or off | `World.contact("overseer")` | `ledger-only: overseer <why>`; the row reaches the Overseer in its next role load's queue |
| `request` with a hit | nobody; prints `admitted by rule: <fast_path>` | n/a |
| `admit`, `amend`, `park`, `kill`, `ruling` | the requester: `World.contact(program)` when the request has a program, else `World.resolve(session)` | `ledger-only: <why>`; the row reaches the requester at its next role load (`mine` block) |
| `appeal` | nobody | Prints "goes to the founder: it shows under Needs you on the index; the Overseer sees it at its next role load" |

Payload: `{"to": "<full session id>", "message": "[admission <id>] …", "notify_when_idle": true}`. A request's message
names the program or session, kind, ticket, track and `what`, and ends with the exact `admit.py admit|amend|park|kill
--program overseer --id <id> --reason "…"` command. A verdict's message names the verdict, the ceiling and the
requester's next step: start, apply the changes, stop and take the next item, or close it with the reason.

After every successful write, `admit.py` calls `render_state.write_index` (lazy import, after the lock is released)
and prints `index: <path>` or `index: not written: <why>`. The index page reloads itself, so the founder's tab
shows the new row without a manual step.

### 7. The `overseer` program

The Overseer is a normal manager program with slug `overseer`, run by one session titled **`[Manager] Overseer`**.
The title is a decision: with that prefix, `program_family.is_manager` (`program_family.py:33`), the mine pass and
the wrap-up roster pick it up with no code change. A title of `[Overseer]` would not.

| File | Writer (all existing except the two new ones) |
|------|-----------------------------------------------|
| `overseer.json` | The Overseer session, as its first act, per contract §Program state (every manager declares its own manifest). Keys: `program: "overseer"`, `goal` (the goal page's end goal in one line), `manager_session`, `map.issue` (the Overseer's tracker ticket), `next_forcing_function`, `updated_at`. Later edits only through `work_state.py` and `coordinate.py` |
| `overseer.events.jsonl` | `work_state_store.append_event` (the engine) |
| `overseer.state.md` | The head by `state_view.py --write-head overseer`; the body by the Overseer session |
| `overseer.role.json` | `role_brief.write_ack`, at every `/manager-role overseer` |
| `overseer.state.html`, `overseer.state.json` | `render_state.py --program overseer`. The `.state.json` is the standard sidecar, not an Overseer-specific file |
| `index.state.html` | `render_state.write_index`, called by `render_state.py` and now by `admit.py` |
| `overseer.goal.md` | Founder rulings only, by hand. `admit.py` reads it and never writes it |
| `overseer.week.json` | `admit.py week --set` (new) |
| `admissions.jsonl` | `admit.py` (new) |

What registration gives, with no further code:

- **Role card.** `/manager-role overseer` prints the shared card and wake steps, then the admissions block in its
  Overseer form (§8). `references/overseer.md` holds the duties: read only the goal page, the week file and the
  queue; decide every queued id in one batched turn; never implement, review code or read transcripts; draft the
  week file and set it only after the founder approves the shares; relay every founder answer as a `ruling` with
  the founder's words in `--quote`, in the turn it is given. The wake steps that apply are 1, 2, 5, 6, 7 and 8;
  steps 3 to 4 become "decide the queue".
- **Mine checkpoint.** `mine_all.py` derives programs from manifests through `program_family`, and the checkpoint
  from the manager's last turn, so `overseer` gets one from its manifest's `manager_session`.
- **Account-switch coverage.** `wrapup_roster.py` lists it as a manager (title prefix), so it gets a checkpoint
  message; `switch_coverage.py` then requires its session in a handoff like any other.

### 8. The role-load print (display only)

`role_brief.brief` adds `admissions_lines(slug, session, now, programs)` right after `peers_lines`. It calls
`admit.admissions_block`. A failure degrades the load (`degraded: true`) and prints
`Admissions unreadable (<error>); run admit.py mine --program <slug> by hand.` It never blocks. Imports stay lazy.
Budget: 250 ms and 4 KiB, the same as the peers block, measured against the live ledger before merge.

For a manager, the block shows:

1. A header: `Admissions (advisory: phase 1 gates nothing)`, plus the skipped-row count when nonzero.
2. Its own `pending`, `timed-out` and `appealed` ids, never cut.
3. Its decisions this week (cap 8) and its parked ids with `revisit_when` (cap 5), each with
   `+N more: admit.py mine --program <slug>`.
4. The week's NOW list: per line, the top 5 entries and `+N more: admit.py week --show`. With no valid week file,
   one line saying why.
5. The request command with the slug filled in.

For `overseer`, item 2 is the whole `queue`, never cut, and item 3 is replaced by each line's used lanes against
its budget.

### 9. The page

`state_index.build_index` adds `"overseer": admit.page_model(now, programs_dir)` inside a `try`. On any exception it
adds `{"ok": false, "why": "<error>"}` and a problem row with source `Overseer`. `page_model` returns:

```
{ ok, why, goal: [<two lines from "## End goal">], week: {id, current, problem},
  lines: [{line, finish_line, current_step, budget_lanes, used_lanes, now: [...]}], burn: [...],
  census_unbudgeted: <n>, pending: [...], decided_week: [...], parked: [...], needs_you: [...], bad_rows: <n> }
```

`renderIndex` draws three sections above Live programs, in this order:

1. **Plan.** The goal in two lines; one row per line (finish line, current step, used against budget lanes, the NOW
   list in rank order); the burn list.
2. **Admissions.** Pending requests with their age; this week's decisions with verdict, `decided_by`, ceiling and
   exempt class (cap 30, then `+N more`); parked items with their revisit condition in a collapsed `details`.
3. **Needs you.** Timed-out requests and appeals, each with the exact `admit.py ruling --id …` command.

A source that cannot be read shows "unknown: <why>", never an empty list read as zero. An empty section that was read
says so in words ("No pending requests").

### 10. The seed rows: one-time migration

The 65 hand-written rows become valid by one rewrite, before any other writer runs. `admit.py migrate-seed` is a dry
run that prints per-key change counts; `--apply` writes `admissions.jsonl.pre-migrate` as a byte copy and replaces
the ledger atomically under the lock. Each row becomes an opening `ruling`:

| Seed key | Becomes |
|----------|---------|
| (none) | `verb: "ruling"` |
| `verdict` (`admit`, `park`), `decided_by` (`founder`), `id`, `ticket`, `track` (including `none`), `blocks`, `kind` (`census`, `burn`), `rank`, `reason`, `ceiling` (`{note}` or `{}`) | kept as is |
| `ts: "2026-11-29"` | `"2026-11-29T00:00:00Z"` |
| `requester_session` | `session` |
| `program`, `track_step`, `revisit_when`, `actual` when `null` | key omitted |
| `revisit_when` when a string | kept. All 28 seed `park` rows carry one and no other row does (jq over the live ledger, 2026-11-29); a row breaking that rule is listed and the apply refuses |
| (none) | `quote: "Approve"`, the founder's recorded approval on the goal page |

`--apply` refuses when any row already has `verb` ("already migrated"), so a second run is a visible no-op. After
the apply, every line must pass `validate_row`, or the rewrite is rolled back from the copy.

### 11. Pass and no-op are different observables

| Check | Pass prints | No-op or refusal prints |
|-------|-------------|-------------------------|
| Fast path | `hit: …` in the row and on stdout, plus the rule `admit` row | `miss: …` or `off: …` in the row, never silence |
| Request idempotency | `id <new>` | `id <existing> already open; no new row` |
| Doorbell | the JSON payload | `ledger-only: <why>` |
| Index refresh | `index: <path>` | `index: not written: <why>` |
| Role-load block | the block | the degraded line and `degraded: true` in the load record |
| Page sections | rows, or "No … " in words | `unknown: <why>` and an `Overseer` problem row |
| Week set | `installed <week>` | `refused: <key or rule>`; the old file is untouched |
| Migration | `migrated 65 rows; backup <path>` | `already migrated` or `refused: <row id>: <reason>` |
| Ledger read | rows | `<n> unreadable rows skipped` on the page and in the block |

## Files

```yaml
expected_files:
  - .claude/skills/sessions-to-chips/scripts/admit.py                 # new
  - .claude/skills/sessions-to-chips/scripts/jsonl_ledger.py          # new, extracted from coordinate.py
  - .claude/skills/sessions-to-chips/scripts/test_admit.py            # new
  - .claude/skills/sessions-to-chips/scripts/fixtures/admissions-seed.jsonl  # new, 4 de-identified seed-shape rows
  - .claude/skills/sessions-to-chips/scripts/coordinate.py            # lock and JSONL body moved out; World.resolve
  - .claude/skills/sessions-to-chips/scripts/test_coordinate.py       # resolve test
  - .claude/skills/sessions-to-chips/scripts/role_brief.py            # admissions_lines
  - .claude/skills/sessions-to-chips/scripts/test_role_brief.py       # block embedded; degrade
  - .claude/skills/sessions-to-chips/scripts/state_index.py           # build_index carries `overseer`
  - .claude/skills/sessions-to-chips/references/state-viewer/template.html  # three index sections
  - .claude/skills/sessions-to-chips/references/overseer.md           # new: the Overseer's duties
  - .claude/skills/sessions-to-chips/references/role.md               # one card line; `## Changes` line
  - .claude/skills/sessions-to-chips/references/manager-contract.md   # §Admissions (advisory)
```

`role.md` gains one card bullet: before a new spec, spec review or build, run `admit.py request` and act on the
reply; in phase 1 the reply is advisory and nothing refuses. `manager-contract.md` gains §Admissions: the verbs,
the transport, the derived states, and that appeals and timeouts go to the founder. `SKILL.md` is not touched
(`test_skill_size.py` ratchets it).

Keel stays repo-agnostic: tickets, tracks and programs are opaque strings, and no track content is in code.

## Tests

`test_admit.py`, over a temp programs dir and a fake session index, following `test_coordinate.py`:

1. `test_1_schema_refuses_unknown_disallowed_missing_and_mistyped_keys`, for every verb.
2. `test_2_seed_fixture_migrates_valid_and_second_apply_is_noop`, covering `ceiling: {}`, `track: none`, `kind: burn`
   and a `park` with `revisit_when`.
3. `test_3_derived_states_pending_timed_out_answered_appealed_ruled`, including the precedence order.
4. `test_4_fast_path_hit_on_now_list_with_budget_room_writes_rule_admit`.
5. `test_5_fast_path_each_miss_and_off_reason_is_distinct`, one case per row of the §4 table.
6. `test_6_exempt_classes_admit_by_rule_and_burn_checks_the_list`.
7. `test_7_overseer_verbs_need_overseer_and_refuse_ruled_or_appealed_ids`.
8. `test_8_appeal_only_from_requester_after_amend_park_or_kill`.
9. `test_9_request_is_idempotent_for_an_open_ticket_and_kind`.
10. `test_10_doorbell_payload_or_ledger_only_with_why`.
11. `test_11_week_set_validates_installs_atomically_and_keeps_old_file_on_refusal`.
12. `test_12_two_processes_one_budget_slot_admit_exactly_one_by_rule`.
13. `test_13_corrupt_and_orphan_lines_counted_never_fatal`.
14. `test_14_used_lanes_prefer_lanes_max_and_skip_census`.
15. `test_15_page_model_sections_and_unknown_on_broken_week`.
16. `test_16_admissions_block_caps_own_by_program_or_bound_ticket_and_overseer_queue_uncut`.
17. `test_17_build_index_carries_overseer_and_a_problem_row_on_failure`.

`test_coordinate.py` gains `test_19_resolve_returns_one_session_or_why`; all its existing tests pass unchanged
after the extraction. `test_role_brief.py` gains a case for the embedded block and one where a broken ledger
degrades the load without blocking it.

## Acceptance

| Deliverable | Proof |
|-------------|-------|
| Strict ledger and verbs | `python3 -m unittest test_admit test_coordinate test_role_brief` green in `scripts/` |
| Seed rows valid | `admit.py migrate-seed` dry run, then `--apply` on the live ledger; then `admit.py queue` and `admit.py show --id adm-20261129-001` print a `ruled: admit` state with no skipped rows |
| Week file | `admit.py week --set <draft>` installs the founder-approved draft; `admit.py week --show` prints it valid |
| `overseer` program | `/manager-role overseer` prints the queue block; `mine_all.py --dry-run` lists `overseer` with a checkpoint; `wrapup_roster.py` lists `[Manager] Overseer` under managers |
| Role-load print | `/manager-role <a second live program>` shows its admissions and the NOW list; the load's elapsed time and byte count are recorded on the ticket |
| Page | After a render, the index tab shows Plan, Admissions and Needs you above Live programs, read through `chrome.sh content` |
| **Phase proof** | A second live manager runs `admit.py request` for an off-list ticket and sends the printed payload. The Overseer session sees it in its queue, runs `admit.py park` (or `admit`) and sends the printed payload back. The requester's next role load shows the verdict, and the index shows the row moving from Pending to this week's decisions. Evidence (both ids and the two rows) goes on the ticket |

## Later phases (out of scope here)

- **Phase 2:** the spec-review gate. `prepare` refuses an unadmitted spec; the ceiling sets tier and lanes above
  the fired-gate floor.
- **Phase 3:** the headless-lane, Workflow and new-session gates, enforced in their scripts and hooks.
- **Phase 4:** a usage reader for the Claude pools, per-ticket actuals on each admission, and token budgets in
  place of lane counts.

Each later phase is confirmable only with live sessions, so each ships alone and bakes before the next.

## Open questions for the founder

1. **Rewrite the 65 census rows once, in place, to the strict schema (§10)?** Recommended: yes. A backup is kept,
   every value is preserved, and the alternative is a second, looser row shape that every reader must handle
   forever.
2. **Should every manager request an admission before a new spec, review or build in phase 1, even though nothing
   enforces the answer?** Recommended: yes. The fast path answers NOW-list work with no Overseer turn, and real
   traffic is what proves the protocol before the gates land. The alternative is requests only from the proof pair.
3. **Which model runs the Overseer session?** Recommended: Opus 5.5. Its work is bounded ranking over a fixed read
   set, and Fable 5.2 now needs a stated reason that Opus cannot settle it. The plan named Fable 5.2.
4. **The first week's lane budget per line.** Recommended: each line's budget equals its NOW count from the census
   (A 12, B 2, C 9, D 1, core 12), revisited at the first weekly plan. Until a week file is set, the fast path reads
   `off` and every request goes to the Overseer.

## Ships

| Ship | Scope | blockedBy |
|------|-------|-----------|
| 1 | Everything in §Files | none |

One commit series in keel, no cutover. The ledger already exists and is migrated once; the week file, the role-load
block and the page sections are additive; no reader of the ledger exists before this change.

## Spec-review tier

Standard: a behavior-bearing harness change with no access, money, tenancy or personal data, local files only, and
no enforcement.
