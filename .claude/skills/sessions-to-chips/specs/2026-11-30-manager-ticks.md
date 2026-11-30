# Stateless manager ticks

A program is driven by short headless **ticks**, not by a long-lived `[Manager]` session. The program's
state lives on disk and is the manager. A tick loads a bounded brief, grades what finished, records what
it decides, and exits. A deterministic **pump** starts ticks on events. Founder decisions from every
program go into one ledger and come back in one round. Nothing a program needs lives in a session or an
account, so an account switch costs nothing.

Status: draft for spec review, 2026-11-30. Tier: **critical** (high-level architecture, a cutover of
every program, account credentials).

## Why (measured)

- Over one week, manager sessions used 55% of all Claude usage. Each re-read 190k to 200k of context on
  every turn; one manager ran 2,464 turns; cache reads were 94% of all tokens. These numbers come from the
  usage RCA that commissioned this spec and are not re-measured here.
- The role already says "Compact at 120k" (`references/role.md:40`), and managers still ran at 190k+.
  A prose limit inside a conversation does not hold.
- Long conversations lose the goal. The founder asked that managers "follow up a long goal completion
  rather than get lost inside work and context".

## The design on one page

| Part | What it is | Lives in |
| --- | --- | --- |
| Program state | Manifest, bindings, events, `## VIEW`, plus a new `<slug>.tick.json` | `~/.claude/orchestrator/programs/`, shared by both accounts |
| Inbox | One JSON file per event, per program | `programs/inbox/<slug>/` |
| Pump | `tick_pump.py`: claims events, takes the program lock, picks an account, runs one tick, then launches the lanes the tick decided on | A script. No model, no tokens |
| Tick | `claude -p` on sonnet/medium with a bounded brief and an allowlisted tool set | One process, minutes long |
| Decisions | `decisions.jsonl`: every founder question from every program, and its answer | `programs/` |
| Overseer | The one standing desktop session: the founder's surface, one round of decisions | Desktop app, either account |

## Today, with citations

| Fact | Where |
| --- | --- |
| A manager is one desktop session titled `[Manager] <title>`, sonnet/medium, that never implements | `SKILL.md:9-11`, `SKILL.md:50-52` |
| Every wake runs `/manager-role <slug>`, which prints card, rulings, peers, admissions and the context brief, then writes `<slug>.role.json` | `scripts/role_brief.py:379-418`, `:573-619` |
| The Stop guard acts only on a desktop record titled `[Manager]`; any other session returns early | `~/.claude/scripts/manager_arm_guard.py:84`, `:808-818` |
| A manager may not stop WORKING without an armed wake recorded in `## AT-WAKE` | `references/manager-contract.md:212-320` |
| Lane completion reaches only the session that launched `spawn-lane.sh` with `run_in_background`; a detached launch notifies nobody | `scripts/spawn-lane.sh:89-102` |
| `spawn-lane.sh` cannot pick a Claude account; lanes run on the terminal `claude auth login` | `scripts/spawn-lane.sh:247-250`, `manager-contract.md:705-707` |
| Both accounts share one `HOME` and `~/.claude`; a switch swaps the OAuth token, not the hooks | `references/config-freshness.md:22-24` |
| The pool picker reads per-account snapshots from `~/.claude/run/claude-usage/`; stale or missing means unmeasured | `scripts/lane_pool.py:13-30` |
| That snapshot's only writer is the interactive statusline | `tooling/harness/context-bar.sh:25-62` |
| Founder decisions stay with each manager; the dispatcher never compiles a cross-program list | `SKILL.md:196-204` |
| The head writer resolves its writer through the desktop session store and refuses without a row | `specs/2026-11-16-account-switch-gaps.md:470-481` |
| Admission delivery is a SendMessage payload, else "ledger-only", read at the next role load | `scripts/admit.py:295-341` |

**What breaks today when the account changes mid-program:**

1. Every manager and child stays on the old account. The new account shows them as `Remote Control ·
   offline`, and a message to one is queued to nowhere (`SKILL.md:164-167`).
2. Session timers and app scheduled tasks are per account and do not fire while it is signed out
   (`specs/2026-11-16-account-switch-gaps.md:267-289`).
