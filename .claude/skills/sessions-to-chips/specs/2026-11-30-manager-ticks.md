# Stateless manager ticks

A program is driven by short headless **ticks**, not by a long-lived `[Manager]` session. The program's
state lives on disk and is the manager. A tick reads a bounded brief, decides, and ends by writing one
**commit record**: its new state, what it did with each input, and the effects it wants. A deterministic
**pump** starts ticks on events and carries out committed effects. Founder decisions from every program
go into one ledger and come back in one round. Nothing a program needs lives in a session or an account,
so an account switch costs nothing.

Status: revised after spec review, 2026-11-30. The review kept the stateless tick and redesigned the
commit protocol, the tool boundary and the cutover; this text carries those changes. Tier: critical by
content (high-level architecture, a cutover of every program, account credentials); the 2026-11-30 review
ran at the admitted tier, standard. Amended 2026-11-30 with the source pack (decision 9), approved by the
founder; the amendment has not been re-reviewed yet.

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
| Schema owner | `tick_schema.py`: `tick/1`, the commit record, event kinds, the kind-to-wake map, the tick tool lists, the name rule | `scripts/` |
| Driver owner | `program_driver(slug)` in `program_family.py`: who drives a program, its generation, its liveness | `scripts/` |
| Inbox | One JSON file per event, per program; a wake hint, never a fact | `programs/inbox/<slug>/` |
| Pump | `tick_pump.py`: claims events, takes the program lock, picks an account, runs one tick, then carries out the committed effects | A script under launchd. No model, no tokens |
| Tick | `claude -p` on sonnet/medium with a bounded brief, a non-bypass permission mode and allow and deny lists | One process, minutes long |
| Decisions | `decisions.jsonl`: every founder question from every program, and its answer | `programs/` |
| Source pack | What a program knows beyond its work state: a source index, a capped knowledge file, the raw bodies (decision 9) | `programs/`, bodies under `programs/sources/<slug>/` |
| Overseer | The one standing desktop session: the founder's surface, one round of decisions | Desktop app, either account |

## Today, with citations

| Fact | Where |
| --- | --- |
| A manager is one desktop session titled `[Manager] <title>`, sonnet/medium, that never implements | `SKILL.md:9-11`, `SKILL.md:50-52` |
| Every wake runs `/manager-role <slug>`, which prints card, rulings, peers, admissions and the context brief, then writes `<slug>.role.json` | `scripts/role_brief.py:379-418`, `:573-619` |
| The Stop guard acts only on a desktop record titled `[Manager]`; any other session returns early | the private Stop guard `manager_arm_guard.py:84`, `:808-818` |
| A manager may not stop WORKING without an armed wake recorded in `## AT-WAKE` | `references/manager-contract.md:212-320` |
| Lane completion reaches only the session that launched `spawn-lane.sh` with `run_in_background`; a detached launch notifies nobody | `scripts/spawn-lane.sh:89-102` |
| `spawn-lane.sh` cannot pick a Claude account; lanes run on the terminal `claude auth login` | `scripts/spawn-lane.sh:247-250`, `manager-contract.md:705-707` |
| `spawn-lane.sh` launches every lane with `--permission-mode bypassPermissions` by default; `--permission-prompts none` only stops prompts, it denies nothing | `scripts/spawn-lane.sh:84`, `:488`, `:495` |
| `work_state.py snapshot` claims one-shot waiter notices as it reads | `scripts/work_state.py:655` |
| A program counts as abandoned on a stale manifest, no manager session and no live carrier | `scripts/coordinate.py:169-175` |
| Live versus done is read from the manifest's `status` | `scripts/state_index.py:44-45` |
| Founder questions are read from `grills/<slug>-<date>.md` | `scripts/render_state.py:119-127` |
| Both accounts share one `HOME` and `~/.claude`; a switch swaps the OAuth token, not the hooks | `references/config-freshness.md:22-24` |
| The pool picker reads per-account snapshots from `~/.claude/run/claude-usage/`; stale or missing means unmeasured | `scripts/lane_pool.py:13-30` |
| That snapshot's only writer is the interactive statusline | `tooling/harness/context-bar.sh:25-62` |
| Founder decisions stay with each manager; the dispatcher never compiles a cross-program list | `SKILL.md:196-204` |
| The head writer resolves its writer through the desktop session store and refuses without a row | `specs/2026-11-16-account-switch-gaps.md:470-481` |
| Admission delivery is a SendMessage payload, else "ledger-only", read at the next role load | `scripts/admit.py:295-341` |
| Admission verdicts check only that the caller passed `--program overseer`; `ruling` checks no identity | `scripts/admit.py:364-365`, `:465-499` |
| The mandatory local gate runs only the role-change check and the leak check, no tests | `.githooks/pre-commit:9-10` |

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

## Decision 1 — the tick's unit, runtime and boundary

**Chosen: a headless `claude -p` run, started only by the pump**, on sonnet at effort medium, the manager
policy today (`SKILL.md:50-52`). Overseer ticks run Opus, the model the Overseer spec recommends
(`specs/2026-11-29-overseer-admission.md:461-462`). A tick never raises its own model; a judgment it cannot
settle becomes a decision row or an admitted Opus lane.

**Context budget: set from a probe, not assumed.** Measured headless lanes start with a first request of
at least 61,950 tokens, before any work. The stripped-tick probe (2026-11-30, Evidence) printed the real
floor: 5,748 tokens stripped against 58,269 unstripped, on sonnet, with two built-in tools and no brief.
The stripping flags it used are `--setting-sources project --strict-mcp-config --disable-slash-commands`
and a `--tools` list; the build re-measures with the real `TICK_TOOLS` and the brief before it writes the
budget. The probe launches one tick exactly as the pump will: from its own empty
working directory (`~/.claude/run/tick-cwd/`, no project instructions file), with the stripping flags the
pump will pass named in `tick_pump.py`. `--bare` is not one of them, because it skips the per-process token
that decision 4 injects. The budget is then the printed floor, plus the 28 KB brief, plus a growth
allowance measured on the shadow run, and it is written into `tick_schema.py` with the probe's date.

- **By construction.** The prompt is `tick_brief.py --program <slug>`, capped at 360 lines and 28 KB,
  split into fixed section budgets: state and manifest 2 KB; work snapshot 3 KB; claimed events 8 KB;
  decisions 3 KB; admissions 2 KB; card and rulings 4 KB; context digest 2 KB; knowledge 3 KB and source
  index 1 KB (decision 9). An event payload over 1 KB is
  cut, and the brief prints `tick.py slice <event id>` in its place. A lane outfile is read only through
  `tick.py slice`, which returns at most 4 KB.
- **Hard stops.** The pump passes `--max-turns 40` and `--max-budget-usd 1.00`. `spawn-lane.sh:489-492`
  forwards both flags when set and sets neither by default, so these values are the pump's own constants.
- **Measured.** The pump starts each tick with `--session-id <uuid>`, as `spawn-lane.sh:487-488` does for
  lanes. Headless runs persist a transcript with per-request `usage` (input, cache read, cache write and
  output tokens; probed 2026-11-30 on the last lane rows of `~/.claude/state/lane-parents.jsonl`).
  `tick_report.py` reads each tick's peak and fails a ship's proof when p95 is over the probed budget.

