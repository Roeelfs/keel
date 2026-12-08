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
| A ranked, budgeted admission record | Phase 0 output on disk: `overseer.goal.md` (founder-ruled goal page) and `admissions.jsonl` (65 founder-approved census rows, written by hand) | No writer, no schema, no derived state. The 65 rows fit no schema: `ts` is a bare date, several keys are `null`, `kind` is `census`, `rank` and `track: none` are outside the plan's row shape, and `ceiling` is `{note}` or `{}` |
| A weekly plan with budgets | Nothing | No week file, no NOW list a script can read, no budget lines |
| The Overseer as a program | The manager system: manifest, role load, mine checkpoint, switch-window gate, state page | No `overseer` program. A session titled `[Overseer]` would be invisible to every title-keyed tool: `program_family.py:33` treats only titles starting `[Manager]` as managers, and `wrapup_roster.py:48` defaults to that prefix |
| One place the founder sees plan, admissions and decisions owed | `index.state.html`, built by `state_index.build_index` (`state_index.py:117-184`) and drawn by `renderIndex` in `references/state-viewer/template.html:873-899` | No Plan, Admissions or Needs-you section |
| Each manager sees its admissions at every wake | `role_brief.brief` embeds `coordinate.peers_block` through `peers_lines` (`role_brief.py:347-355`) | Nothing about admissions or the week's NOW list |
| A message channel that survives an absent reader | `coordinate.py`: row first, `SendMessage` as the doorbell, ledger-only when the contact does not resolve | Its flock and JSONL read/append live inside `coordinate.py` as private code, so a second ledger would have to copy them |

## Design

### 1. Module shape: one owner per rule

| Rule | Owner | Notes |
|------|-------|-------|
| Re-entrant flock, validated JSONL append, tolerant JSONL read | `scripts/jsonl_ledger.py` (new, about 60 lines) | Extracted from `coordinate.py`: `_CoordLock`'s body becomes `jsonl_ledger.Lock(path)`, and `append_row`/`read_rows` keep their names and signatures but call `jsonl_ledger.append`/`read` with `validate_row`. `_CoordLock` is deleted; all five acquisitions (`append_row`, `own`, `ask`, `answer`, `takeover`) take `jsonl_ledger.Lock(ledger_path(p) + ".lock")`. The lock stays re-entrant per lock path inside one process (`own` holds it while `_row` appends), and `takeover` keeps its order: graph lock first, then the coordination lock. `jsonl_ledger.read` returns rows, a skipped count and a source error: a missing or zero-length file is empty; any other open or read failure is an error, never an empty list. `coordinate.read_rows` stays a wrapper returning today's `(rows, bad)`. One copy of the lock and the line handling remains |
| Contact identity (who a message goes to) | `coordinate.World` | `World.contact(slug)` keeps its rules. Its id-matching tail (the `local_` prefix or cli token, exactly one hit in the session index) moves into a new `World.resolve(value)`, which `contact` calls after its presence check. `admit.py` calls `contact` for a program and `resolve` for a bare requester session |
| Admission row schema, its only writer, derived state, week-file schema and its only writer, the role-load block, the page model, the one-time seed migration | `scripts/admit.py` (new) | Imports `jsonl_ledger`, `coordinate` (for `World` only), `work_state_store` (`_check_keys`, `SchemaError`, `now_iso`, `parse_iso`, `read_manifest`), and lazily `render_state.write_index` |
| The page sections | `state_index.build_index` adds one key, `overseer`, from `admit.page_model`; `template.html` draws it | No other reader of the ledger or week file exists |
| The role-load print | `role_brief.admissions_lines`, beside `peers_lines` | Display only |
| The Overseer's duties | `references/overseer.md` (new) | The shared role card stays one file; the Overseer reads its duties from here |