3. PR Auto-fix bindings stay with old-account sessions, so CI events go nowhere (same spec, `:332-345`).
4. A lane that finishes after the switch notifies a session nobody is in (`spawn-lane.sh:89-102`).
5. Headless lanes keep running on the terminal login, which a desktop switch does not touch.
6. Every manager must reload its role (`ack_status` returns `new_session`, `role_brief.py:131-145`) and
   rewrite its head (`role_brief.py:252-277`).
7. Headroom is not measured on this machine: `ls -d ~/.claude/run/claude-usage` prints "No such file or
   directory" (2026-11-30), so every pick falls back to unmeasured.

Modes 2 and 3 (mine and wrap-up, `SKILL.md:95`, `SKILL.md:206`) exist to repair items 1 to 6. With ticks,
items 1 to 4 and 6 cannot happen, because no session holds anything. Item 5 is fixed by per-tick account
choice (decision 4). Item 7 stays a gap that decision 4 works around.

## Decision 1 — the tick's unit and runtime

**Chosen: a headless `claude -p` run, started only by the pump**, on sonnet at effort medium, the manager
policy today (`SKILL.md:50-52`). Overseer ticks run Opus, the model the Overseer spec recommends
(`specs/2026-11-29-overseer-admission.md:461-462`). A tick never raises its own model; a judgment it cannot
settle becomes a decision row or an admitted Opus lane.

**Context budget: 40,000 tokens at the tick's largest request**, 5x below the measured 200k.

- **By construction.** The prompt is `tick_brief.py --program <slug>`, capped at 300 lines and 24 KB. A
  lane outfile is read only through `tick.py slice`, which returns at most 4 KB.
- **Hard stops.** `--max-turns 40` and `--max-budget-usd 1.00`; `spawn-lane.sh:489-492` already passes both.
- **Measured.** The pump starts each tick with `--session-id <uuid>`, as `spawn-lane.sh:487-488` does for
  lanes. Headless runs persist a transcript with per-request `usage`. Probe, 2026-11-30: the last claude
  rows of `~/.claude/state/lane-parents.jsonl` each had a transcript under `~/.claude/projects` whose
  assistant rows carry `input_tokens`, `cache_read_input_tokens`, `cache_creation_input_tokens` and
  `output_tokens` (two lanes peaked at 134,090 and 141,272 cache-read tokens). `tick_report.py` reads each
  tick's peak and fails a ship's proof when p95 is over 40k.

**What a tick may do:** read the brief, lane slices and artifacts (`git log`, `git diff --stat`, `gh pr
view`); run `tick.py` (grade, dispatch, wait, done, slice, close), `admit.py` (request, gate, withdraw,
mine), `work_state.py` (snapshot, bind, carrier, retire) and `decide.py ask`; edit only `## VIEW` in its
own `<slug>.state.md`.

**What it may not do:** start sessions, send messages, merge, push, deploy, implement, spawn sub-agents or
Workflows, call ScheduleWakeup or AskUserQuestion, or launch a lane. It records a dispatch intent, and the
pump launches it after the tick closes. The pump passes exactly this list as `--allowedTools`, with
`--permission-prompts none` as lanes do (`spawn-lane.sh:494`), so a disallowed tool is denied, not asked.

**Rejected: a short desktop session per tick.** A desktop session belongs to one account (`SKILL.md:23`).
A dispatcher-started session cannot start children until the human speaks in it (`SKILL.md:64-67`). Sends
pause after about 10 messages since the human last typed (`SKILL.md:158`). Each breaks an unattended
program.

**Rejected: keeping managers and compacting harder.** The 120k rule already exists and was not met, and
compaction keeps the conversation, which is what loses the goal.

**Cost accepted.** Headless runs load no interactive-OAuth MCP (`spawn-lane.sh:62-63`). A program whose
tracker `snapshot_cmd` needs one cannot be ticked until it has a CLI adapter. Ship 1's census names any.

## Decision 2 — state schema, one owner per fact