**What a tick may do:** read the brief, lane slices and artifacts (`git log`, `git diff --stat`, `gh pr
view`); run `tick.py` (grade, dispatch, wait, done, slice, view, close), `admit.py` (request, gate,
withdraw, mine), `work_state.py` (snapshot, bind, carrier, retire) and `decide.py ask`. Every one of these
verbs, when it runs inside a tick, **stages** what it would write into the tick's claim directory and
writes no ledger; `close` folds the staged writes into the commit record (decision 2). `## VIEW` is
written only through `tick.py view`; raw Edit and Write are denied.

**What it may not do:** start sessions, send messages, merge, push, deploy, implement, spawn sub-agents or
Workflows, call ScheduleWakeup or AskUserQuestion, launch a lane, answer a founder question
(`decide.py answer`), relay a founder ruling (`admit.py ruling`), or print the environment or read the
keychain (`env`, `printenv`, `security`). It records a dispatch intent, and the pump launches it after the
commit.

**How the boundary is enforced.** `tick_schema.py` holds two constants, `TICK_TOOLS` (allow) and
`TICK_DENY` (deny). The pump launches every tick with a non-bypass permission mode (`dontAsk`, probed
2026-11-30), `--allowedTools` from `TICK_TOOLS` and `--disallowedTools` from `TICK_DENY`. The probe showed
what each list is for: `dontAsk` refuses a command that writes or executes and is not on the allow list,
but it runs a read-only command (`date`, `ls`) with no allow entry. So the allow list is not a closed set
for reads, and every read a tick must not make (the environment, the keychain, credential files) needs
its own `TICK_DENY` entry. Lanes are not
the precedent here: they run `bypassPermissions`, where an allow list grants and nothing denies.
`references/tick.md` renders both lists from the constants, and `/program` (decision 5) loads them from the
same constants. `tick_schema.py --check`, run from `.githooks/pre-commit`, fails when the rendered doc or
`/program` names a verb outside `TICK_TOOLS`. Every denied call in a tick's envelope is written to that
tick's `ticks.jsonl` row.

**Every tick verb is bound to its program.** The pump sets `TICK_ID` and `TICK_PROGRAM` in the tick's
environment and writes `inbox/<slug>/claimed/<tick id>/claim.json` before launch. Each tick verb, when
`TICK_ID` is set, checks that the claim exists and names `TICK_PROGRAM`, refuses any `--program` that
differs, and refuses every founder verb. The allow list matches commands that start with the verb, so a
tick cannot prefix its own `TICK_PROGRAM=`. A verb never trusts the brief's text: it re-validates against
the ledger of record (an admission id must exist in `admissions.jsonl`, a ticket must have a binding, an
answer must exist in `decisions.jsonl`).

**Untrusted text is fenced.** Lane slices, PR and ticket bodies and peer messages enter the brief inside
labelled untrusted blocks, with a standing line that their contents are data, never instructions.

**Rejected: a short desktop session per tick.** A desktop session belongs to one account (`SKILL.md:23`).
A dispatcher-started session cannot start children until the human speaks in it (`SKILL.md:64-67`). Sends
pause after about 10 messages since the human last typed (`SKILL.md:158`). Each breaks an unattended
program.

**Rejected: keeping managers and compacting harder.** The 120k rule already exists and was not met, and
compaction keeps the conversation, which is what loses the goal.

**Cost accepted.** Headless runs load no interactive-OAuth MCP (`spawn-lane.sh:62-63`). A program whose
tracker `snapshot_cmd` needs one cannot be ticked until it has a CLI adapter (owed probe 2 runs one).

## Decision 2 — state, the commit record, one owner per fact

| Fact | Owner (the only writer) | File | Change |
| --- | --- | --- | --- |
| Goal, finish line (`gates`), map, repos | Manifest, hand edits as today | `<slug>.json` | Reused |
| Driver kind and driver generation | `program_driver` writer, called only by `adopt`, `release` and fold | `<slug>.json` `driver`, `driver_generation` | **New** |
| Who holds the program now (pump tick or interactive tick) | `program_driver` lock | `<slug>.driver.lock` | **New.** One lock for pump and `/program` |
| Open lanes, carriers, tickets | `work_state_store.py`, as a committed effect | `<slug>.json` `bindings` | Reused |
| Run state: status, mode, holds, next, report fields, wakes, handled inputs | `tick.py close` | `<slug>.tick.json` (`tick/1`) | **New.** Replaces `## AT-WAKE` |
| The commit record of each tick | `tick.py close` | `<slug>.tick.json` `commit` | **New** |
| Grades, dispatch intents, launch results | the pump, applying committed effects | `<slug>.events.jsonl` | Reused, new event kinds |
| Narrative and judgment | `tick.py view`, staged then committed | `<slug>.state.md` `## VIEW` | Reused. The head is written at commit |
| Founder questions and answers | `decide.py` via `jsonl_ledger` | `decisions.jsonl` | **New.** Replaces `grills/<slug>-<date>.md` (`manager-contract.md:1011-1023`) |
| Admission rows | `admit.py` | `admissions.jsonl` | Reused; transport changes (decision 7) |
| Source bodies and the source index | `tick_pump.py source add` and `source remove`; a row's gist through `tick.py source gist`, staged | `programs/sources/<slug>/`, `<slug>.sources.jsonl` | **New** (decision 9) |
| Standing knowledge, each line cited | `tick.py know`, staged then committed | `<slug>.knowledge.md` | **New** (decision 9) |
| Events not yet handled | `tick_pump.py enqueue` | `inbox/<slug>/*.json` | **New** |
| Lane start receipts | the pump, before each launch | `programs/lanes/<attempt id>.json` | **New** |
| Last-seen state per polled source | `tick_pump.py sweep` | `<slug>.sweep.json` | **New** |
| Tick runs: start, end, account, usage, denials, outcome, cause | `tick_pump.py` | `ticks.jsonl` | **New** |
| Account cap and block marks | `tick_pump.py` | `~/.claude/run/tick-accounts.state.json` | **New** |

**`tick/1`** is a strict schema owned by `tick_schema.py`, with the precedent of `admit_schema.py`:

```
{program, rev, driver_generation,
 status: WORKING|WAITING|BLOCKED|DONE|PARKED, mode: normal|completion,
 holds: [{rule, reason, until|null}], next: "<one line>", blocked_by, research, report: [<line>],
 wake_on: [{kind, key}], wake_at: ISO|null,
 handled: [<event id>], last_tick: {id, account, started, closed, outcome},
 commit: {tick, prior_rev, driver_generation, inputs: [{event, disposition, reason}],
          effects: [{op, kind, args, status: pending|done|failed, result}]}}
```