**Lock order.** `admit.py` takes only `admissions.jsonl.lock`. It never takes `folds.lock`, the coordination lock or a
manifest lock, so it cannot join a cycle with `coordinate.py` or the engine. It reads manifests and the session
index without locks. It builds and writes the index page while it still holds its own lock, so two writers cannot
publish out of order; the build confirms at its start that `render_state.write_index` takes no lock of its own.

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
| `verb` | `request`, `admit`, `amend`, `park`, `kill`, `appeal`, `withdraw`, `ruling` | all R |
| `session` | writer's session id, may be `""` | all R |
| `program` | requester's program slug | `request` O, `appeal` O, `withdraw` O, opening `ruling` O |
| `ticket` | free string | `request` R, opening `ruling` R |
| `track` | a week-file line id, `core`, or `none` (`^[A-Za-z0-9_-]{1,32}$`) | `request` R, opening `ruling` R |
| `track_step` | string: the step this unblocks | `request` O, opening `ruling` O |
| `blocks` | list of line ids, may be empty | `request` R, opening `ruling` R |
| `kind` | `spec`, `review`, `build`, `burn`; plus `census` on an opening `ruling` only | `request` R, opening `ruling` R |
| `what`, `why_now`, `smallest_cut` | one-line strings: non-empty after trimming, no line break, at most 200 characters. The same rule holds for every one-line string below; `quote` and `text` allow 2000 | `request` R |
| `est_lanes` | int ≥ 1 | `request` R |
| `deadline` | RFC3339 UTC: `ts` plus the answer window read when the request is written | `request` R |
| `decided_by` | `overseer` on the four verdict verbs; `founder` on `ruling` | `admit`, `amend`, `park`, `kill`, `ruling` R |
| `verdict` | `admit`, `amend`, `park`, `kill` | `ruling` R |
| `reason` | string | `admit`, `amend`, `park`, `kill`, `withdraw`, `ruling` R |
| `supersede` | string: why an answered id is decided again | `admit`, `amend`, `park`, `kill` O |
| `changes` | string: what to cut, include, or which tier | `amend` R; `ruling` R when `verdict` is `amend`; refused otherwise |
| `revisit_when` | string | `park` R; `ruling` R when `verdict` is `park`; refused otherwise |
| `ceiling` | object, below | `admit`, `amend`, `ruling` O |
| `rank` | `NOW`, `NEXT`, `PARKED`, `BURN` | `ruling` O; `park` O, limited to `NEXT` or `PARKED` |
| `quote` | the founder's words, verbatim | `ruling` R |
| `text` | the appeal's argument | `appeal` R |

An **opening `ruling`** is a ruling on an id with no earlier row: the founder decided an item directly, as in the
census. It carries the subject keys (`ticket`, `track`, `kind`, `blocks`, optional `track_step` and `program`).
A ruling on an existing id carries only decision keys; subject keys on it are refused.

`ceiling` keys, all optional, strict: `cut` (string), `review_tier` (`light`, `standard`, `critical`),
`lanes_max` (int ≥ 0), `falsifiers_max` (int ≥ 0), `legal_lane` (bool), `expires` (`YYYY-MM-DD`), `note` (string). `{}` is valid.

There is no `actual` key in phase 1. Per-ticket actuals are a later phase, and every seed row's `actual` is `null`.

**Writer rules.** One owner per state, checked under the ledger lock. The Overseer decides `pending` ids only:
`admit`, `amend`, `park` and `kill` need `--program overseer` and are refused on an id that is `timed-out`,
`appealed` or `ruled` ("the founder holds it; only `ruling` changes it"). On an id the Overseer already answered
they are refused unless `--supersede "<why>"` is given; an identical repeat of the last verdict writes nothing and
re-prints the payload. A decision on an unknown id is refused. Phase 1 does not authenticate the caller:
`--program overseer` is a declaration, because the whole phase is advisory. ~~The session check against a
founder-approved Overseer designation ships with the first gate, in phase 2.~~ Superseded 2026-11-29: the narrow
phase 2 does not build the designation; `admit.decide` refuses a requester's own session instead
(`2026-11-30-spec-review-admission-check.md` §6).

`appeal` and `withdraw` are accepted only from a requester of the id (same `program`, or same `session` when the
request has no program). A request with neither a program nor a session is refused as `no requester identity`.
`appeal` needs state `amended`, `parked` or `killed`. `withdraw` needs state `pending`, `timed-out` or `parked`,
and ends the id: its state becomes `withdrawn`, and it leaves every list but `show`.

A `request` for a ticket and kind that already has a `pending` or `timed-out` id opens no new id. From the same
requester it writes nothing and re-prints the id and the doorbell payload. From another requester it appends a
`request` row on that id naming itself, so the verdict reaches every requester and each may appeal; the id keeps
its first request's `deadline`. `--program` must name a program with a manifest, or the request is refused as
`no program`. Ids are generated under the lock from the UTC date, with a retry on a collision.