| Fact | Owner (the only writer) | File | Change |
| --- | --- | --- | --- |
| Goal, finish line (`gates`), map, repos | Manifest, hand edits as today | `<slug>.json` | Reused. Gains `driver: "ticks"` during migration only |
| Open lanes, carriers, tickets | `work_state_store.py` | `<slug>.json` `bindings` | Reused unchanged |
| Status, next step, wake conditions, handled events, last tick | `tick.py close` | `<slug>.tick.json` (`tick/1`) | **New.** Replaces `## AT-WAKE` |
| Grades, dispatch intents, decisions asked | `tick.py` via the events append | `<slug>.events.jsonl` | Reused, new event kinds |
| Narrative and judgment | the tick, by Edit | `<slug>.state.md` `## VIEW` | Reused. The head is written by `close` |
| Founder questions and answers | `decide.py` via `jsonl_ledger` | `decisions.jsonl` | **New.** Replaces `grills/<slug>-<date>.md` (`manager-contract.md:1011-1023`) |
| Admission rows | `admit.py` | `admissions.jsonl` | Reused; transport changes (decision 7) |
| Events not yet handled | `tick_pump.py enqueue` | `inbox/<slug>/*.json` | **New** |
| Tick runs: start, end, account, usage, outcome | `tick_pump.py` | `ticks.jsonl` | **New** |
| Account cap marks | `tick_pump.py` | `~/.claude/run/tick-accounts.state.json` | **New** |

`tick/1` is a strict schema:

```
{program, rev, status: WORKING|WAITING|DONE|PARKED, next: "<one line>",
 wake_on: [{kind: lane|pr|ticket|admission|decision|peer, key}], wake_at: ISO|null,
 handled: [<event id>, ... last 200], last_tick: {id, account, started, closed, outcome}}
```

**What a tick reads** is the brief: `tick.json`; the manifest's goal, gates and map line; one `work_state.py
snapshot` summary (flags and frontier); its claimed events with payloads; its open decisions and answers;
`admit.py mine --program <slug>`; the rulings in force; the role card; and the `render_state.py --context`
digest, capped at 60 lines (`specs/2026-11-03-manager-state-viewer.md:233-244`). Because the card is in
the brief, every tick runs the current role, and the ack file `<slug>.role.json` has nothing left to prove.

**What a tick must write before exit**, checked mechanically by `tick.py close`:

1. Every event id handed to the tick is in `handled`, with a disposition row in events (graded, acted, or
   ignored with a reason).
2. Every `lane-finished` event has a `grade` row: verdict `pass|fail|salvage` and an artifact reference.
   An envelope alone never counts.
3. Every dispatch intent names a ticket that has a binding.
4. `WORKING` or `WAITING` has a non-empty `wake_on`, a `wake_at`, or a pending intent. This is today's
   armed-wake rule made mechanical.
5. Every question the tick raised is a `decisions.jsonl` row. AskUserQuestion is denied, so there is no
   other channel.
6. `rev` advances by exactly one. `close` then writes the state-file head itself, as writer `tick:<id>`.

A failed check exits 5. The pump treats that as a failed tick: events stay unacked and no intent launches.
"Learned something and did not write it" cannot pass, because every input reaches a tick only as an event
id that `close` checks. After exit, the pump also confirms that `tick.json`'s `last_tick.id` is this tick.

**Deleted:** the `## AT-WAKE` block and its template and parsers (`manager-contract.md:438-470`);
`<slug>.role.json`; `grills/*.md`; the child-notes relay. Hand-written `<slug>.mission.md` files have no
owner in the skill — `grep -rn '\.mission\.md' --include='*.md' --include='*.py' --include='*.sh' .`, run
in the skill and excluding `specs/`, printed nothing (2026-11-30), while 30 exist live — so `adopt` moves
each to `<slug>.notes/`.

**Changed:** `state_view.py --write-head` accepts `--writer tick:<id>`, because a tick has no desktop store
row and the writer refuses without one; `read_head` accepts that writer form.

## Decision 3 — wake events and the scheduler

**Chosen: every producer appends to the inbox through `tick_pump.py enqueue`, which then kicks a detached
`tick_pump.py drain --program <slug>`.** A launchd agent runs `tick_pump.py sweep` every 10 minutes for
timers and external state. The waker is a script, not a model.