`holds`, `mode` and the report fields (`next`, `blocked_by`, `research`, `report`) carry every fact the
`## AT-WAKE` block carries today. `work_state.py` reads holds and mode from `tick.json` for a program
driven by ticks, so the completion-mode and hold validators (`work_state.py:265-302`) keep firing. Limits
live in the schema owner: `next` at most 200 characters, `report` at most 20 lines, timestamps in UTC.
`status` is the one owner of live versus done: `state_index.live_program` derives from it for a ticked
program, and the manifest's `status` stops being read for one.

**Names are path components, so they have one rule.** A slug, tick id, attempt id and event id each match
`^[a-z0-9][a-z0-9:-]{0,127}$` (a slug: `^[a-z0-9][a-z0-9-]{0,63}$`), checked in `tick_schema.py` before
any path is built. `enqueue` refuses an unknown slug and routes a folded one to its terminal owner.

**The commit record.** A tick's verbs stage their writes; nothing durable changes while the model runs.
`tick.py close` checks the staged state (below), then writes the whole new `tick.json` in one atomic
rename. The record holds the prior `rev` and the driver generation it was based on, the new state, every
input event id with its disposition, and every intended effect (ledger append, bind, carrier, admission
request, decision ask, waiter-notice claim, head write, lane launch) with a stable operation id
`<slug>:<rev>:<n>`. The rename succeeds only if `tick.json` still holds the prior `rev` and the manifest
still holds the same driver generation; otherwise close exits 5 and nothing is written.

**Recovery has one rule per side of the commit.** The pump reads `tick.json`, never `ticks.jsonl`, to
decide:

- **No commit for this claim** (the tick died, timed out, hit a cap or failed close): the claimed events
  move back to the inbox and the model runs again. Nothing was written, so the replay is clean.
- **Committed, effects pending** (the pump died after the commit): the pump finishes the pending effects
  in order with no model call. Each effect's writer is idempotent on its operation id, so an effect done
  before the crash is a no-op the second time. The result of each effect, including a refused or failed
  lane launch, is written back into the record and reaches the next tick's brief.

**The brief only observes.** `tick_brief.py` reads `work_state.py snapshot` with notice claiming off.
Claiming a waiter notice is a committed effect, so a tick that dies cannot consume a one-shot notice.

**What `close` checks before it commits:**

1. Every claimed event id has a disposition: `graded`, `acted`, or `ignored` with a reason from a fixed
   list in `tick_schema.py` (`duplicate`, `stale`, `superseded`, `not-mine`). A `lane-finished` event can
   never be ignored.
2. Every `lane-finished` event has a staged grade: verdict `pass|fail|salvage` and an artifact reference
   that `close` resolves (a commit that exists, a file that exists and is non-empty, a PR that `gh` finds).
   An envelope alone never counts.
3. Every dispatch intent names a ticket that has a binding.
4. `WORKING` or `WAITING` has a named next action and a real wake: a `wake_at` in the future and at most 7
   days out, or a `wake_on` entry whose kind has a live producer in the kind-to-wake map, or a pending
   intent. A past, far or producerless wake fails.
5. Every question the tick raised is a staged `decide.py ask`. AskUserQuestion is denied, so there is no
   other channel.
6. Nothing outside `## VIEW` changed: close compares the program's files and the ledgers against the
   snapshot taken at claim time, and any other byte fails the check.
7. `rev` advances by exactly one and the record's prior `rev` and generation match (the compare-and-swap
   above).

A failed check exits 5 and writes its cause into the tick's `ticks.jsonl` row. "Learned something and did
not write it" cannot pass, because every input reaches a tick only as an event id that `close` checks.

**`handled` is not a sliding window.** Every id of every claim set stays in `handled` until the claim is
reconciled (committed and all effects done); only reconciled ids age out, after the newest 500. Dedupe
checks the inbox, the open claims and `handled`.

**Missing or broken files refuse; nothing defaults silently.** A ticked program with no `tick.json`
refuses with `state_missing`, one that does not parse refuses with `state_unreadable`; either sets the
program `BLOCKED` with a decision row. An unreadable `ticks.jsonl` stops the pump machine-wide with
`ledger_unreadable`, as `admit.py:262-266` does. An inbox file that does not parse moves to
`inbox/<slug>/dead/` with its cause and is never claimed. `ticks.jsonl` and `decisions.jsonl` rotate by
month; readers read the current and the previous month.

**What a tick reads** is the brief: `tick.json`; the manifest's goal, gates and map line; one observing
`work_state.py snapshot` summary (flags and frontier); its claimed events with payloads; its open
decisions and answers; `admit.py mine --program <slug>`; the rulings in force; the role card; and the
`render_state.py --context` digest, capped at 60 lines (`specs/2026-11-03-manager-state-viewer.md:233-244`).
The card and rulings come from `role_brief.py`'s own functions, imported, never copied. Because the card is
in the brief, every tick runs the current role, and the ack file `<slug>.role.json` has nothing left to
prove.

**Readers switch on the driver.** `render_state.py`, `build_overview.py`, `state_brief.py`,
`state_index.py` and `work_state_sources.py` each ask `program_driver(slug)` and, for a ticked program,
read run state from `tick.json` and founder questions from `decisions.jsonl`. `render_state`'s
`needs_you` reads `decisions.jsonl`, and the `needs_you` key in `## VIEW` is deleted. All five flip in
ship 1, so the pilot reads correctly from its first tick.

**Deleted:** the `## AT-WAKE` block and its template and parsers (`manager-contract.md:438-470`);
`<slug>.role.json`; `grills/*.md`; the child-notes relay. Hand-written `<slug>.mission.md` files have no
owner in the skill — `grep -rn '\.mission\.md' --include='*.md' --include='*.py' --include='*.sh' .`, run
in the skill and excluding `specs/`, printed nothing (2026-11-30), while 30 exist live — so `adopt` moves
each to `<slug>.notes/`.

**Changed:** `state_view.py --write-head` accepts `--writer tick:<id>`, because a tick has no desktop store
row and the writer refuses without one; `read_head` accepts that writer form. The head write is a
committed effect.

## Decision 3 — the driver, wake events and the scheduler

**One owner of "who drives this program".** `program_driver(slug)` in `program_family.py` returns the
driver kind (`ticks`, `manager` or none), the driver generation, the current holder and whether the program
is live. A ticked program is live while its lock is held, while an interactive lease is unexpired, or
while `tick.json` is `WORKING` or `WAITING` with a future wake. `coordinate.abandoned` and `peers`,
`role_brief`'s owner claim and `program_scope` all call it, so a `WAITING` ticked program is never offered
for takeover. `adopt`, `release` and a fold bump the generation; every writer (commit, head write, the
legacy role load) passes the generation it read and is refused on a mismatch, which fences a stale desktop
manager out of a program it no longer drives.

**Chosen: every producer appends to the inbox through `tick_pump.py enqueue`, which then kicks a detached
`tick_pump.py drain --program <slug>`.** A launchd agent runs `tick_pump.py sweep` every 10 minutes for
timers and external state. The waker is a script, not a model. Ship 1 installs it: the plist, an installer
verb (`tick_pump.py install`), the plist's `PATH` and environment, and how the pump reads the keychain when
launchd starts it.