Every writer verb except `migrate-seed` refuses with `ledger not migrated: run admit.py migrate-seed --apply` while
any row lacks `verb` (§10), and with `ledger unreadable: <why>` when the read reports a source error.

### 3. Derived state

*Superseded in part by `2026-12-01-parked-work-pool.md` §2: a join (verb or ruling) adds the state `joined`.*

State is computed from an id's rows in file order, never stored. Let *D* be the last decision row (`admit`, `amend`,
`park`, `kill` or `ruling`) and *A* the last `appeal`. First match wins:

| State | Derived when | Shown in |
|-------|--------------|----------|
| `withdrawn` | a `withdraw` row exists | `show` only |
| `appealed` | *A* exists and no `ruling` follows it | Needs you |
| `ruled` | *D* is a `ruling` (shown with its verdict, e.g. `ruled: park`) | Admissions |
| `admitted`, `amended`, `parked`, `killed` | *D* is that verb (shown with `decided_by`) | Admissions |
| `timed-out` | no *D*, and now is past the first request's `deadline` | Needs you |
| `pending` | no *D*, inside the window | Admissions |

"Answered" means any *D* exists. The **effective verdict** is *D*'s verb, or its `verdict` for a ruling; an appeal
does not change it until a ruling lands. The **answer window** is the week file's `answer_window_h`, read once
when a request is written and stored as its `deadline`, so a later week edit never moves an open request between
owners. With no valid week file it is 24 h, and the Plan section says "default 24 h window: no valid week file". A passed
`ceiling.expires` or a `revisit_when` is shown as a note and never changes state in phase 1.

A row that fails validation or references an id with no opening row is skipped and counted. The count shows on the
page and in the role-load block; a bad line is never fatal. A source error is different: the ledger is `unknown`,
the page and the block say so, and nothing is shown as zero.

### 4. No rule admits in phase 1

Founder ruling, 2026-11-29: the rule-based fast path is cut from phase 1 and moves to phase 2, with the gate that
first reads its result. Phase 1 has no rule table, no exempt classes, no lane accounting and no `decided_by: rule`.

Every `request` writes one row and goes to the Overseer's queue. Before it writes, `request` prints every earlier
admission for the same ticket with its derived state (`prior: <id> <state>`), so a requester whose ticket the
census already admitted sees that verdict at once. It still writes the row: a prior verdict is shown, never applied.
A timeout never admits.

### 5. The week file

`~/.claude/orchestrator/programs/overseer.week.json`. The basename has a dot before `.json`, so `read_all` and
`load_manifests` skip it as a variant snapshot. Its only writer is `admit.py week --set <draft.json>`, which
validates strictly (unknown key, missing key, wrong type, duplicate line id, missing `core` line, or a NOW or burn
entry with both or neither of `ticket`/`program` refuses) and installs it by temp file plus `os.replace` under
`admissions.jsonl.lock`. The Overseer drafts it; the founder approves the shares before it is set.

The first `week --set` waits for one founder approval of the drafted file: the shares, the step per line and the
core finish line. That approval is recorded as a `Revised:` line on the goal page and as `approved_quote` in the
file. `--set` refuses a file with no `approved_quote`, a `week` that is neither the current nor the next ISO week,
and a ticket listed twice across the NOW and burn lists. Until the founder rules the steps, `current_step` holds
the literal `not yet ruled`. A week file whose `week` is not the current week still displays, marked
`stale week <id>`.

```json
{ "schema": "overseer-week/1",
  "week": "2026-W49",
  "set_at": "<RFC3339 UTC>", "session": "<writer session id>",
  "approved_quote": "<the founder's words>",
  "answer_window_h": 24,
  "lines": [
    { "line": "A", "finish_line": "<one line>", "current_step": "<one line>", "budget_lanes": 8,
      "now": [ { "ticket": "<id>", "note": "<one line>" }, { "program": "<slug>", "note": "<one line>" } ] },
    { "line": "core", "finish_line": "<one line>", "current_step": "<one line>", "budget_lanes": 10, "now": [] } ],
  "burn": [ { "ticket": "<id>", "note": "<one line>" } ] }
```