| Event | Producer |
| --- | --- |
| `lane-finished`: the LANE RESULT line plus outfile path | `spawn-lane.sh`'s exit trap (`:126-135`), when the pump set `TICK_PROGRAM` |
| `admission-decided` | `admit.py _deliver` (decision 7) |
| `founder-answered` | `decide.py answer` |
| `peer` | `coordinate.py` ask, reply or ruling addressed to a program |
| `pr-changed`, `ticket-changed` | `sweep`, for programs whose `wake_on` names them, through the existing TTL tiers (`work_state_sources.py`) |
| `timer` | `sweep`, when `wake_at <= now` |
| `kick` | the founder or the Overseer, by hand |

**One tick per program.** `drain` takes a non-blocking flock on `programs/<slug>.tick.lock` for the tick's
life. If the lock is held, `drain` exits and the event waits in the inbox. After a tick exits, the same
`drain` re-checks the inbox. A drain runs at most 3 ticks in a row and leaves the rest to `sweep`, so a
tick that keeps waking itself cannot loop. At most 3 ticks run at once machine-wide.

**Concurrent events.** `drain` claims every inbox event by renaming it into `inbox/<slug>/claimed/<tick id>/`.
One tick sees all of them in one batched turn, as the role asks today.

**A tick that dies mid-flight.** The kernel releases the flock. Its claimed directory has no `end` row in
`ticks.jsonl`, so the next `drain` moves those events back and re-runs. This is safe because a tick's only
immediate writes are idempotent: `admit.py request` answers "already open" with no new row
(`admit.py:153-159`), `decide.py ask` dedupes on `(program, key)`, and bind and carrier are keyed. Lanes
launch only after a successful `close`, from intents keyed `(program, ticket, attempt)`, so a dead tick
launches nothing. Two failures of one claim set stop the retries: the pump writes a `decisions.jsonl` row
("tick failed twice") with both transcript paths.

**Rejected: the Overseer session wakes ticks** (the direction as written). A standing model session pays a
context re-read on every event, the exact cost this spec removes. It is per account, so its timers stop on
a switch (breakage items 1 and 2). A script cannot wake it without a send, and sends pause after about 10
(`SKILL.md:158`). The Overseer stays the founder's surface (decision 5). This is open founder decision 1.

**Rejected: polling from a model session.** The continuation policy bans it (`manager-contract.md:138-163`);
`sweep` is a zero-token script.

## Decision 4 — accounts designed in

**Nothing a program needs lives in a session or an account.** All state sits under `~/.claude`, which
both accounts share (`config-freshness.md:22-24`). A tick has no session to lose and no checkpoint to
write, so Modes 2 and 3 have no job left.

**Per-tick account choice.** `~/.claude/run/tick-accounts.json` maps short labels to macOS keychain item
names; it holds no email and no token. For each tick the pump applies `lane_pool.py`'s Claude rule (the
measured account closest to its limit with room left), skips any account marked capped, and injects that
account's long-lived token (`claude setup-token`, present in the installed CLI) into the tick's
environment. With no measured account it uses the default terminal login, as lanes do today.
`spawn-lane.sh` gains the same `--account <label>`, which deletes its "cannot select a Claude account"
branch (`spawn-lane.sh:247-250`).

**A cap mid-tick.** The envelope reports an error, or the exit code is non-zero, before `close` ran. The
pump marks the account `capped_until` (the reset time when the error carries one, else now plus 60
minutes), returns the claimed events to the inbox, and re-runs the tick at once on the next account.
Because effects wait for `close`, the re-run is a clean replay. If every account is capped, the program
waits and `sweep` retries after the earliest `capped_until`.

**What reads headroom.** `lane_pool.py` reads the statusline snapshots. They do not exist on this machine
(breakage item 7), so ship 1 runs reactive cap failover only. A headless headroom reader is owed work.

**Rejected: one terminal login, switched by hand.** That is breakage item 5; it keeps a human in each switch.

## Decision 5 — the founder's surface