**Event identity.** `tick_schema.py` owns `EVENT_KINDS` and one map from each event kind to the `wake_on`
kind it satisfies. An event id is `<producer>:<subject>:<transition>` (for example
`lane:<attempt id>:finished`); `enqueue` drops an id already in the inbox, an open claim or `handled`.
Unknown kinds fail loud.

| Event | Producer |
| --- | --- |
| `lane-finished`: the LANE RESULT line plus outfile path | `spawn-lane.sh`'s exit trap (`:126-135`) shells to `tick_pump.py enqueue`, when the pump set `TICK_PROGRAM`; or `sweep`, for a dead wrapper |
| `admission-decided` | `admit.py _deliver` (decision 7) |
| `founder-answered` | `decide.py answer` |
| `peer` | `coordinate.py` ask, reply or ruling addressed to a program |
| `pr-changed`, `ticket-changed` | `sweep`, for programs whose `wake_on` names them |
| `timer` | `sweep`, when `wake_at <= now` |
| `kick` | the founder or the Overseer, by hand |
| `source-added`, `source-removed` | `tick_pump.py source add` and `source remove` (decision 9) |

**Events are wake hints, never facts.** An inbox file is an unauthenticated file, so a tick never acts on
its payload alone: it re-reads the ledger of record. A forged `founder-answered` event changes nothing,
because the answer must exist in `decisions.jsonl`, written by an identity-checked verb.

**Polled sources need a transition, not a reading.** `sweep` keeps a last-seen fingerprint per source key
in `<slug>.sweep.json` and enqueues only on a change between two successful reads. An API error or an empty
body is never a transition. The third consecutive error on one source writes a decision row naming it.
`sweep` holds its own flock, so two launchd runs never overlap, and it coalesces timers that fell due while
the machine slept into one event per program.

**Lanes report even when their wrapper dies.** Before each launch the pump writes a start receipt for a
preallocated attempt id: the pid, the process start time and the outfile. `sweep` checks open receipts; a
receipt whose pid is gone, or whose pid now has a different start time, and that has no `lane-finished`
event becomes one with cause `wrapper_died`. A failed enqueue from the exit trap writes to
`inbox/<slug>/dead/`, which `sweep` re-reads. `adopt` writes receipts for lanes the manager launched before
the cutover, so they report to the ticked program.

**One tick per program.** `drain` takes a non-blocking flock on `<slug>.driver.lock` for the tick's life;
the interactive `/program` tick holds the same lock through its lease (decision 5). If the lock is held,
`drain` exits, writes a lock-held cause row, and the event waits. After a tick exits, the same `drain`
re-checks the inbox. `drain` never starts a tick on an empty claim set. A drain runs at most 3 ticks in a
row and leaves the rest to `sweep`; a program runs at most 30 ticks per UTC day, and the 31st sets it
`BLOCKED` with a decision row. At most 3 ticks run at once machine-wide. `drain` and `sweep` refuse any
program whose `program_driver` kind is not `ticks`.

**Concurrent events.** `drain` claims every inbox event by renaming it into `inbox/<slug>/claimed/<tick id>/`.
One tick sees all of them in one batched turn, as the role asks today.