- `week` matches `^\d{4}-W\d{2}$`; the current week is Python's `isocalendar()` in UTC.
- `answer_window_h` is an int from 1 to 168. `budget_lanes` is an int ≥ 0. In phase 1 the NOW lists, the burn
  list and the budgets are display only: nothing counts lanes against a budget and no verb reads them to decide.
- `lines` holds exactly one `core` line and at least one front. The current goal has four fronts, so the file has
  five lines. `now` is in rank order; rank is the 1-based position.
- `admit.py week --show` prints the file and its validation result. It never edits.

### 6. Verbs and transport

Every verb takes `--session` (default `$CLAUDE_SESSION_ID`) and `--json`. Exit 0 on success, 1 on refusal, with
`refused: <reason>` on stdout.

```
admit.py request --ticket <id> --track <line|core|none> --kind spec|review|build|burn \
  --what "<line>" --why-now "<line>" --smallest-cut "<line>" --est-lanes <n> \
  [--program <slug>] [--track-step "<line>"] [--blocks A,B]
admit.py admit|amend|park|kill --program overseer --id <adm-…> --reason "<line>" \
  [--changes "<line>"] [--revisit-when "<line>"] [--rank NEXT|PARKED] [--supersede "<why>"] \
  [--cut "<line>"] [--review-tier light|standard|critical] [--lanes-max <n>] [--falsifiers-max <n>] [--legal-lane yes|no] \
  [--expires YYYY-MM-DD] [--note "<line>"]
admit.py appeal --id <adm-…> --text "<argument>" [--program <slug>]
admit.py withdraw --id <adm-…> --reason "<line>" [--program <slug>]
admit.py ruling --id <adm-…> --verdict admit|amend|park|kill --quote "<founder's words>" --reason "<line>" \
  [--changes …] [--revisit-when …] [ceiling flags] [--rank NOW|NEXT|PARKED|BURN]
admit.py ruling --new --ticket <id> --track <t> --kind <k> [--blocks …] [--track-step …] [--program …] <same decision flags>
admit.py mine --program <slug> | --session <id> [--all]
admit.py show --id <adm-…>
admit.py queue
admit.py rulings [--rank NOW|NEXT|PARKED|BURN]
admit.py week --set <draft.json> | --show
admit.py migrate-seed [--apply]
```

`mine` lists the caller's admissions with derived state. For `--program`, "mine" means rows whose `program` is the
slug, or whose `ticket` is bound in that program's manifest `bindings` (so census rows, which carry no program,
reach the manager that holds the ticket). A folded program's rows follow the fold: `mine` and delivery resolve
`World.owner(program)` first and read across `World.members(owner)`; a missing or cyclic owner prints a routing
problem and the delivery is ledger-only. `queue` lists every `pending`, `timed-out` and `appealed` id; it is the
Overseer's work list. `rulings` lists the founder's standing rulings grouped by `rank`, whatever week they were made.

**Transport.** The row is the message; `SendMessage` is the doorbell, exactly as in `coordinate.py ask`. The verb
prints a payload only when the contact resolves, and the sender sends it from a non-final message of its turn.

| Event | Recipient | When the recipient does not resolve |
|-------|-----------|-------------------------------------|
| `request` | `World.contact("overseer")` | `ledger-only: overseer <why>`; the row reaches the Overseer in its next role load's queue |
| `admit`, `amend`, `park`, `kill`, `ruling` | every requester of the id: `World.contact(program)` when its request has a program, else `World.resolve(session)`. A ruling on an id with no request goes to the programs whose `bindings` hold the ticket | `ledger-only: <why>`; the row reaches the requester at its next role load (`mine` block) |
| `appeal` | nobody | Prints "goes to the founder: it shows under Needs you on the index; the Overseer sees it at its next role load" |

Payload: `{"to": "<full session id>", "message": "[admission <id>] …", "notify_when_idle": true}`. A request's message
names the program or session, kind, ticket, track and `what`, and ends with the exact `admit.py admit|amend|park|kill
--program overseer --id <id> --reason "…"` command. A verdict's message names the verdict, the ceiling and the
requester's next step: start, apply the changes, stop and take the next item, or close it with the reason.