**Decisions queue in `decisions.jsonl`**, through `jsonl_ledger` for the lock and validated append. Row
kinds: `ask` (id, program, question, options, recommended, why, blocks, tick id), `answer` (id, answer,
the founder's words, ts) and `withdraw`. The program key resolves through `program_family.terminal_owner`,
so an answer to a folded program reaches its owner.

**One round in one place.** In the Overseer session, `decide.py round` prints every open ask across
programs, grouped by program, recommended answer first, plus every admission id the founder holds (timed
out or appealed) from `admit.py queue`. The Overseer puts the whole frontier in one turn (grill format, or
AskUserQuestion in batches of 4). Each answer runs `decide.py answer --id <id> --quote "<words>"`, which
enqueues `founder-answered` to that program. An admission answer still runs `admit.py ruling`
(`admit.py:465-499`). When `sweep` sees new open asks, it posts one macOS notification ("N decisions
owed"), at most once an hour.

**Talking to one program in depth.** The founder opens a desktop session and runs `/program <slug>`. It
loads the same tick brief and runs as an **interactive tick**: the same verbs and the same `tick.py
close`. It holds the program's tick lease (a lock file with the session id and a 2-hour expiry, renewed by
each verb), so the pump queues events behind it. It closes when the founder is done and stops at 80k
context. The next conversation starts fresh from disk, so a long-lived manager cannot re-form.

**Replaced:** `SKILL.md:196-204` ("Founder decisions stay with their manager") and the grill-chip steps
(`manager-contract.md:1011-1023`).

## Decision 6 — the Overseer's own context

The standing Overseer session does only the founder round and hand kicks. It reads no program state
beyond `decide.py round`, capped at 150 lines.

- **Admission verdicts move out of it** into Overseer ticks: headless Opus, one per batch of pending
  requests. They read the same four things `references/overseer.md:15-20` names and decide every queued id
  in one batch (`overseer.md:51-54`).
- **The session rotates at 60k context.** It loses nothing, because nothing lives in it; a fresh session
  runs `/overseer` and loads the round.
- **Enforcement.** Ship 2 adds a private-harness Stop check for `[Overseer]` titles: shadow first, then
  enforce, as the head check did (`specs/2026-11-16-account-switch-gaps.md:525-534`).

**Rejected: a standing Overseer that also decides admissions and relays events.** Every request and event
would land in one conversation, which rebuilds the 200k session under a new name.

## Decision 7 — admission without a manager session

The policy is unchanged; only the transport and the identity change.

- **Request.** `admit.py request --program <slug>` already works without a session (`admit.py:141-147`).
- **Verdict.** An Overseer tick runs `admit.py admit|amend|park|kill|join --program overseer`. The decider
  must be the overseer program and must not be a requester (`admit.py:364-376`); a tick satisfies both.
- **Delivery.** `_deliver` (`admit.py:315-341`) enqueues `admission-decided` into the owner program's
  inbox instead of printing a SendMessage payload; the row stays the message. Requests enqueue to
  `overseer`. The doorbell (`admit.py:124-131`) is deleted.
- **The spec-review gate needs program identity.** `gate` refuses without a session (`admit.py:267-268`),
  and its requester test compares sessions (`admit.py:237`, `_same_requester` at `:113-121`). Every tick
  is a new session, so each tick would file again. `gate` gains `--program`, and the requester test uses
  the program family.
- **Fix rounds** are unchanged: the intent carries `--admission <id>`, and `spawn-lane.sh` refuses an
  unadmitted `Role: fix` lane through the read-only `lane-check` (`spawn-lane.sh:36-40`).

## Decision 8 — migration and rollback

**Per-program cutover is atomic:** a program is driven by ticks or by a manager, never both. A manager
hands over in its last turn:

1. Run `tick.py adopt --program <slug>`. It converts the last `## AT-WAKE` to `tick.json`, converts open
   grill items to `ask` rows, moves `.mission.md` to `.notes/`, and sets `driver: "ticks"`.
2. Rename the session off `[Manager]`; otherwise the Stop guard blocks it as a program whose state it
   cannot find (the guard's `no_state_file` reason).
3. Archive the session.

**Order:** one pilot program in ship 1; in ship 2 the rest, quietest first, one at a time; the `overseer`
program last, since its session becomes the founder surface. Coexistence is bounded: ship 3 lands within
7 days of the last adopt.

**Deleted in ship 3, so exactly one architecture remains.** The build lane prints each name's consumers
with `grep -rn <name>` before deleting it.

- **Skills:** the `manager-role` skill; in `role_brief.py`, the ack, `--status` and `claim_owner`. The card
  and rulings move into `tick_brief.py`.
- **Private harness:** the Stop guard (`~/.claude/hooks/manager-arm-guard.sh`,
  `~/.claude/scripts/manager_arm_guard.py`, its test, its `settings.json` entry, the `manager-*-check`
  enforce and off files).
- **Mode 3:** `wrapup_roster.py`, `wrapup_status.py`, `WRAPUP_MESSAGE.md`, `WRAPUP_UNMANAGED_MESSAGE.md`.
- **Mode 2's manager relay:** `mine_all.py`, `mine_report.py`, `mine_session.py`, `switch_coverage.py`,
  `coverage_audit.py`, `CATCHUP_MESSAGE.md`. `handoff_sweep.py` stays, run by `sweep` once a day; its rows
  become `ask` rows.
- **Contract sections:** the resume tick (`manager-contract.md:260-289`); the advance tick (`:1083-1118`)
  with `test_advance_tick.py`; "No stop without an armed wake" (`:212-320`), which becomes `close` check 4;
  the child-session model (`role.md:41`, `manager-contract.md:717-740`); the AT-WAKE template.
- **`SKILL.md`** is rewritten around ticks, the pump and the founder round.

**Rollback.** Before ship 3, `tick.py release --program <slug>` reverses `adopt`: it writes AT-WAKE from
`tick.json`, sets `driver` back, and asks the founder to start a `[Manager]` session with `/manager-role
<slug>`. After ship 3, revert the ship 3 commit, then release. The new files are additive, and the
manifest gains only `driver`.

## Ships

A runtime path whose correctness only live programs prove ships in sequence under the runtime carve-out,
one observable change per ship.

| Ship | Contents | Expected files | Proof |
| --- | --- | --- | --- |
| 1 | Tick runtime, pump, `tick/1`, close checks, lane event hook, head writer, baseline report; one pilot program cut over, on the terminal login | `scripts/tick.py`, `tick_pump.py`, `tick_brief.py`, `tick_report.py` and their tests; `spawn-lane.sh`; `state_view.py`; `references/tick.md`; a new `SKILL.md` section | The pilot goes from one open map ticket to a merged, graded lane across at least 3 ticks with no human message; every `ticks.jsonl` row is closed; p95 peak context is at most 40k |
| 2 | `decisions.jsonl` and the round, Overseer ticks, admission transport and `gate --program`, per-tick accounts and cap failover, the Overseer Stop check (private, shadow), every program adopted | `scripts/decide.py`, `admit.py`, `admit_views.py`, `coordinate.py`, `tick_pump.py`; the private guard | One round answers asks from at least 2 programs, and each answer starts a tick there. A forced cap (an account marked capped by hand) re-runs a tick on the other account with no lost event |
| 3 | Delete the legacy list in decision 8 | Deletions, plus the `SKILL.md`, `role.md` and contract rewrite | Each deleted name's `grep -rn` prints nothing outside `specs/`; the unit suite passes |

**Target: weighted tokens per program-day at most 25% of the baseline; above 50% is a hard fail.**

- **Weighted tokens** = input + 1.25 x cache writes + 0.1 x cache reads + 5 x output, with Opus counted
  double. The weights live in one table in `tick_report.py`, and both sides use it.
- **A program-day** is a day with at least one manager turn (baseline) or one tick (new).
- **Baseline:** `tick_report.py baseline --days 7`, run before the pilot's adopt. It reads every
  `[Manager]` session's full transcript chain (`transcript_chain.py`), because the store's `cliSessionId`
  names only the newest transcript (`references/account-switch.md:54-61`).
- **New side:** `tick_report.py ticks --since <adopt>`, reading tick transcripts by the session ids in
  `ticks.jsonl`.
- **Readings:** the pilot after 3 program-days, the fleet 7 days after ship 2. Output goes to
  `~/.claude/analytics/tick-usage.jsonl`.

**Owed, outside these ships:** a headless per-account headroom reader (breakage item 7), and Auto-fix
bindings for PRs that lanes open, since headless runs cannot call `ccd_pr`.

## Founder decisions (ruled 2026-11-30)

The founder approved all five recommended answers on 2026-11-30.

1. **Who wakes ticks: the zero-token pump.** The Overseer is the founder's surface only. Rejected: the
   Overseer session waking ticks. Evidence is in decision 3.
2. **The pilot program: chosen by the coordinating session** from programs with an open map, a CLI
   tracker adapter and no production deploy owed in the next 3 days. The founder is told which before
   ship 1 is built.
3. **Account credentials: one `claude setup-token` token per account in the macOS keychain**, injected
   per tick and lane. This takes one human step per account. Rejected: a single terminal login switched
   by hand.
4. **Admission verdicts: headless Opus Overseer ticks.** Rejected: the standing Opus session deciding
   them.
5. **Modes 2 and 3: deleted in ship 3**, keeping only `handoff_sweep.py` as a daily sweep. Rejected:
   keeping `mine_all.py` for non-manager sessions.

## Evidence

**Read in full:** `SKILL.md`; `references/` `role.md`, `overseer.md`, `account-switch.md`,
`rulings-ledger.md`, `manager-contract.md`, `config-freshness.md`, `consolidation.md`, `lifecycle.md`,
`codex-runtime.md`; `specs/` `2026-11-29-overseer-admission.md`, `2026-11-30-spec-review-admission-check.md`,
`2026-12-01-parked-work-pool.md`, `2026-11-25-managers-coordinate.md`, `2026-11-16-account-switch-gaps.md`,
`2026-11-17-folded-mission-survives.md`; `manager-role/SKILL.md`; `scripts/role_brief.py`.

**Read in part:** `specs/2026-11-03-manager-state-viewer.md` (owners, cost, context brief);
`scripts/admit.py` (lines 1-410, 465-503, 586-600, 657-773); `scripts/work_state.py` (docstring, `derive`,
`run_snapshot`); `scripts/spawn-lane.sh` (lines 1-135, 160-170, 230-256, 299-335, 486-558);
`scripts/lane_pool.py` (docstring and rules); `test_advance_tick.py` (header);
`tooling/harness/context-bar.sh:25-62`; the private Stop guard (docstring, `own_record`, `main`); and the
docstrings and CLIs of `mine_all.py`, `wrapup_roster.py`, `wrapup_status.py`, `switch_coverage.py`,
`handoff_sweep.py`, `coordinate.py`, `state_view.py`, `consolidation_check.py`, `state_brief.py`,
`work_state_store.py`, `admit_views.py`, `admit_schema.py`, `jsonl_ledger.py`, `lane_artifact.py`,
`work_state_sources.py`, `program_family.py`. **Not read:** the `*.review.md` and `prompts/` files.

**Probes, 2026-11-30:**

- `ls -d ~/.claude/run/claude-usage`: no such directory.
- `claude --help`: lists `--allowedTools`, `--disallowedTools`, `--max-budget-usd`, `--append-system-prompt`
  and `--output-format`; `claude setup-token` is listed.
- `ls ~/.claude/run`: among the guard switches only `manager-page-check.enforce` is present.
- `ls ~/.claude/orchestrator/programs`, names only: 85 `.json`, 77 `.state.md`, 21 `.role.json`,
  30 `.mission.md`; `admissions.jsonl`, `coordination.jsonl` and `overseer.json` present.
- Lane transcript usage: see decision 1, "Measured".

**Unverified:**

- Whether `claude -p` honours a per-process long-lived token (for example `CLAUDE_CODE_OAUTH_TOKEN`) over
  the stored login. Ship 2's proof must show it with `claude auth status` under each token.
- Whether the `-p` JSON envelope carries rate-limit headroom, and whether a cap error carries a parseable
  reset time.
- That a lane detached by the pump outlives the pump and still fires its exit hook. Ship 1 must show it.
- The 55% / 94% / 2,464 figures, which come from the commissioning RCA.