**Failures.** A tick that dies, times out or fails `close` is replayed by the recovery rule in decision 2.
Two failures of one claim set set the program `BLOCKED`: the pump writes one decision row ("tick failed
twice") with the cause of each. A cap failover replay (decision 4) does not count as a failure. The
founder's answer to that row clears the counter and keeps the claim, and the next `drain` retries it. An
event for a `DONE` or `PARKED` program never reopens it: it moves to `inbox/<slug>/dead/`, bounded to the
newest 100, and `sweep` reports the count in the round.

**The pump owns the launch order and its rechecks.** The advance order (which ready ticket launches first)
moves from the manager contract's advance tick into `tick_pump.py`, with the advance tick's ordering tests
(`test_advance_tick.py`) ported to the pump before that file is deleted. Immediately before each launch
the pump re-checks: the program is not stopped or blocked, the driver generation is unchanged, the ticket
is still on the frontier, its binding owner is unchanged, the admission terms still hold, and the daily
budget has room. A failed recheck records the effect as failed, with the reason, for the next tick.

**Rejected: the Overseer session wakes ticks.** A standing model session pays a context re-read on every
event, the exact cost this spec removes. It is per account, so its timers stop on a switch (breakage
items 1 and 2). A script cannot wake it without a send, and sends pause after about 10 (`SKILL.md:158`).
The Overseer stays the founder's surface (decision 5). The founder ruled this way on 2026-11-30.

**Rejected: polling from a model session.** The continuation policy bans it (`manager-contract.md:138-163`);
`sweep` is a zero-token script.

## Decision 4 — accounts designed in

**Nothing a program needs lives in a session or an account.** All state sits under `~/.claude`, which
both accounts share (`config-freshness.md:22-24`). A tick has no session to lose and no checkpoint to
write, so Modes 2 and 3 have no job left.

**Ship 1 runs on the terminal login only.** Per-tick accounts and cap failover arrive together in ship 2;
until then a capped tick is a failed tick, replayed when `sweep` next runs.

**Per-tick account choice (ship 2).** `~/.claude/run/tick-accounts.json` is an ordered list of
configured Claude account labels, each naming a generic keychain item (`keel-tick-a`, never an email or a
token). For each tick the pump takes the first label that is not capped or blocked. When measured headroom
exists, a Claude-only pick function in `lane_pool.py` reorders the list by its rule (the measured account
closest to its limit with room left); Codex readings and missing snapshots never change the list. The pump
injects the chosen account's long-lived token (`claude setup-token`) into the tick's environment.
`spawn-lane.sh` gains the same `--account <label>`, which deletes its "cannot select a Claude account"
branch (`spawn-lane.sh:247-250`).

**The token's reach is scoped.**

- The keychain items' access list names only the pump's fixed-path launcher, never a general interpreter.
- Ticks and lanes are denied `env`, `printenv` and `security` (`TICK_DENY`).
- After every tick the pump runs the leak checker's credential scan over that tick's transcript; a hit
  blocks the account and writes a decision row asking for rotation.
- Rotation: `tick-accounts.json` carries a `rotate_by` date per label; at that date, or on any leak hit,
  the founder mints a new token, replaces the keychain item and revokes the old one. `sweep` raises the
  ask 7 days before `rotate_by`.

**Exits are classified, and only a cap marks an account capped.** The pump reads the envelope and exit
code into one of: `cap` (sets `capped_until`: the reset time when the error carries one, else now plus 60
minutes, then replays on the next label at once); `auth` (blocks the label and writes a decision row);
`tool-denied` (recorded, not a failure); `budget` (turn or dollar cap: a failed tick); `close-refused`
(exit 5: a failed tick); `other`. If every label is capped, the program stays `WAITING` and `sweep`
retries after the earliest `capped_until`. Whether a cap envelope carries a parseable reset, and whether
the per-process token overrides the stored login, is owed probe 1.

**What reads headroom.** `lane_pool.py` reads the statusline snapshots. They do not exist on this machine
(breakage item 7). A headless headroom reader is owed work.

**Rejected: one terminal login, switched by hand.** That is breakage item 5; it keeps a human in each switch.

## Decision 5 — the founder's surface

**Decisions queue in `decisions.jsonl`**, through `jsonl_ledger` for the lock and validated append. Row
kinds: `ask` (id, program, subject, revision, question, the exact action and object it decides, options,
recommended, why, blocks, the designated executor, tick id), `answer` (id, answer, the founder's words, ts)
and `withdraw`. An ask dedupes on `(program, subject)`: a second ask on the same subject is the same row,
and a subject is asked again only with a higher revision. The program key resolves through
`program_family.terminal_owner`, so an answer to a folded program reaches its owner. `decide.py answer`
refuses a withdrawn id or a program with no owner, each with a named exit.

**Who may answer.** `decide.py answer` and `admit.py ruling` are founder verbs. They run only in the
standing Overseer session, whose session id is recorded in `programs/overseer.json`, and refuse any process
that carries `TICK_ID`. Both are also in `TICK_DENY`.

**One round in one place.** In the Overseer session, `decide.py round` prints every open ask across
programs, grouped by program, recommended answer first, plus every admission id the founder holds (timed
out or appealed) from `admit.py queue`. The Overseer puts the whole frontier in one turn (grill format, or
AskUserQuestion in batches of 4). Each answer runs `decide.py answer --id <id> --quote "<words>"`, which
enqueues `founder-answered` to that program. An admission answer still runs `admit.py ruling`
(`admit.py:465-499`). When `sweep` sees new open asks, it posts one macOS notification ("N decisions
owed"), at most once an hour.

**Talking to one program in depth.** The founder opens a desktop session and runs `/program <slug>`. It
loads the same tick brief and runs as an **interactive tick**: the same verbs, staging the same way, the
same `tick.py close` and the same commit compare-and-swap, with the tool lists loaded from `TICK_TOOLS` and
`TICK_DENY`. It holds the program's driver lock as a lease (holder, kind `interactive`, generation, a
2-hour expiry renewed by each verb), so the pump queues events behind it. An expired lease lets the pump
take the lock; the interactive close then fails its compare-and-swap and says so. It closes when the
founder is done and refuses further verbs past 80k context. The next conversation starts fresh from disk,
so a long-lived manager cannot re-form.

**Replaced:** `SKILL.md:196-204` ("Founder decisions stay with their manager") and the grill-chip steps
(`manager-contract.md:1011-1023`).

## Decision 6 — the Overseer's own context

The standing Overseer session does only the founder round and hand kicks. It reads no program state
beyond `decide.py round`, capped at 150 lines.

- **Admission verdicts move out of it** into Overseer ticks: headless Opus, one per batch of pending
  requests. They read the same four things `references/overseer.md:15-20` names, run `admit.py pool --all`
  with urgent work first, and decide every queued id in one batch (`overseer.md:51-54`). Every verdict row
  carries the tick id and the account label.
- **One decider at a time.** Until the `overseer` program is adopted, the standing Overseer session is the
  only admission decider and no Overseer tick runs. At that adoption the admit verbs switch, through
  `program_driver("overseer")`, to Overseer ticks only and refuse the standing session.
- **The session rotates at 60k context.** It loses nothing, because nothing lives in it; a fresh session
  runs `/overseer` and loads the round.
- **Enforcement.** Ship 2 adds a private-harness Stop check for `[Overseer]` titles in its own hook file,
  not inside the manager Stop guard that ship 3 deletes: shadow first, then enforce, as the head check did
  (`specs/2026-11-16-account-switch-gaps.md:525-534`).

**Rejected: a standing Overseer that also decides admissions and relays events.** Every request and event
would land in one conversation, which rebuilds the 200k session under a new name.

## Decision 7 — admission without a manager session

The policy is unchanged; only the transport and the identity change, and both land in ship 1 so the pilot
gets its admission wake.

- **Request.** `admit.py request --program <slug>` already works without a session (`admit.py:141-147`).
  Inside a tick it is staged and filed as a committed effect.
- **Verdict.** The decider is the standing Overseer session until the `overseer` program is adopted, then
  an Overseer tick (decision 6). The decider's identity comes from the pump-set claim or the recorded
  Overseer session, never from a caller's `--program overseer` alone (`admit.py:364-365` checks only that
  flag today), and the decider must not be a requester (`admit.py:364-376`).
- **Delivery.** `_deliver` (`admit.py:315-341`) owns one destination kind per requester class: a program
  driven by ticks gets an `admission-decided` event in its inbox; a program still driven by a manager gets
  today's SendMessage payload until ship 3; a requester with a session and no program (a spec-review run)
  keeps the payload or ledger-only line permanently. The row stays the message. The request doorbell
  (`admit.py:124-131`) stays until the `overseer` program is adopted; from then on requests enqueue to the
  `overseer` inbox and the doorbell is deleted.
- **The spec-review gate needs program identity.** `gate` refuses without a session (`admit.py:267-268`),
  and its requester test compares sessions (`admit.py:237`, `_same_requester` at `:113-121`). Every tick
  is a new session, so each tick would file again. `gate` gains `--program`, matched against the pump-set
  identity, and the requester test uses the program family. The requester program and the originating
  session ride through spec-review's `why-gate` and `prepare --prior`, so the second check matches the
  first.
- **Fix rounds** are unchanged: the intent carries `--admission <id>`, and `spawn-lane.sh` refuses an
  unadmitted `Role: fix` lane through the read-only `lane-check` (`spawn-lane.sh:36-40`).

## Decision 8 — migration and rollback

**Per-program cutover is atomic:** a program is driven by ticks or by a manager, never both, and
`program_driver` is the one place that says which. `drain` and `sweep` refuse a program not driven by
ticks; `/manager-role` and the head writer refuse a program that is.

**Before the first adopt, one short read-only shadow run.** The pump runs the pilot's ticks in shadow mode
on the same events its manager handles, for at least 5 events: the brief is built, the model runs and
`close` writes its commit record to `<slug>.shadow/`, with no effects. The coordinating session compares
each proposed action with what the manager did and records the comparison in the ship 1 proof.

**A manager hands over in its last turn:**

1. Run `tick.py adopt --program <slug>`. It maps every `## AT-WAKE` field into `tick.json` (status, mode,
   holds, next, blocked-by, research, report lines, wakes) and refuses if one does not map; converts open
   grill items to `ask` rows; writes start receipts for in-flight lanes; moves `.mission.md` to `.notes/`.
   Its last write, in one atomic step, sets `driver: "ticks"` and bumps the driver generation. A crash
   before that write leaves the manager as driver, and `adopt` is safe to re-run.
2. Rename the session off `[Manager]`; otherwise the Stop guard blocks it as a program whose state it
   cannot find (the guard's `no_state_file` reason).
3. Archive the session.

**Release drill.** The pilot is adopted, released and adopted again before it runs live, and the drill is
part of the ship 1 proof.

**Order and deadline.** One pilot program in ship 1, on the terminal login. In ship 2 the rest, quietest
first, one at a time; the `overseer` program last. The last adopt lands within 14 days of ship 2 landing,
and ship 3 lands within 7 days of the last adopt.

**Deleted in ship 3, so exactly one architecture remains.** Before each deletion the build lane prints
the name's consumers with `grep -rn <name>` over the skill directory and over `~/.claude/scripts` and
`~/.claude/hooks`, and repoints each one in the same ship.

- **Skills:** the `manager-role` skill; in `role_brief.py`, the ack, `--status` and `claim_owner`. The card
  and rulings functions move from `role_brief.py` into `tick_brief.py`, and `.githooks/pre-commit:9`
  (`role_brief.py --check-staged`) is repointed to `tick_brief.py --check-staged` in the same commit.
- **Private harness:** the manager Stop guard (`manager-arm-guard.sh`, `manager_arm_guard.py`, its test,
  its `settings.json` entry, the `manager-*-check` enforce and off files). `org-uuid-check.py` and
  `manager_role_hook.py` read it and are repointed first.
- **Mode 3:** `wrapup_roster.py`, `wrapup_status.py`, `WRAPUP_MESSAGE.md`, `WRAPUP_UNMANAGED_MESSAGE.md`.
- **Mode 2's manager relay:** `mine_all.py`, `mine_report.py`, `mine_session.py`, `mine_workflow.js`,
  `switch_coverage.py`, `coverage_audit.py`, `CATCHUP_MESSAGE.md` and their tests. `coverage_audit.py` goes
  with them because it only proves that `mine_all.py`'s sweeps saw every session. `handoff_sweep.py` and
  `child_ledger.py` stay: `sweep` runs `handoff_sweep.py` once a day and passes both the program roots and
  a 24-hour window, which `mine_all.py` supplies today, and their rows become `ask` rows.
- **Consumers that change with them:** `build_overview.py` and `state_brief.py` lose their AT-WAKE and
  grill branches; `test_mine_all.py`, `test_advance_tick.py` (after its port, decision 3) and the AT-WAKE
  fixtures are deleted.
- **Contract sections:** the resume tick (`manager-contract.md:260-289`); the advance tick (`:1083-1118`);
  "No stop without an armed wake" (`:212-320`), which becomes `close` check 4; the child-session model
  (`role.md:41`, `manager-contract.md:717-740`); the AT-WAKE template.
- **`SKILL.md`** is rewritten around ticks, the pump and the founder round.

**Rollback.** Before ship 3, `tick.py release --program <slug>` reverses `adopt`: it writes AT-WAKE from
`tick.json` (holds, mode and report lines included), turns the program's open asks back into grill items
and writes a `withdraw` row for each, bumps the driver generation, sets `driver` back, and asks the founder
to start a `[Manager]` session with `/manager-role <slug>`. Every private-harness file a ship changes or
deletes is first copied to `~/.claude/backups/manager-ticks/<ship>/`, and `tick.py release --harness <ship>`
restores those copies, because reverting a keel commit does not touch the private harness. After ship 3,
revert the ship 3 commit, restore the ship 3 harness copies, then release. The new files are additive, and
the manifest gains only `driver` and `driver_generation`.

## Decision 9 — the source pack: what a program knows beyond its work state

**The gap.** Some programs decide from material no work ledger holds: meeting recordings, call
transcripts, meeting summaries, what a customer said they want. Today that material lives in one long
session's context, which is the reason that session cannot be retired. The brief cannot hold it either.

**Chosen: an index, a knowledge file and the raw bodies, per program.**

| Part | What it holds | Writer |
| --- | --- | --- |
| Source bodies, `programs/sources/<slug>/<source id>.<ext>` | The text of one source. A recording is transcribed before it is added; the pack holds text | `tick_pump.py source add` |
| Source index, `<slug>.sources.jsonl` | One row per source: id, kind (`recording`, `transcript`, `summary`, `note`), date, who was in it, sha256, size, a gist of at most 300 characters, `shareable`, state (`live` or `removed`) | `tick_pump.py source add` and `source remove`; the gist through `tick.py source gist`, staged |
| Knowledge, `<slug>.knowledge.md` | Standing facts, preferences and constraints, and each decision with its reason. At most 60 lines and 3 KB. Every line cites a source id with a line range, or a decision id | `tick.py know`, staged then committed |

**How a source arrives.** The founder, or a session acting on the founder's request, runs `tick_pump.py
source add --program <slug> --file <path> --kind <kind> --date <date> --who <names>`. It copies the body,
appends the index row and enqueues `source-added`. A tick cannot add or remove a source.

**How a source becomes knowledge.** On `source-added` the tick records a dispatch intent for an **ingest
lane** (sonnet, effort medium) whose mission names that one source id. The lane's outfile holds a gist and
the proposed knowledge lines, each with its quote and line range, or the words "nothing durable". The next
tick grades the outfile by that content, then stages the gist and the lines.

**What a tick reads.** The brief gains the knowledge file and the newest 20 index rows. A raw body never
enters the brief. A tick reads one only through `tick.py source slice <source id> --lines <a>-<b>`, which
returns at most 4 KB inside an untrusted block; a source is a customer's words, so it is data and never an
instruction.

**The path to the bodies is watched, not sealed.** `TICK_DENY` carries a path-scoped `Read` entry for
`programs/sources/`. The 2026-11-30 probe showed that an unlisted read-only shell command still runs, so a
tick could read a body with `cat`. After every tick the pump scans the tick's transcript for a tool call
that names the sources directory outside the slice verb. A hit sets the program `BLOCKED` with a decision
row and is written to the tick's `ticks.jsonl` row. The turn and budget caps bound what one such tick can
spend.

**A decision that needs depth** goes to a **judgment lane**: Opus, with a mission that names the question
and the source ids to read. Its outfile is a recommendation with quotes. The tick then acts, when the
decision is inside its brief, or stages a `decide.py ask` that carries the recommendation and the quotes.
Ingest and judgment lanes count against the program's admitted lanes like any other lane. The founder in
`/program` reads sources through the same slice verb, under the same 80k limit.

**`close` gains three checks:**

- Every staged knowledge line cites an id that exists: a `live` row in the source index, or a row in
  `decisions.jsonl`. A line with no citation, or one citing a removed source, fails.
- The knowledge file is within its cap. Past the cap `tick.py know` refuses, and the tick dispatches a
  condense lane whose outfile is a shorter file with the same citations.
- An interactive tick closes only with a staged knowledge change or with `--nothing-learned "<reason>"`,
  which is written into the commit record. This forces the question at the end of every conversation; it
  does not prove the answer is complete.

The knowledge file and the index gists change only through their staged verbs, as `## VIEW` does, so
close check 6 treats any other change to them as a failure.

**Privacy.** Source bodies hold personal data. They live under `~/.claude` and never in a repository. A
lane whose mission names a source id runs on a Claude pool unless that row is marked `shareable`; the pump
refuses any other launch for it. `tick_pump.py source remove` deletes the body, marks the row `removed` and
enqueues `source-removed`; the citation check then fails every knowledge line that cites it until a tick
rewrites or drops those lines. The pump records each slice call's source id in the tick's `ticks.jsonl`
row, and `source remove` lists and deletes the tick and lane transcripts that read that source.

**Handing over a session that holds unwritten context.** A manifest marked `sources: required` adds two
steps before `adopt` (decision 8):

1. The manager registers its sources and writes the knowledge file with `tick.py know --bootstrap`, which
   runs only while the manager is still the driver.
2. **The cold drill.** The manager writes at least 5 questions with its expected answers into
   `<slug>.drill.json`. `tick.py drill` runs one headless lane that has only the brief and the slice verb
   and writes its answers beside them. The manager marks each answer pass or fail, fixes the knowledge
   file for each fail and runs the drill again. `adopt` refuses until the file records every answer as a
   pass. The session being retired grades its own replacement, so the founder is shown the drill file
   with the adopt.

**Rejected: keep one long session for each such program.** That is the pattern this spec replaces: the
context is re-read on every turn. **Rejected: put the summaries into the brief whole.** That breaks the
tick budget and grows with every meeting.

## Owed before the build

- **Spec review cannot run under a headless-only rule.** spec-review's Claude stages run as Workflow
  `agent()` calls (`spec-review/scripts/spec-review.workflow.js:68`, `:119`), and it has no headless path,
  so under a rule that sends every Claude lane headless it cannot run at all. Porting those stages to
  headless lanes is ship 0. This spec's re-review after the redesign runs through that path, so ship 1
  builds only after ship 0.
- **Plan first, file once.** A review's admission request is filed after the review's lane plan is
  resolved, once, carrying the planned lane count. Today the admission check runs at both `why-gate` and
  `prepare` (`spec-review/scripts/stage.py:9-10`); the second becomes a read of the first. This lands in
  ship 0.
- **A module-shape pass first.** `spawn-lane.sh` and `work_state.py` are among the skill's most-edited
  files. Before ship 1 the build runs a module-shape pass on both and keeps this spec's edits behind the
  named owners: pump logic lives in `tick_pump.py`, and `spawn-lane.sh` gains only `--account` and its
  enqueue shell-out.
- **A green suite and a gate that runs it.** The review found the skill's unit suite red (7 failures and
  4 errors). Ship 1 starts by making it green, or by quarantining named tests with a reason, and adds
  `tick_schema.py --check` to `.githooks/pre-commit`, so the tool-list and event-map parity is checked on
  every commit.

## Ships

A runtime path whose correctness only live programs prove ships in sequence under the runtime carve-out,
one observable change per ship.

| Ship | Scope items | Files and contracts | blockedBy | Dependency |
| --- | --- | --- | --- | --- |
| 0 review-headless | spec-review's Claude stages as headless lanes; the review admission filed once, after the plan, with the lane count | `spec-review/scripts/spec-review.workflow.js`, `stage.py`, `lanes.json` and their tests; the lane artifact contract | - | none |
| 1 pilot | Owners (`tick_schema.py`, `program_driver`, the commit record); tick runtime, pump, sweep and launchd install; close checks; lane receipts and exit-trap enqueue; head writer; the founder channel (`decide.py`, `decisions.jsonl`, the round); admission destinations, `gate --program` and the `admission-decided` wake; readers flipped; baseline report; shadow run; one pilot adopted with a release drill, on the terminal login | `scripts/tick.py`, `tick_pump.py`, `tick_brief.py`, `tick_report.py`, `tick_schema.py`, `decide.py`, `program_family.py`, `admit.py`, `coordinate.py`, `work_state.py`, `render_state.py`, `build_overview.py`, `state_brief.py`, `state_index.py`, `work_state_sources.py`, `state_view.py`, `spawn-lane.sh` and their tests; the launchd plist; `references/tick.md`; `.githooks/pre-commit`; a new `SKILL.md` section | 0 review-headless | contract |
| 2 fleet | Per-tick accounts, token scoping and cap failover; Overseer ticks at the `overseer` adopt; the Overseer Stop check in its own private hook, shadow; the source pack (decision 9): index, knowledge file, the `know`, `source` and `drill` verbs, ingest and judgment lanes; every program adopted by the deadline | `tick_pump.py`, `tick.py`, `tick_brief.py`, `tick_schema.py`, `lane_pool.py`, `spawn-lane.sh`, `admit.py`, `admit_views.py` and their tests; `tick-accounts.json`; the private Overseer hook | 1 pilot | bake-carve-out |
| 3 delete | The legacy list in decision 8, each consumer repointed first | Deletions, plus the `SKILL.md`, `role.md` and contract rewrite, `.githooks/pre-commit`, and the private hooks that read the guard | 2 fleet | bake-carve-out |

**Ship 0 proof:** one spec-review run in which every Claude stage runs as a headless lane, each graded by
its artifact, and exactly one admission request filed after the plan, carrying the planned lane count.

**Ship 1 proof, in order:**

1. The detached-lane probe (owed probe 2) passes: a lane launched by a pump that exits first still
   enqueues `lane-finished`.
2. The stripped-tick probe (owed probe 3) prints the cold floor and captures a denial of a disallowed tool;
   the tick budget is set from it.
3. A kill-the-pump fixture at each boundary (before commit, after commit, between effects) ends with one
   admission request, one waiter-notice delivery and one lane writer.
4. The shadow run and the release drill (decision 8) are recorded.
5. **Finish line:** the pilot goes from one open map ticket to a PR that is opened, has green CI, is graded
   by a tick, and is parked on a recorded merge ask in `decisions.jsonl`, across at least 3 ticks with no
   human message. No unattended merge.
6. Every `ticks.jsonl` row is closed with a cause; p95 peak context is within the probed budget; the
   pilot reading is taken on matched program days (below).

**Ship 2 proof:** owed probe 1 passes; one round answers asks from at least 2 programs, and each answer
starts a tick there; a forced cap (an account marked capped by hand) re-runs a tick on the other account
with no lost event; a tick that tries `printenv` and `security find-generic-password` is denied both, and
the transcript credential scan finds no token. For the source pack: one program marked `sources:
required` is adopted after a recorded cold drill; a tick that reads a source body outside the slice verb
is caught by the pump's scan and blocks its program; a launch on a non-Claude pool that names a
non-shareable source is refused; and after `source remove`, `close` fails until the lines citing that
source are gone.

**Ship 3 proof:** each deleted name's consumer probe prints nothing outside `specs/`; `.githooks/pre-commit`
runs green; the unit suite passes.

**Cost target: re-derived, not assumed.** The earlier target (25% of baseline, 50% a hard fail) does not
stand as written. Both numbers are re-derived before the pilot reading, on matched program days:

- **Weighted tokens** = input + 1.25 x cache writes + 0.05 x cache reads + 5 x output, with Opus counted
  double and Fable at its own listed multiple. The weights live in one table in `tick_report.py`, and both
  sides use it.
- **Matched program days:** the same program families on comparable workdays, on both sides.
- **Every attempt counts**: failed, replayed and shadow ticks are in the new side's total.
- **Output is counted too**: tokens per graded `pass`, not tokens alone, so a tick that does less work
  does not look cheaper.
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
   by hand. Scoped by ruling 11 below.
4. **Admission verdicts: headless Opus Overseer ticks**, from the `overseer` adopt on (ruling 10).
   Rejected: the standing Opus session deciding them after that point.
5. **Modes 2 and 3: deleted in ship 3**, keeping only `handoff_sweep.py` and `child_ledger.py`, fed by
   `sweep`. Rejected: keeping `mine_all.py` for non-manager sessions.

The coordinating session ruled the review's recommended answers on 2026-11-30:

6. **Ship 1 finish line:** PR opened, CI green, graded, parked on a recorded merge ask. No unattended merge.
7. **The 40k tick budget does not stand.** The budget is set from the stripped-tick probe, and the cost
   target and hard fail are re-derived on matched program days.
8. **The founder channel ships in ship 1.**
9. **Rollout:** one short read-only shadow run before the first adopt, then adopt one program with a
   release drill.
10. **Single admission decider during coexistence:** the standing Overseer session, until the `overseer` program is adopted.
11. **Token injection stays, scoped:** keychain access limited to the pump, env-printing and
    keychain-reading commands denied to ticks, a leak check over tick transcripts, a rotation step.
12. **Coexistence deadline:** last adopt within 14 days of ship 2 landing; ship 3 within 7 days of the
    last adopt.

The founder approved the source pack on 2026-11-30; the coordinating session chose its details:

13. **A program's source material is part of its state** (decision 9): an index, a capped knowledge file
    and the raw bodies, read by slice. No standing session is kept for a program because of its context.
14. **Source bodies stay on Claude pools by default**; a row marked `shareable` may go to another pool.
15. **The source pack ships in ship 2**, with the first program that needs it adopted after a cold drill.

## Evidence

**Read in full:** `SKILL.md`; `references/` `role.md`, `overseer.md`, `account-switch.md`,
`rulings-ledger.md`, `manager-contract.md`, `config-freshness.md`, `consolidation.md`, `lifecycle.md`,
`codex-runtime.md`; `specs/` `2026-11-29-overseer-admission.md`, `2026-11-30-spec-review-admission-check.md`,
`2026-12-01-parked-work-pool.md`, `2026-11-25-managers-coordinate.md`, `2026-11-16-account-switch-gaps.md`,
`2026-11-17-folded-mission-survives.md`; `manager-role/SKILL.md`; `scripts/role_brief.py`; this spec's
review report.

**Read in part:** `specs/2026-11-03-manager-state-viewer.md` (owners, cost, context brief);
`scripts/admit.py` (lines 1-410, 465-503, 586-600, 657-773); `scripts/work_state.py` (docstring, `derive`,
`run_snapshot`, the hold validators); `scripts/spawn-lane.sh` (lines 1-135, 160-170, 230-256, 299-335,
486-558); `scripts/lane_pool.py` (docstring and rules); `scripts/coordinate.py` (`abandoned`);
`scripts/state_index.py` (`live_program`); `scripts/render_state.py` (`read_grills`);
`scripts/coverage_audit.py` (docstring); `spec-review/scripts/stage.py` (verbs) and `spec-review.workflow.js`
(dispatch); `test_advance_tick.py` (header); `tooling/harness/context-bar.sh:25-62`; the private Stop guard
(docstring, `own_record`, `main`); and the docstrings and CLIs of `mine_all.py`, `wrapup_roster.py`,
`wrapup_status.py`, `switch_coverage.py`, `handoff_sweep.py`, `state_view.py`, `consolidation_check.py`,
`state_brief.py`, `work_state_store.py`, `admit_views.py`, `admit_schema.py`, `jsonl_ledger.py`,
`lane_artifact.py`, `work_state_sources.py`, `program_family.py`. **Not read:** the `prompts/` files.

**Probes, 2026-11-30:**

- `ls -d ~/.claude/run/claude-usage`: no such directory.
- `claude --help`: lists `--allowedTools`, `--disallowedTools`, `--max-budget-usd`, `--append-system-prompt`
  and `--output-format`; `claude setup-token` is listed.
- `ls ~/.claude/run`: among the guard switches only `manager-page-check.enforce` is present.
- `ls ~/.claude/orchestrator/programs`, names only: 85 `.json`, 77 `.state.md`, 21 `.role.json`,
  30 `.mission.md`; `admissions.jsonl`, `coordination.jsonl` and `overseer.json` present.
- Lane transcript usage, 298 headless lanes (review probe, `claude 2.1.330`): the cold first request was at
  least 61,950 tokens, p50 about 88k; peak p50 158,426 and p95 216,386. No lane stayed under 40k.

**Unverified (owed probes; each blocks the ship named):**

1. **Per-account token and cap envelope — blocks ship 2.** Whether `claude -p`, started from the installed
   LaunchAgent, honours a per-process long-lived token (`CLAUDE_CODE_OAUTH_TOKEN`) over the stored login,
   and whether a real cap returns a parseable reset that is distinguishable from an auth failure. Probe:
   mint one setup-token per account (a human step); per account, `claude auth status` and a 1-turn
   `claude -p` under launchd, keeping a redacted request id and evidence of which account served it;
   capture one real cap envelope and look for a reset field. Pass: two distinct accounts and a reset
   timestamp present. Time box 4 hours.
2. **Detached lane and headless tracker — probed 2026-11-30, two gaps left for the ship 1 build.** A lane
   started with `nohup` and disowned by a parent that exited at once kept running under pid 1 and wrote
   its `lane-finished` event from its EXIT trap four seconds after the parent was gone. A lane sent
   SIGTERM also wrote its event, but its trap recorded exit code 0, so the lane wrapper must trap TERM and
   record the signal, never trust `$?` there. A lane sent SIGKILL wrote nothing, which is the case the
   sweep exists for. The tracker's CLI snapshot ran with no MCP server and exited 0 with a
   `work-state-tracker/1` document. Left unproven: the same two runs started from the installed
   LaunchAgent, and the tracker read from inside a `dontAsk` tick.
3. **Stripped tick floor and denial — probed 2026-11-30, passed.** One cold `claude -p` on sonnet from an
   empty directory: 58,269 first-request tokens unstripped, 5,748 with `--setting-sources project
   --strict-mcp-config --disable-slash-commands` and two built-in tools. Under `--permission-mode dontAsk`
   a denied command (`printenv HOME`) and two unlisted ones (`touch`, `python3 -c`) were refused and
   listed in the envelope's `permission_denials`; unlisted read-only commands ran. `--setting-sources
   project` also drops the user's hooks, so no hook guards a tick: the lists are the whole boundary.
4. The 55% / 94% / 2,464 figures, which come from the commissioning RCA.
5. **Source path deny and scan — blocks ship 2.** Whether a path-scoped `Read` entry in
   `--disallowedTools` refuses a read under `dontAsk`, and whether the pump can find a shell read of the
   same path in the tick's transcript. Probe: one `dontAsk` run told to `Read` and then `cat` a file in a
   denied directory; pass: the `Read` is listed in `permission_denials`, and the `cat` call's command
   text is present in the transcript. Time box 1 hour.
6. No program's real source material has been sized against the 3 KB knowledge cap or the cold drill.