After every successful write, `admit.py` calls `render_state.write_index` (lazy import, while it still holds the
ledger lock, so renders publish in ledger order) and prints `index: <path>` or `index: not written: <why>`. The
payload carries the ledger's row count, shown on the page as `ledger @ row N`. The index page reloads itself, so
the founder's tab shows the new row without a manual step.

### 7. The `overseer` program

The Overseer is a normal manager program with slug `overseer`, run by one session titled **`[Manager] Overseer`**.
The title is a decision: with that prefix, `program_family.is_manager` (`program_family.py:33`), the mine pass and
the wrap-up roster pick it up with no code change. A title of `[Overseer]` would not.

| File | Writer (all existing except the two new ones) |
|------|-----------------------------------------------|
| `overseer.json` | The Overseer session, as its first act, per contract §Program state (every manager declares its own manifest). Keys: `program: "overseer"`, `goal` (the goal page's end goal in one line), `manager_session`, `map.issue` (the Overseer's tracker ticket), `snapshot_cmd` (`admit.py queue --json`, so the wake's snapshot step has a source), `next_forcing_function`, `updated_at`. Later writers: `work_state.py`, `coordinate.py`, and `role_brief.claim_owner`, which re-points `manager_session` and `updated_at` when a new session loads the role |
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
  steps 3 to 4 become "decide the queue". Work broken for a current customer and money errors are admitted by the
  Overseer by hand, at once; no rule does it in phase 1. At the first weekly plan it re-checks `blocks` on every
  core NOW row (the census set them from titles) and reports, from the rows alone: request count, time to first
  verdict, amend, park and kill counts, and timeouts. `overseer.md` joins the role version for slug `overseer`
  only, so a change to the duties re-versions the Overseer's ack and no other manager's.
- **Quiet periods.** After a batch the queue is empty. The Overseer records its forcing function as the next
  request message or the founder's weekly plan and stops; it arms no timer. A request sent while it does not
  resolve is ledger-only and is read at its next role load. Whether the Stop guard accepts that waiting state for
  a standing role is proven in the phase proof. If it does not, the guard change is its own ship, not this one.
- **Founder rulings.** A per-ticket founder answer is a `ruling` row and nothing else. `rulings-ledger.md` is not
  written: it holds standing harness rulings and is hashed into every manager's role version. Standing policy
  (budget shares, a not-now class) goes to the goal page as a `Revised:` line.
- **Mine checkpoint.** `mine_all.py` derives programs from manifests through `program_family`, and the checkpoint
  from the manager's last turn, so `overseer` gets one from its manifest's `manager_session`.
- **Account-switch coverage.** `wrapup_roster.py` lists it as a manager (title prefix), so it gets a checkpoint
  message; `switch_coverage.py` then requires its session in a handoff like any other.

### 8. The role-load print (display only)

`role_brief.brief` adds `admissions_lines(slug, session, now, programs)` right after `peers_lines`. It calls
`admit.admissions_block`. A failure degrades the load (`degraded: true`) and prints
`Admissions unreadable (<error>); run admit.py mine --program <slug> by hand.` It never blocks. Imports stay lazy.
Target: 250 ms and 4 KiB on a normal load, with `admissions_lines` timed alone on a monotonic clock (first call and
warm) against the live ledger before merge. Each id prints as one line, `id kind ticket track age`, then `what` cut
to 80 characters. An actionable id is never dropped: a block over 4 KiB prints whole and ends with
`over budget: <bytes>`.

For a manager, the block shows:

1. A header: `Admissions (advisory: phase 1 gates nothing)`, plus the skipped-row count when nonzero.
2. Its own `pending`, `timed-out` and `appealed` ids, never cut.
3. Its decisions this week (cap 8) and its parked ids with `rank` and `revisit_when`, NEXT before PARKED (cap 5),
   each with `+N more: admit.py mine --program <slug>`.
4. The week's NOW list: per line, the top 5 entries and `+N more: admit.py week --show`. With no valid week file,
   one line saying why.
5. The request command with the slug filled in.

For `overseer`, item 2 is the whole `queue`, never cut, and item 3 is replaced by each line's budget
and NOW count, then this week's founder rulings on ids the Overseer had answered.

### 9. The page

*Superseded in part by `2026-12-01-parked-work-pool.md` §11: the `parked` list is replaced by the `pool` key.*

`state_index.build_index` adds `"overseer": admit.page_model(now, programs_dir)` inside a `try`. On any exception it
adds `{"ok": false, "why": "<error>"}` and a problem row with source `Overseer`. `page_model` returns:

```
{ ok, why, goal: [<two lines from "## End goal">], week: {id, current, problem},
  lines: [{line, finish_line, current_step, budget_lanes, now: [...]}], burn: [...],
  pending: [{…, deadline}], decided_week: [...], parked: [{…, rank}], needs_you: [...],
  standing: {NOW: [...], NEXT: [...], PARKED: [...], BURN: [...]}, ledger_rows: <n>, bad_rows: <n> }
```

`renderIndex` draws three sections above Live programs, in this order:

1. **Plan.** The goal in two lines; one row per line (finish line, current step, budget lanes, the NOW
   list in rank order); the burn list.
2. **Admissions.** Pending requests with their age; this week's decisions with verdict, `decided_by` and ceiling
   (cap 30, then `+N more`); parked items with their rank and revisit condition, NEXT before PARKED, in a collapsed
   `details`; and the standing rulings as a count per rank with each list collapsed, whatever the week.
3. **Needs you.** Timed-out requests and appeals, each with the exact `admit.py ruling --id …` command. The viewer
   compares each pending request's `deadline` with its own clock on load and on its existing tick, so an overdue
   request moves here with no write and no render.

`build_overview.py` also calls `build_index`; it carries the same key and stays inside the 250 ms budget.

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

`--apply` rewrites only rows that lack `verb`. With none it prints `already migrated` and writes nothing, so a
second run is a visible no-op. Every rewritten line is validated in memory before the replace, and a failure writes
nothing. An existing `.pre-migrate` backup is never overwritten: the apply refuses and names it. The migration runs
before any other writer, and the writers enforce that order (§2).

### 11. Pass and no-op are different observables

| Check | Pass prints | No-op or refusal prints |
|-------|-------------|-------------------------|
| Prior admissions on `request` | `prior: <id> <state>` per earlier id | `prior: none` |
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
4. `test_4_request_prints_prior_admissions_and_still_writes_its_row`, and `prior: none` with no earlier id.
5. `test_5_overseer_verbs_need_overseer_and_refuse_ruled_or_appealed_ids`.
6. `test_6_appeal_only_from_requester_after_amend_park_or_kill`.
7. `test_7_request_is_idempotent_for_an_open_ticket_and_kind`.
8. `test_8_doorbell_payload_or_ledger_only_with_why`.
9. `test_9_week_set_validates_installs_atomically_and_keeps_old_file_on_refusal`.
10. `test_10_two_processes_same_ticket_and_kind_open_exactly_one_id`.
11. `test_11_corrupt_and_orphan_lines_counted_never_fatal`.
12. `test_12_page_model_sections_and_unknown_on_broken_week`.
13. `test_13_admissions_block_caps_own_by_program_or_bound_ticket_and_overseer_queue_uncut`.
14. `test_14_build_index_carries_overseer_and_a_problem_row_on_failure`.
15. `test_15_reader_tells_missing_empty_malformed_and_unreadable_apart_and_writers_refuse_on_error`.
16. `test_16_writers_refuse_until_the_seed_is_migrated`.
17. `test_17_second_requester_joins_the_open_id_and_the_verdict_follows_a_fold_to_its_owner`.
18. `test_18_overseer_refuses_timed_out_ids_and_needs_supersede_to_decide_again`.
19. `test_19_withdraw_only_by_a_requester_and_the_id_leaves_needs_you`.
20. `test_20_standing_rulings_by_rank_survive_the_week_rollover`, on the migrated fixture under a next-week clock.
21. `test_21_index_written_under_the_lock_carries_the_ledger_row_count`.
22. `test_22_block_prints_fixed_lines_and_reports_over_budget_instead_of_cutting`.

`test_coordinate.py` gains `test_19_resolve_returns_one_session_or_why` and a lock-order assertion on `takeover`
(graph lock, then coordination lock, with the nested append re-entering); all its existing tests pass unchanged
after the extraction. `test_role_brief.py` gains a case for the embedded block, one where a broken ledger degrades
the load without blocking it, and one where the Overseer block lists a founder ruling on an id it had answered.

## Acceptance

| Deliverable | Proof |
|-------------|-------|
| Strict ledger and verbs | `python3 -m unittest test_admit test_coordinate test_role_brief` green in `scripts/` |
| Seed rows valid | The apply is rehearsed on a byte copy first. Then `admit.py migrate-seed` dry run and `--apply` on the live ledger; `admit.py show --id adm-20261129-001` prints `ruled: admit`, `admit.py queue` prints an empty queue with no skipped rows, and `admit.py rulings` and the page both count 36 NOW, 12 NEXT, 16 PARKED and 1 BURN (65) |
| Week file | After the founder approves the draft (shares, steps, core finish line) and the goal page carries the `Revised:` line, `admit.py week --set <draft>` installs it; `admit.py week --show` prints it valid |
| `overseer` program | `/manager-role overseer` prints the queue block; `mine_all.py --dry-run` lists `overseer` with a checkpoint; `wrapup_roster.py` lists `[Manager] Overseer` under managers |
| Role-load print | `/manager-role <a second live program>` shows its admissions and the NOW list; the load's elapsed time and byte count are recorded on the ticket |
| Page | After a render, the index tab shows Plan, Admissions and Needs you above Live programs, read through `chrome.sh content` |
| **Phase proof** | A second live manager runs `admit.py request` for an off-list ticket and sends the printed payload. The Overseer session sees it in its queue, runs `admit.py park` (or `admit`) and sends the printed payload back. The requester's next role load shows the verdict, and the index shows the row moving from Pending to this week's decisions. The proof runs through the installed skill path after the merge and pull, and includes a quiet period: the Overseer idles past the presence window, a request goes ledger-only, and its next wake decides it. The ticket records both session ids, the resolved skill dir and commit SHA, the admission id with both rows, both message receipts, the requester's next role load, and the index tab before and after. A run from the worktree is a rehearsal and is labelled so |

## Later phases (out of scope here)

- **Phase 2 (narrow, 2026-11-29):** the spec-review admission check, `2026-11-30-spec-review-admission-check.md`.
  The fast path is not built.
- **Phase 3:** the headless-lane, Workflow and new-session gates, enforced in their scripts and hooks.
- **Phase 4:** a usage reader for the Claude pools, per-ticket actuals on each admission, and token budgets in
  place of lane counts.

Each later phase is confirmable only with live sessions, so each ships alone and bakes before the next.

## Open questions for the founder

Ruled on 2026-11-29. Question 3: the founder chose Opus 5.5 for the Overseer session. Questions 1 and 2 take the
recommended answer as a reversible default. Question 4 is a draft only: the first `week --set` waits for the
founder's approval of the shares, the steps and the core finish line (§5).

1. **Rewrite the 65 census rows once, in place, to the strict schema (§10)?** Recommended: yes. A backup is kept,
   every value is preserved, and the alternative is a second, looser row shape that every reader must handle
   forever.
2. **Should every manager request an admission before a new spec, review or build in phase 1, even though nothing
   enforces the answer?** Recommended: yes. Real
   traffic is what proves the protocol before the gates land. The alternative is requests only from the proof pair.
3. **Which model runs the Overseer session?** Recommended: Opus 5.5. Its work is bounded ranking over a fixed read
   set, and Fable 5.2 now needs a stated reason that Opus cannot settle it. The plan named Fable 5.2.
4. **The first week's lane budget per line.** Recommended: each line's budget equals its NOW count from the census
   (A 12, B 2, C 9, D 1, core 12), revisited at the first weekly plan. The budgets are display only in phase 1.

## Ships

| Ship | Scope items | Files and contracts | blockedBy | Dependency |
|------|-------------|---------------------|-----------|------------|
| 1 | The ledger and its writer, the week file, the `overseer` program, the role-load print, the page sections, the seed migration | Everything in §Files; the row schema (§2) and the week-file schema (§5) | none | none |

One commit series in keel, no cutover. The ledger already exists and is migrated once; the week file, the role-load
block and the page sections are additive; no reader of the ledger exists before this change.

## Spec-review tier

Standard: a behavior-bearing harness change with no access, money, tenancy or personal data, local files only, and
no enforcement.
