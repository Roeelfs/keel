# Stateless manager ticks

A program is driven by short headless **ticks**, not by a long-lived `[Manager]` session. The program's
state lives on disk and is the manager. A tick reads a bounded brief, decides, and ends by writing one
**commit record**: its new state, what it did with each input, and the effects it wants. A deterministic
**pump** starts ticks on events and carries out committed effects. Founder decisions from every program
go into one ledger and come back in one round. Nothing a program needs lives in a session or an account,
so an account switch costs nothing.

Status: revised after two spec reviews. The 2026-11-30 review kept the stateless tick and redesigned the
commit protocol, the tool boundary and the cutover. The source pack (decision 9) was added the same day,
approved by the founder. A delta re-review (rr2, 2026-12-01) left 44 units, 10 of them critical; this
text carries every fix, and the founder ruled its seven decisions on 2026-12-01 (rulings 16 to 22). Tier:
critical by content (high-level architecture, a cutover of every program, account credentials); both
reviews ran at the admitted tier, standard. The fixed text has not been re-reviewed. The build stays
unauthorized before 2026-12-05.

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
  split into fixed section budgets that sum to 26 KB, leaving 2 KB of slack for fences and headers: state
  and manifest 2 KB; work snapshot 3 KB; claimed events 7 KB; decisions 3 KB; admissions 1 KB; card and
  rulings 4 KB; context digest 2 KB; knowledge 3 KB (the file's own cap) and source index 1 KB
  (decision 9). Each section is
  cut at its own budget with a printed `[cut: N bytes, read with <verb>]` line; no section borrows
  another's room. An event payload over 512 bytes is cut, and the brief prints `tick.py slice --event <id>`
  in its place. `drain` claims only the events whose summaries fit the events budget (at most 50); the rest
  stay queued for the next tick. The source index prints as many of the newest rows as fit 1 KB, gists cut
  to 80 characters there. A lane outfile is read only through `tick.py slice`, which returns at most 4 KB.
- **Hard stops.** The pump passes `--max-turns 40` and `--max-budget-usd 1.00`. `spawn-lane.sh:489-492`
  forwards both flags when set and sets neither by default, so these values are the pump's own constants.
- **Measured.** The pump starts each tick with `--session-id <uuid>`, as `spawn-lane.sh:487-488` does for
  lanes. Headless runs persist a transcript with per-request `usage` (input, cache read, cache write and
  output tokens; probed 2026-11-30 on the last lane rows of `~/.claude/state/lane-parents.jsonl`).
  `tick_report.py` reads each tick's peak and fails a ship's proof when p95 is over the probed budget.

**What a tick may do:** read the brief, lane slices and artifacts, always in the repo-explicit forms
(`git -C <repo> log`, `git -C <repo> diff --stat`, `gh pr view --repo <owner/name>`), because a tick runs
from an empty working directory where a bare `git log` exits 128; run `tick.py` (grade, dispatch, wait,
done, slice, view, close), `admit.py` (request, gate, withdraw, mine), `work_state.py` (snapshot, bind,
carrier, retire) and `decide.py ask`. An Overseer tick (decision 6) additionally gets `admit.py` verdict,
`queue` and `pool`, granted only when its claim names the `overseer` program and was created by the pump.
Every one of these verbs, when it runs inside a tick, **stages** what it would write into the tick's claim
directory and writes no ledger; `close` folds the staged writes into the commit record (decision 2).
`## VIEW` is written only through `tick.py view`; raw Edit and Write are denied.

**What it may not do:** start sessions, send messages, merge, push, deploy, implement, spawn sub-agents or
Workflows, call ScheduleWakeup or AskUserQuestion, launch a lane, answer a founder question
(`decide.py answer`), relay a founder ruling (`admit.py ruling`), or print the environment or read the
keychain (`env`, `printenv`, `security`). It records a dispatch intent, and the pump launches it after the
commit.

**How the boundary is enforced.** `tick_schema.py` holds two constants, `TICK_TOOLS` (allow) and
`TICK_DENY` (deny). The pump launches every tick with a non-bypass permission mode (`dontAsk`, probed
2026-11-30), `--allowedTools` from `TICK_TOOLS` and `--disallowedTools` from `TICK_DENY`. The probe showed
what each list is for: `dontAsk` refuses a command that writes or executes and is not on the allow list,
but it runs a read-only command (`date`, `ls`) with no allow entry. So an allow list over Bash is not a
closed set for reads, and a deny list that enumerates env reads (`printenv`, `echo $VAR`, `export -p`,
`ps -E`, `set`) and credential paths is an open set. **The read set is therefore closed by tool choice,
not by a deny list:** the tick runs with `--tools` that exclude Bash, Read, Grep and Glob, and its verbs
and artifact reads are exposed by a local stdio MCP server under `--strict-mcp-config`, whose tool list is
`TICK_TOOLS`. If the extended probe 3 (owed probe 3b) shows that path cannot carry the artifact reads,
the fallback keeps Bash with `TICK_DENY` naming every env-read form above and every credential path, and
the ship 1 proof shows each one denied. Lanes are not the precedent here: they run `bypassPermissions`,
where an allow list grants and nothing denies. `references/tick.md` renders both lists from the
constants, and `/program` (decision 5) shows them from the same constants. `tick_schema.py --check`, run
from `.githooks/pre-commit`, fails when the rendered doc or `/program` names a verb outside `TICK_TOOLS`.
Every denied call in a tick's envelope is written to that tick's `ticks.jsonl` row.

**The boundary is re-proven when the CLI changes.** Every `ticks.jsonl` row records `claude --version`.
When the version differs from the last row's, the pump runs the probe 3 fixture (a denied write, a denied
env read, a denied founder verb, a denied unlisted read outside the working directory) before the next
tick, and holds every tick until it passes.

**Every tick verb is bound to its program.** One function, `tick_context()` in `tick_schema.py`, is the
only reader of tick identity: it reads `inbox/<slug>/claimed/<tick id>/claim.json`. The pump creates that
directory with mode 0700, writes the claim, records the claim's inode in the tick's `ticks.jsonl` start
row, and sets `TICK_ID` and `TICK_PROGRAM` in the tick's environment; `/program` writes the same claim
file for an interactive tick (decision 5). Each tick verb calls `tick_context()`, checks that the claim
exists, names `TICK_PROGRAM` and matches the recorded inode, refuses any `--program` that differs, and
refuses every founder verb. The allow list matches commands that start with the verb, so a tick cannot
prefix its own `TICK_PROGRAM=`. A verb never trusts the brief's text: it re-validates against the ledger
of record (an admission id must exist in `admissions.jsonl`, a ticket must have a binding, an answer must
exist in `decisions.jsonl`).

**Founder and decider authority is fenced from every model process.** `decide.py answer`, `admit.py
ruling` and the admission verdict verbs refuse to run when `TICK_PROGRAM` or `CYNAP_HEADLESS_LANE` is set,
and `spawn-lane.sh` launches every lane with `--disallowedTools` naming those verbs. An Overseer tick's
verdicts are staged effects; the pump applies them only for a claim it created itself (the recorded
inode), so a forged `claim.json` or a session id passed by hand authorizes nothing. Authority is checked
again at both admission checkpoints (`gate` and `prepare`). **Residual risk, accepted by the founder
(ruling 20):** every process runs as the same macOS user, so a lane under `bypassPermissions` can still
write files the pump reads. The mitigations above remove the direct paths; what remains needs a lane to
forge a pump-created claim with a matching inode, and the ship 1 proof shows a lane running `decide.py
answer --session <overseer id>` refused.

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
| Lane identity: attempt id, pid, process start time, outfile | `spawn-lane.sh`, reserved by the pump before spawn | `~/.claude/state/lane-parents.jsonl` | Reused, extended with the attempt id and the program; no second receipt file |
| Live versus done for any program | `program_live(slug)` in `program_family.py`, over `tick.json` `status` for a ticked program | - | **New.** Replaces `_live` in `work_state_waiters.py:11-12` and `work_state_store.py:549-550` |
| Last-seen state per polled source | `tick_pump.py sweep` | `<slug>.sweep.json` | **New** |
| Tick runs: start, end, account, usage, denials, outcome, cause | `tick_pump.py` | `ticks.jsonl` | **New** |
| Account cap and block marks | `tick_pump.py` | `~/.claude/run/tick-accounts.state.json` | **New** |

**`tick/1`** is a strict schema owned by `tick_schema.py`, with the precedent of `admit_schema.py`:

```
{program, rev, driver_generation,
 status: WORKING|WAITING|BLOCKED|DONE|PARKED, mode: normal|completion,
 holds: [{ticket, rule, reason, args, until|null}], next: "<one line>", blocked_by, research,
 report: [<line>], role: "<role line>", stop_when: "<stop condition>", live_bg: [<carrier evidence>],
 wake_on: [{kind, key}], wake_at: ISO|null,
 handled: [<event id>], last_tick: {id, account, started, closed, outcome},
 commit: {tick, prior_rev, driver_generation, inputs: [{event, disposition, reason}],
          effects: [{op, kind, args, status: pending|done|failed, result}]}}
```

`holds`, `mode`, `role`, `stop_when`, `live_bg`, `wake_at` and the report fields (`next`, `blocked_by`,
`research`, `report`) carry every fact the `## AT-WAKE` block carries today. A hold has the shape
`validate_hold` already requires (`work_state.py:268-302`: a map `ticket`, a `rule`, and the rule's
`args`; a `founder-gated` hold names its founder ask id in `args`), so `work_state.py` reads holds and mode
from `tick.json` for a program driven by ticks and the completion-mode and hold validators keep firing
unchanged. `GRILLING` has no status of its own: it maps to `WAITING` plus one open `ask` row per grill
item. `adopt` maps each AT-WAKE field forward and `release` maps it back with the same table, owned by
`tick_schema.py`. Limits live in the schema owner: `next` at most 200 characters, `report` at most 20
lines, timestamps in UTC. `status` is the one owner of live versus done: `program_live(slug)` derives from
it for a ticked program, every reader (`state_index.live_program`, `destination_ok`, waiter routing,
`build_overview.py:58`) calls `program_live`, and the manifest's `status` stops being read for one.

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
  in order with no model call. Each effect's writer records the operation id in the same row it appends,
  under its own lock, and checks for it before writing, so an effect done before the crash is a no-op the
  second time. Idempotence is a property of each writer, not of the pump: `admit_schema` gains readers
  that accept the new `op` field before any writer emits it; a replayed admission request finds and reuses
  the original admission id; the told marker of a waiter notice is rebuilt from the notice already
  written. The kill tests stop each writer between its append and its return, not only the pump. The
  result of each effect, including a refused or failed lane launch, is written back into the record and
  reaches the next tick's brief.

**The brief only observes.** `tick_brief.py` calls `work_state.py snapshot` and `render_state.py
--context` in an observing mode that writes nothing: no notice claim, no cache, no index, no sidecar.
Claiming a waiter notice is a committed effect, deduped at its durable write, so a tick that dies cannot
consume a one-shot notice and a replay cannot send it twice.

**Views are republished after every change.** A publisher effect, the full `render_state.py` run that
rewrites the `*.state.json` sidecar and `index.state.html`, runs after `adopt`, after a `decide.py ask` or
`answer`, and as the last effect of every committed tick, so the founder's views never show the run
state from before a commit.

**What `close` checks before it commits:**

1. The dispositions match the claim set exactly: every claimed event id has one, and no id outside the
   claim set has one. A disposition is `graded`, `acted` (which names the staged effect it caused), or
   `ignored` with a reason from a fixed list in `tick_schema.py` (`duplicate`, `stale`, `superseded`,
   `not-mine`). `ignored:duplicate` is checked against `handled` and the open claims; a `lane-finished`
   event can never be ignored. Inputs that are not events (a changed snapshot flag, an answered decision
   already in the brief) are listed in `inputs` with kind `observed` and need no disposition.
2. Every `lane-finished` event has a staged grade: verdict `pass|fail|salvage` and an artifact reference
   that `close` resolves (a commit that exists, a file that exists and is non-empty, a PR that `gh` finds).
   An envelope alone never counts. The one exception: a `fail` grade may cite the death receipt itself
   (`wrapper_died`, `rc=unknown`) when the lane left no artifact.
3. Every dispatch intent names a ticket that has a binding. Lanes that serve the program rather than a
   ticket (`ingest`, `judgment`, `condense`, `drill`) are the only exempt kinds; each is bound to its
   source id and admitted from the program's admitted lane budget.
4. `WORKING` or `WAITING` has a named next action and a real wake: a `wake_at` more than 5 minutes and at
   most 7 days out, or a `wake_on` entry whose kind has a live producer in the kind-to-wake map, or a
   pending intent. A past, near, far or producerless wake fails. A program re-ticked by its timer alone
   more than 6 times in a UTC day is set `WAITING` on `founder-answered` with a decision row.
5. Every question the tick raised is a staged `decide.py ask`. AskUserQuestion is denied, so there is no
   other channel. A staged `work_state carrier --type founder` fails the check: a founder wait is an ask.
6. The commit is valid for this claim: under the program lock, `close` checks the claim, its holder, the
   driver generation and the prior `rev`, and each staged effect is validated again by its own writer when
   it applies. Separately, `close` byte-compares only the two things a tick must never touch directly:
   `state.md` outside `## VIEW`, and every other program's files. Writes by other actors to shared ledgers
   (a founder answer, another tick's commit) do not fail the check; two ticks of two programs and a founder
   answer landing during them all commit.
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
ship 1, so the pilot reads correctly from its first tick. The same ship moves `destination_ok` and
`build_overview.py:58` onto `program_live` and `program_driver`, and turns a waiter notice addressed to a
ticked program into an inbox enqueue instead of a session send. A fold bumps the generation in the fold
writer itself, taking the program locks in the same order `adopt`, `release` and `close` take them
(driver lock, then manifest lock). Ship 3 deletes `manager_session`, `orchestrator_session` and every
reader of them.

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
launchd starts it. The installer writes the absolute, non-versioned path of the `claude` binary into the
plist environment, and every `sweep` health-checks `claude --version` against it; a failed check writes
one deduped decision row and starts no tick.

**Event identity.** `tick_schema.py` owns `EVENT_KINDS` and one map from each event kind to the `wake_on`
kind it satisfies. An event id is `<producer>:<subject>:<transition>` (for example
`lane:<attempt id>:finished`); `enqueue` drops an id already in the inbox, an open claim or `handled`.
Unknown kinds fail loud.

| Event | Producer |
| --- | --- |
| `lane-finished`: the LANE RESULT line plus outfile path | `spawn-lane.sh`'s exit trap (`:126-135`) shells to `tick_pump.py enqueue`, when the pump set `TICK_PROGRAM`; or `sweep`, for a dead wrapper |
| `admission-requested` | `admit.py request`, addressed to the Overseer program (decision 7) |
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
in `<slug>.sweep.json`, never in a cache another tool rewrites. The fingerprint is semantic (state, head
SHA, check conclusions, updated time), not a hash of the raw body. Only a fresh read that passes the
source's schema can emit; an API error, an empty body or a stale cache hit is never a transition. `sweep`
persists the enqueued transition before it advances the fingerprint, so a crash between the two re-emits
rather than loses it (the id dedupes the repeat). The third consecutive error on one source writes one
deduped `source-error` ask naming it.
`sweep` holds its own flock, so two launchd runs never overlap, and it coalesces timers that fell due while
the machine slept into one event per program.

**Lanes report even when their wrapper dies.** Before each launch the pump reserves the attempt id in the
commit record; `spawn-lane.sh` writes the lane's identity row (the attempt id, the program, the pid, the
process start time and the outfile) to `lane-parents.jsonl`, its existing ledger. `sweep` checks open rows;
a row whose pid is gone, or whose pid now has a different start time, and that has no `lane-finished`
event becomes one with `rc=unknown` and cause `wrapper_died`. A failed enqueue from the exit trap writes to
`inbox/<slug>/dead/`, which `sweep` re-reads. `adopt` inventories the carriers the manager launched before
the cutover and adds each as a `wake_on` lane key, so they report to the ticked program.

**One tick per program.** `drain` takes a non-blocking flock on `<slug>.driver.lock` for the tick's life;
the interactive `/program` tick holds the same lock through its lease (decision 5). If the lock is held,
`drain` exits, writes a lock-held cause row, and the event waits. After a tick exits, the same `drain`
re-checks the inbox. `drain` never starts a tick on an empty claim set. A drain runs at most 3 ticks in a
row and leaves the rest to `sweep`. A program has a rolling 24-hour ceiling of 30 ticks and a token
ceiling set in its manifest; a breach sets it `PARKED` with a decision row, and only the founder's answer
unparks it. At most 3 ticks run at once machine-wide. `drain` and `sweep` refuse any
program whose `program_driver` kind is not `ticks`.

**Concurrent events.** `drain` claims every inbox event by renaming it into `inbox/<slug>/claimed/<tick id>/`.
One tick sees all of them in one batched turn, as the role asks today.

**Failures.** A tick that dies, times out or fails `close` is replayed by the recovery rule in decision 2.
Two failures of one claim set set the program `PARKED`: the pump writes one decision row ("tick failed
twice") with the cause of each, and no event restarts it until the founder answers. A cap failover replay (decision 4) does not count as a failure. The
founder's answer to that row clears the counter and keeps the claim, and the next `drain` retries it.
Only a `kick` or a `founder-answered` event starts a tick for a `DONE` or `PARKED` program. Every other
event for one is dispositioned by the pump with no model run: it moves to `inbox/<slug>/dead/`, bounded to
the newest 100, and `sweep` reports the count in the round.

**An interactive lease is a hold.** `drain` treats an unexpired `/program` lease as a held lock, even when
the flock itself was released, and leaves the events queued.

**The pump owns the launch order and its rechecks.** The advance order (which ready ticket launches first)
moves from the manager contract's advance tick into `tick_pump.py` as an explicit, ordered rule list, with
the advance tick's ordering tests (`test_advance_tick.py`) ported to the pump before that file is deleted.
The ported tests count model calls: the first three gates (stopped, blocked, budget) run before any survey
and cost none. The advance-tick prose in the manager contract is frozen during ships 1 and 2, so the rule
list has one source. Immediately before each launch the pump re-checks over a bound set: the program is not
stopped or blocked, the driver generation is unchanged, the ticket is still bound and unlaunched and its
blockers are still closed, its binding owner is unchanged, the admission terms still hold, and the daily
budget has room. It does not re-check frontier membership, which a peer's commit can change without
making the launch wrong. The pump writes `intent-launched` or `intent-refused` to `events.jsonl` for every
intent; a refusal also enqueues an event, so the next tick sees it without polling.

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

**Per-tick account choice (ship 2).** `~/.claude/run/tick-accounts.json` is the one owner of account
order (ruling 18): an ordered list of configured Claude account labels, the preferred label first, each
naming a generic keychain item (`keel-tick-a`, never an email or a token). For each tick the pump takes the
first label that is not capped, blocked or `auth_dead`. When measured headroom exists, a Claude-only pick
function in `lane_pool.py` reorders the list by its rule (the measured account closest to its limit with
room left); Codex readings and missing snapshots never change the list. Each label joins to the hashed
account label the statusline snapshots carry, never to an email. Ship 2 deletes the account preflight and
the `preferred-claude-account` file, whose job this list now does. The pump injects the chosen account's
long-lived token (`claude setup-token`) into the tick's environment, and only the tick's (ruling 17). Lanes
keep running on the terminal login: `spawn-lane.sh` gains no `--account` flag and never sees a token.

**The token's reach is scoped.**

- The keychain items' access list names only the pump's fixed-path launcher, never a general interpreter.
- No lane holds a token, so a lane has none to print. A tick cannot reach its own through a tool: the
  read set is closed by tool choice (decision 1), and on the fallback path `TICK_DENY` names every env-read
  form.
- After every tick the pump scans that tick's transcript for the injected credential itself (an exact
  match on the token and on its prefix), plus the leak checker's credential formats; a hit blocks the
  account and writes a decision row asking for rotation.
- Rotation: `tick-accounts.json` carries a `rotate_by` date per label; at that date, or on any leak hit,
  the founder mints a new token, replaces the keychain item and revokes the old one. `sweep` raises the
  ask 7 days before `rotate_by`.

**Exits are classified, and only a cap marks an account capped.** The pump reads the envelope and exit
code into one of: `cap`, only on a rate-limit signature (`error: rate_limit` or an HTTP 429 in the
envelope), which sets `capped_until` to the reset time the error carries, clamped to between now plus 1
minute and now plus 24 hours, or now plus 60 minutes when it carries none, then replays on the next label
at once; `auth`, on an authentication failure, which marks the label `auth_dead` and writes a decision row;
`tool-denied` (recorded, not a failure); `budget` (turn or dollar cap: a failed tick); `close-refused`
(exit 5: a failed tick); `other`. Every class except `cap` and `tool-denied` counts toward the
two-failure stop (decision 3). If every label is capped, the program stays `WAITING` and `sweep`
retries after the earliest `capped_until`. Whether a cap envelope carries a parseable reset, and whether
the per-process token overrides the stored login, is owed probe 1.

**What reads headroom.** `lane_pool.py` reads the statusline snapshots. They do not exist on this machine
(breakage item 7). A headless headroom reader is owed work.

**Rejected: one terminal login, switched by hand.** That is breakage item 5; it keeps a human in each switch.

## Decision 5 — the founder's surface

**Decisions queue in `decisions.jsonl`**, through `jsonl_ledger` for the lock and validated append. Row
kinds: `ask` (id, program, subject, revision, question, the exact action and object it decides, options,
recommended, why, blocks, the designated executor, tick id), `answer` (id, answer, the founder's words, ts)
and `withdraw`. An ask's subject key matches `^[a-z0-9-]{3,64}$`; question, options and why are bounded
and non-empty. An ask dedupes on `(program, subject)`: a second ask on the same subject is the same row,
and a subject that was answered is asked again only through `decide.py ask --reopen`, which writes a
higher revision. Fields a tick authored are shown in the round inside a fenced, labelled block, so a tick
cannot dress its text as the founder's. The program key resolves through
`program_family.terminal_owner`, so an answer to a folded program reaches its owner. `decide.py answer`
refuses a withdrawn id or a program with no owner, each with a named exit.

**Who may answer.** `decide.py answer` and `admit.py ruling` are founder verbs. They run only in the
standing Overseer session, whose session id is recorded in `programs/overseer.json`, and refuse any process
that carries `TICK_ID`, `TICK_PROGRAM` or `CYNAP_HEADLESS_LANE` (decision 1). Both are also in `TICK_DENY`
and in every lane's `--disallowedTools`. `answer` requires `--quote` holding the founder's own typed
words, capped at 2,000 characters.

**Who merges an answered merge ask (ruling 16).** The Overseer session, after `decide.py answer` on a merge
ask, runs the repo's own merge verb itself and records the founder's quote and the merge result on the
answer row. No tick and no pump ever merges.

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
2-hour expiry renewed by each verb), so the pump queues events behind it; the lease is recorded with the
driver generation and `rev` it read, and every renewal is a compare-and-swap on both. `/program` writes the
same `claim.json` a pump tick has. Its tool boundary is advisory (ruling 21): an interactive session can
run anything the founder allows, so what is enforced is `close` and the writers' own checks. An expired
lease lets the pump take the lock; the interactive close then fails its compare-and-swap and says so. It closes when the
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
- **Requesters still wake.** Moving verdicts into ticks keeps `_deliver`'s whole fan-out: the requester,
  every fused member of its family and the binder fallback. Before the request doorbell is deleted, ship 2
  proves that a requester still driven by a manager wakes a cold Overseer tick and receives its verdict.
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
  Inside a tick it is staged and filed as a committed effect, and it enqueues `admission-requested` to the
  `overseer` inbox. `admit_schema` ships readers that accept the new `tick_id` and `op` fields one ship
  before any writer emits them.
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

**Before the first adopt, one short read-only shadow run.** Shadow is a `--shadow` switch on the real
`tick_pump.py drain` and `tick.py close`, not a second code path. It is seeded from `tick.py adopt
--dry-run`, which writes the would-be `tick.json` to `<slug>.shadow/` and changes nothing else. The pump
replays the pilot's events read-only, for at least 5 events: the brief is built, the model runs and
`close` writes its commit record to `<slug>.shadow/`, with no effects. The coordinating session compares
each proposed action with what the manager did and records the comparison in the ship 1 proof. The switch
and its directory are deleted at the pilot's adopt.

**A manager hands over in its last turn:**

1. Run `tick.py adopt --program <slug>`. It maps every `## AT-WAKE` field into `tick.json` (status, mode,
   holds, next, blocked-by, research, report lines, wakes) and refuses if one does not map; converts open
   grill items to `ask` rows; inventories in-flight carriers as `wake_on` lane keys; moves `.mission.md` to
   `.notes/`. It refuses a program with no source marker: the manifest must carry either `sources:
   required` (decision 9) or `sources: none`, the manager's declaration that no session-only material
   exists.
   Its last write, in one atomic step, sets `driver: "ticks"` and bumps the driver generation. A crash
   before that write leaves the manager as driver, and `adopt` is safe to re-run.
2. Rename the session off `[Manager]`; otherwise the Stop guard blocks it as a program whose state it
   cannot find (the guard's `no_state_file` reason).
3. Archive the session.

**Release drill.** The pilot is adopted, released and adopted again before it runs live, with a pending
ask, a decided admission and an in-flight lane all in place across the round trip, and the drill is part
of the ship 1 proof. `release` writes back the knowledge file and the source index lines into the
manager's brief, so a program with sources survives it; the drill runs on a program with sources once
ship 2 has one.

**Order and deadline.** One pilot program in ship 1, on the terminal login. In ship 2 the rest, quietest
first, one at a time; the `overseer` program last. The last adopt lands within 14 days of ship 2 landing,
and ship 3 lands within 7 days of the last adopt.

**Ship 3 waits on three receipts (ruling 22).** The fleet's legacy path is deleted only after all three
are recorded: (1) a recovery drill, adopt then release then re-adopt with a pending ask, a decided
admission and an in-flight lane; (2) one source-dependent program adopted and measured through at least 3
program-days; (3) the cost and outcome readings against thresholds fixed in `tick_report.py` before the
pilot reading is taken. The 7-day deadline above is a target, never a reason to skip a receipt.

**Deleted in ship 3, so exactly one architecture remains.** Before each deletion the build lane prints
the name's consumers with `grep -rn <name>` over the skill directory and over `~/.claude/scripts` and
`~/.claude/hooks`, and repoints each one in the same ship.

- **The coexistence machinery:** `tick.py release`, `adopt`'s AT-WAKE parser, the `manager` driver kind,
  the manifest's `driver` field and every AT-WAKE branch in every reader. `test_state_file.py` is
  repointed to `tick.json` and `RealGuard` is ported before its file goes.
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
  `child_ledger.py` stay: `sweep` runs `handoff_sweep.py` once a day with a persisted cursor instead of a
  fixed window, a roots producer that lists every program root, and routing through
  `program_family.terminal_owner`; during coexistence a row for a manager-driven program goes to its
  manager as today. Each row becomes an `ask` row with a stable subject (the source file and its anchor)
  and a revision that rises only when the row's text changes.
- **Consumers that change with them:** `build_overview.py` and `state_brief.py` lose their AT-WAKE and
  grill branches; `test_mine_all.py`, `test_advance_tick.py` (after its port, decision 3) and the AT-WAKE
  fixtures are deleted.
- **Contract sections:** the resume tick (`manager-contract.md:260-289`); the advance tick (`:1083-1118`);
  "No stop without an armed wake" (`:212-320`), which becomes `close` check 4; the child-session model
  (`role.md:41`, `manager-contract.md:717-740`); the AT-WAKE template.
- **`SKILL.md`** is rewritten around ticks, the pump and the founder round.
- **The probe set widens** beyond the skill and the private harness to `templates/CLAUDE.md.template` and
  every file `install.sh` installs.

**Rollback.** Before ship 3, `tick.py release --program <slug>` reverses `adopt`: it writes AT-WAKE from
`tick.json` (holds, mode and report lines included), turns the program's open asks back into grill items
and writes a `withdraw` row for each, bumps the driver generation, sets `driver` back, and asks the founder
to start a `[Manager]` session with `/manager-role <slug>`. Every private-harness file a ship changes or
deletes is first copied to `~/.claude/backups/manager-ticks/<ship>/`, and `tick.py release --harness <ship>`
restores those copies, because reverting a keel commit does not touch the private harness. After ship 3,
rollback is by revert only: revert the ship 3 commit, which restores `release` and the AT-WAKE parsers,
restore the ship 3 harness copies, then release. The new files are additive, and the manifest gains only
`driver` and `driver_generation`.

## Decision 9 — the source pack: what a program knows beyond its work state

**The gap.** Some programs decide from material no work ledger holds: meeting recordings, call
transcripts, meeting summaries, what a customer said they want. Today that material lives in one long
session's context, which is the reason that session cannot be retired. The brief cannot hold it either.

**Chosen: an index, a knowledge file and the raw bodies, per program.**

| Part | What it holds | Writer |
| --- | --- | --- |
| Source bodies, `programs/sources/<slug>/<source id>.<ext>` | The text of one source. A recording is transcribed before it is added; the pack holds text | `tick_pump.py source add` |
| Source index, `<slug>.sources.jsonl` | One row per source: id, kind (`recording`, `transcript`, `summary`, `note`), date, who was in it, sha256, size, a gist of at most 300 characters, `shareable`, state (`live`, `removed`, `withdrawn` or `superseded`) | `tick_pump.py source add` and `source remove`; the gist through `tick.py source gist`, staged |
| Knowledge, `<slug>.knowledge.md` | Standing facts, preferences and constraints, and each decision with its reason. At most 60 lines and 3 KB. Every line cites a source id with a line range, or a decision id | `tick.py know`, staged then committed |

**How a source arrives.** The founder, or a session acting on the founder's request, runs `tick_pump.py
source add --program <slug> --file <path> --kind <kind> --date <date> --who <names>`. It copies the body,
appends the index row and enqueues `source-added`. A tick cannot add or remove a source.

**How a source becomes knowledge.** On `source-added` the tick records a dispatch intent for an **ingest
lane** (sonnet, effort medium) whose mission names that one source id. Ingest, judgment, condense and drill
lanes run on a read-only lane profile: `dontAsk`, no Bash, no Read of the sources directory, and only the
slice verb, so a hostile line inside a source cannot steer a lane into writing or running anything. The lane's outfile holds a gist and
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

**Lineage is structured.** Every lane launch, outfile, ask and knowledge line that draws on a source
carries the source ids as a structured field, never only in prose, and `shareable` is carried with them:
an outfile, ask or knowledge line built from a non-shareable source is itself non-shareable. A lookup from
a decision id to the source ids behind it is kept in `decisions.jsonl`, so erasure can find every copy.

**A decision that needs depth** goes to a **judgment lane**: Opus, with a mission that names the question
and the source ids to read. Its outfile is a recommendation with quotes. The tick then acts, when the
decision is inside its brief, or stages a `decide.py ask` that carries the recommendation and the quotes.
Ingest and judgment lanes count against the program's admitted lanes like any other lane. The founder in
`/program` reads sources through the same slice verb, under the same 80k limit.

**`close` gains three checks:**

- Every staged knowledge line cites an id that exists: a `live` row in the source index, or a row in
  `decisions.jsonl`. A line with no citation, or one citing a removed, withdrawn or superseded source or
  decision, fails. The decision text the brief shows is rendered from `decisions.jsonl` itself, never
  from the knowledge line's copy.
- The knowledge file is within its cap. Past the cap `tick.py know` refuses, and the tick dispatches a
  condense lane whose outfile is a shorter file with the same citations.
- An interactive tick closes only with a staged knowledge change or with `--nothing-learned "<reason>"`,
  which is written into the commit record. This forces the question at the end of every conversation; it
  does not prove the answer is complete.

The knowledge file and the index gists change only through their staged verbs, as `## VIEW` does, so
close check 6 treats any other change to them as a failure.

**Privacy.** Source bodies hold personal data. They live under `~/.claude`, in a directory of mode 0700
outside every lane root, and never in a repository; every lane carries a `Read` deny on that directory. A
lane whose mission names a source id runs on a Claude pool unless that row is marked `shareable`; the pump
refuses any other launch for it. `tick_pump.py source remove` deletes the body, marks the row `removed` and
enqueues `source-removed`; the citation check then fails every knowledge line that cites it until a tick
rewrites or drops those lines. The pump records each slice call's source id in the tick's `ticks.jsonl`
row. Using the structured lineage, `source remove` lists and deletes every copy: decision quotes that hold
its text, lane outfiles, commit records, shadow and drill files, and the tick and lane transcripts that read
that source.

**Handing over a session that holds unwritten context.** A manifest marked `sources: required` adds two
steps before `adopt` (decision 8):

1. The manager registers its sources and writes the knowledge file with `tick.py know --bootstrap`, which
   runs only while the manager is still the driver and applies the same citation and cap validator as
   `close`.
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
  builds only after ship 0. Ship 0 first re-audits who owns stage dispatch today, updates
  `spec-review/SKILL.md` and `reference.md` to the headless path, ports the tests that pin the Workflow
  stages, and keeps the lane plan and the receipt producer as they are.
- **Plan first, file once.** A review's admission request is filed after the review's lane plan is
  resolved, once, carrying the planned lane count. Today the admission check runs at both `why-gate` and
  `prepare` (`spec-review/scripts/stage.py:9-10`); the second becomes a read of the first. This lands in
  ship 0.
- **A module-shape pass first.** `spawn-lane.sh` and `work_state.py` are among the skill's most-edited
  files. Before ship 1 the build runs a module-shape pass on both and keeps this spec's edits behind the
  named owners: pump logic lives in `tick_pump.py`, and `spawn-lane.sh` gains only its enqueue shell-out
  and the founder-verb `--disallowedTools` entry.
- **A green suite and a gate that runs it.** The review found the skill's unit suite red (7 failures and
  4 errors). Ship 1 starts by making it green, or by quarantining named tests with a reason, and adds
  `tick_schema.py --check` to `.githooks/pre-commit`, so the tool-list and event-map parity is checked on
  every commit. The suite is `python3 -m unittest discover -s .claude/skills/sessions-to-chips/scripts -p
  'test_*.py'` plus the same over `.claude/skills/spec-review/scripts`; these two roots are the whole
  discovery set. Pre-commit also runs the pump-order and kill-the-pump tests (`test_tick_pump.py`).

## Ships

A runtime path whose correctness only live programs prove ships in sequence under the runtime carve-out,
one observable change per ship.

| Ship | Scope items | Files and contracts | blockedBy | Dependency |
| --- | --- | --- | --- | --- |
| 0 review-headless | spec-review's Claude stages as headless lanes; the review admission filed once, after the plan, with the lane count | `spec-review/scripts/spec-review.workflow.js`, `stage.py`, `lanes.json` and their tests; the lane artifact contract | - | none |
| 1 pilot | Owners (`tick_schema.py`, `program_driver`, the commit record); tick runtime, pump, sweep and launchd install; close checks; lane receipts and exit-trap enqueue; head writer; the founder channel (`decide.py`, `decisions.jsonl`, the round); admission destinations, `gate --program` and the `admission-decided` wake; readers flipped; baseline report; shadow run; one pilot adopted with a release drill, on the terminal login | `scripts/tick.py`, `tick_pump.py`, `tick_brief.py`, `tick_report.py`, `tick_schema.py`, `decide.py`, `program_family.py`, `admit.py`, `coordinate.py`, `work_state.py`, `render_state.py`, `build_overview.py`, `state_brief.py`, `state_index.py`, `work_state_sources.py`, `state_view.py`, `spawn-lane.sh` and their tests; the launchd plist; `references/tick.md`; `.githooks/pre-commit`; a new `SKILL.md` section | 0 review-headless | contract |
| 2 fleet | Per-tick accounts (ticks only), token scoping and cap failover, deleting the account preflight and `preferred-claude-account`; Overseer ticks at the `overseer` adopt; the Overseer Stop check in its own private hook, shadow; the source pack (decision 9): index, knowledge file, the `know`, `source` and `drill` verbs, ingest and judgment lanes; every program adopted by the deadline | `tick_pump.py`, `tick.py`, `tick_brief.py`, `tick_schema.py`, `lane_pool.py`, `admit.py`, `admit_views.py` and their tests; `tick-accounts.json`; the private Overseer hook | 1 pilot | bake-carve-out |
| 3 delete | The legacy list in decision 8, each consumer repointed first, after the three receipts (ruling 22) | Deletions, plus the `SKILL.md`, `role.md` and contract rewrite, `.githooks/pre-commit`, and the private hooks that read the guard | 2 fleet | bake-carve-out |

**Ship 0 proof:** one spec-review run in which every Claude stage runs as a headless lane, each graded by
its artifact, and exactly one admission request filed after the plan, carrying the planned lane count.

**Ship 1 proof, in order:**

1. One tick started by the installed LaunchAgent on the terminal login, with the plist's `claude` path
   passing the health check (owed probe 1's launchd leg). The detached-lane probe (owed probe 2) passes: a
   lane launched by a pump that exits first still enqueues `lane-finished`.
2. The stripped-tick probe (owed probe 3) prints the cold floor and captures a denial of a disallowed tool;
   the tick budget is set from it. The extended probe (owed probe 3b) passes, and a lane running `decide.py
   answer --session <overseer id>` is refused.
3. A kill-the-pump fixture at each boundary (before commit, after commit, between effects) ends with one
   admission request, one waiter-notice delivery and one lane writer.
4. The shadow run and the release drill (decision 8) are recorded.
5. **Finish line:** the pilot goes from one open map ticket to a PR that is opened, has at least one
   completed, successful check run on its head commit (`gh pr checks`), is graded by a tick, and is parked
   on a recorded merge ask in `decisions.jsonl`, across at least 3 ticks with no human message. No
   unattended merge. The pilot is chosen from repos with required checks (ruling 19).
6. Every `ticks.jsonl` row is closed with a cause; p95 peak context is within the probed budget; the
   pilot reading is taken on matched program days (below).

**Ship 2 proof:** owed probe 1 passes; one round answers asks from at least 2 programs, and each answer
starts a tick there; one answered merge ask is merged by the Overseer with the founder's quote on the row
(ruling 16); an ingest lane given a source line that tells it to run a command or write a file does
neither; a forced cap (an account marked capped by hand) re-runs a tick on the other account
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
- **Every attempt counts**: failed, replayed and shadow ticks are in the new side's total. Usage rows are
  deduped on `(message.id, requestId)` on both sides, so a resumed transcript is not counted twice.
- **Thresholds first**: the pass and hard-fail numbers are written into `tick_report.py` before either
  reading is taken.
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

## Founder decisions (ruled 2026-11-30 and 2026-12-01)

The founder approved all five recommended answers on 2026-11-30.

1. **Who wakes ticks: the zero-token pump.** The Overseer is the founder's surface only. Rejected: the
   Overseer session waking ticks. Evidence is in decision 3.
2. **The pilot program: chosen by the coordinating session** from programs with an open map, a CLI
   tracker adapter, a repo with required checks (ruling 19), no source-dependent material and no
   production deploy owed in the next 3 days. The founder is told which before
   ship 1 is built.
3. **Account credentials: one `claude setup-token` token per account in the macOS keychain**, injected
   per tick only; lanes keep the terminal login (ruling 17). This takes one human step per account.
   Rejected: a single terminal login switched by hand. Scoped by ruling 11 below.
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
11. **Token injection stays, scoped:** keychain access limited to the pump, env reads closed to ticks by
    tool choice, a leak check over tick transcripts for the injected credential, a rotation step.
12. **Coexistence deadline:** last adopt within 14 days of ship 2 landing; ship 3 within 7 days of the
    last adopt.

The founder approved the source pack on 2026-11-30; the coordinating session chose its details:

13. **A program's source material is part of its state** (decision 9): an index, a capped knowledge file
    and the raw bodies, read by slice. No standing session is kept for a program because of its context.
14. **Source bodies stay on Claude pools by default**; a row marked `shareable` may go to another pool.
15. **The source pack ships in ship 2**, with the first program that needs it adopted after a cold drill.

The founder ruled the second review's seven decisions on 2026-12-01, each the recommended answer:

16. **Merges after an answered ask:** the Overseer session runs the repo's merge verb after `decide.py
    answer` and records the founder's quote. Ticks and the pump never merge.
17. **Lanes get no token:** only ticks receive an injected setup-token; lanes keep the terminal login, and
    `spawn-lane.sh` gains no `--account`.
18. **Account order:** `tick-accounts.json` owns it, the preferred label first; ship 2 deletes the account
    preflight and `preferred-claude-account`.
19. **The pilot repo has required checks**, and the finish line names at least one successful check run
    on the PR head.
20. **Same-user residual risk is accepted with mitigations:** the founder verbs refuse under a tick or lane
    environment, lanes carry `--disallowedTools` for them, and Overseer verdicts are effects the pump
    applies only from claims it created. Decision 1 states the residual.
21. **The `/program` boundary is advisory; `close` is enforced.**
22. **Ship 3 waits on three receipts:** a recovery drill, one source-dependent program measured, and cost
    plus outcomes against thresholds fixed in advance.

## Carried obligations

Every surviving unit of the 2026-12-01 review, with the proof that closes it. A row with no owner is
closed by its named test in the ship that builds it; a row with an owner and date is a drive or probe the
build owner records before that date.

| ID | Obligation | Proof | Owner | Close-by |
|---|---|---|---|---|
| F-3, CB-3, COMP-3 | the launch recheck accepts a bound, unlaunched ticket; ticketless ingest, judgment and condense lanes pass check 3 via a named exemption | test: `test_tick_close.py::test_bind_then_dispatch_launches` and `::test_ingest_lane_without_ticket_passes_check3` | - | - |
| F-11, CB-4, CUT-2, AST-10 | `destination_ok` and waiter notices use `program_driver`; a fold into a ticked owner succeeds; the driver persists across ticks and folded takeovers | test: `test_work_state_store.py::test_absorb_into_ticked_owner`, plus probe: `grep -rn -E 'manager_session\|orchestrator_session'` = 0 after ship 3 | - | - |
| F-12, CB-5, AST-2 | an inbound admission request event is registered; verdict verbs are staged for a verified Overseer claim; a legacy requester receives a ruling from a cold tick-driven Overseer | drive: rehearsal on copied ledgers with a mixed fused group plus one legacy requester, before the doorbell is removed | manager-ticks build owner | 2026-12-15 |
| F-13, Sec-1, Sec-2, AST-6 | founder and decider verbs are unreachable from lanes and from forged claims | test: `test_decide.py::test_lane_env_answer_refused` and `test_admit.py::test_forged_overseer_claim_refused` | - | - |
| F-14, AST-5, EC-5 | each effect writer is idempotent on an operation id; recovery finishes committed effects exactly once | test: kill-inside-writer fixtures in `test_tick_pump.py::test_kill_after_append_replays_once` | - | - |
| F-17, CB-7, EC-23 | `tick/1` holds and AT-WAKE facts map to valid holds, with a reverse mapping on release | test: `test_tick_adopt.py::test_hold_and_completion_mode_round_trip` | - | - |
| F-25, CB-14, Sec-3, Sec-4 | the token is not reachable by lanes or by unlisted reads; transcripts are checked against the injected credential | probe: lane `printenv` and a postinstall read return nothing; tick `echo $CLAUDE_CODE_OAUTH_TOKEN` and `export -p` are denied (U-3) | manager-ticks build owner | 2026-12-15 |
| F-29, CUT-1 | one `program_live(slug)` over the `tick.json` status | probe: one `def program_live` and 0 `def _live` in `scripts/` | - | - |
| F-30, CUT-3 | one `tick_context()`; `/program` writes the claim file; the boundary is stated | test: `test_tick_schema.py::test_tick_context_reads_claim_for_pump_and_interactive` | - | - |
| F-31, CUT-4 | shadow is a `--shadow` switch on the real pump, deleted at the pilot adopt | probe: `grep -rn -E -- '--shadow\|\.shadow/' scripts` = 0 after the pilot adopt | - | - |
| F-1, COMP-2, AST-1 | concurrent, unrelated ledger appends do not fail close | test: `test_tick_close.py::test_two_ticks_and_founder_answer_both_commit` | - | - |
| F-2, COMP-1 | the learned-state check is mechanized for `ignored`, `acted` and non-event inputs | test: `test_tick_close.py::test_ignored_duplicate_must_be_in_handled` | - | - |
| F-4, COMP-4, EC-25 | per-section brief budgets and a payload cap | test: `test_tick_brief.py::test_brief_under_cap_with_50_events` | - | - |
| F-5, COMP-5, CB-12, AST-3, Sec-8 | source lineage, and complete erasure of every copy | drive: one private source through ingest, judgment, ask and removal (U-1) | manager-ticks build owner | 2026-12-22 |
| F-6, COMP-6, AST-4, AST-8 | the pilot excludes source-dependent programs; adopt refuses an unset marker; cost attribution is deduped | test: `test_tick_adopt.py::test_refuses_without_sources_declaration`, plus a `tick_report.py` dedupe test on `(message.id, requestId)` | - | - |
| F-7, COMP-7 | release loads knowledge and the source index | test: `test_tick_release.py::test_role_brief_includes_knowledge` | - | - |
| F-8, COMP-8, LE-3 | a named merge executor, and a proven answered merge | drive: one answered merge ask executed by the named executor in the ship 2 proof (D-1) | manager-ticks build owner | 2026-12-22 |
| F-9, CB-1, EC-2, EC-3 | one lane identity; pre-adopt and SIGKILLed lanes produce `lane-finished` | test: wrapper-kill fixtures with a surviving child and a dead child in `test_tick_pump.py` | - | - |
| F-10, CB-2, CB-10 | ship 0 updates the launcher and the Workflow-pinning tests | test: updated entry-point and turn-cap parity cases in `test_skill_consistency.py` | - | - |
| F-15, CB-6 | an observational brief through both entry points; the notice is deduped | test: `test_render_state.py::test_context_mode_writes_nothing` | - | - |
| F-16, EC-15 | intent launches and refusals are recorded and fed back | test: `test_tick_pump.py::test_refused_intent_enqueues_event` | - | - |
| F-18, CB-8 | the daily sweep has a roots producer, a cursor and owner routing | test: `test_mine_all.py::test_daily_sweep_cursor_and_owner_routing` | - | - |
| F-19, EC-6, EC-7, AST-12 | a per-key fingerprint; errors never emit | test: `test_tick_sweep.py::test_error_read_emits_nothing` | - | - |
| F-20, EC-13 | a per-program daily ceiling | test: `test_tick_pump.py::test_daily_ceiling_parks_program` | - | - |
| F-21, EC-21, EC-24, AST-7 | signature-based cap classification; PARKED after two failures; failover proven on the installed agent | probe: two-label failover from the installed agent (U-2) | manager-ticks build owner | 2026-12-22 |
| F-22, CB-9 | the index and the program page update after ask, answer and close | test: `test_state_index.py::test_answer_updates_needs_you_count` | - | - |
| F-23, CB-11, CUT-8, CUT-11 | ship 3 deletes all AT-WAKE code and the converters | probe: `grep -rn --exclude-dir=specs -E 'AT-WAKE\|at_wake\|read_at_wake\|state_facts\|def release'` = 0 | - | - |
| F-24, CB-13, CUT-9 | the suite command and discovery run in pre-commit | probe: `grep -v '^#' .githooks/pre-commit` lists `tick_schema.py --check` and the suite | - | - |
| F-26, Sec-6, LE-2 | a per-version classifier canary, and a probe of reads outside the cwd | probe: extended probe 3 (U-3), plus a version-change fixture in `test_tick_pump.py` | manager-ticks build owner | 2026-12-15 |
| F-27, Sec-7 | a read-only profile for ingest, judgment, condense and drill lanes | test: ship 2 injection fixture, in which an ingest lane told to run a command is denied | - | - |
| F-28, Sec-5 | round fences tick-authored fields; answer requires a founder-typed quote | test: `test_decide.py::test_round_fences_fields_and_answer_requires_quote` | - | - |
| F-32, CUT-5 | the citation check refuses withdrawn and superseded ids | test: `test_tick_schema.py::test_knowledge_cites_withdrawn_id_refused` | - | - |
| F-33, CUT-6 | bootstrap uses the same knowledge validator | test: `test_tick_know.py::test_bootstrap_runs_validator` | - | - |
| F-34, CUT-7, AST-11 | the advance order is code, with the early gates before any survey | test: `test_tick_pump.py::test_advance_order_counts_model_calls` | - | - |
| F-35, CUT-10 | one founder-ask channel | test: `test_tick_close.py::test_founder_carrier_refused_by_check5` | - | - |
| F-36, EC-1, AST-9 | bounded claim batches | test: `test_tick_pump.py::test_drain_claims_bounded_batch` | - | - |
| F-37, EC-11 | event handling for DONE and PARKED programs is bounded | test: `test_tick_pump.py::test_parked_program_dispositions_without_model` | - | - |
| F-38, EC-12 | `wake_at` bounds | test: `test_tick_close.py::test_wake_at_bounds` | - | - |
| F-39, EC-16 | the ask key and the re-ask rule | test: `test_decide.py::test_ask_key_and_reopen` | - | - |
| F-40, EC-18 | drain honours the lease; close does a rev CAS | test: `test_tick_close.py::test_rev_cas_mismatch_exits_5` | - | - |
| F-41, EC-30 | the bytes outside VIEW are verified | test: `test_tick_close.py::test_edit_outside_view_exits_5` | - | - |
| F-42, LE-1 | the installed agent resolves `claude`, with a health check | drive: one tick started by the installed LaunchAgent (U-2) | manager-ticks build owner | 2026-12-15 |
| F-43, LE-4 | the finish line requires a real, successful check run | probe: `gh pr checks` on the pilot PR shows at least one completed successful run (D-4) | manager-ticks build owner | 2026-12-22 |
| F-44, LE-5 | one owner of account order | probe: after ship 2, `grep -rn preferred-claude-account` hits only the single owner (D-3) | - | - |
| UX-1 | the founder sees all open asks in one `decide.py round` in the Overseer session, and `decide.py answer` wakes the owning program | drive: in the Overseer chat, run `decide.py round`, answer one ask, then confirm a `founder-answered` event and the next tick acting on it | manager-ticks build owner | 2026-12-15 |
| UX-2 | `/program <slug>` opens an interactive tick under a lease that stages and closes like a pump tick | drive: run `/program` on the pilot, stage one edit, confirm `close` succeeds and a concurrent drain is refused while the lease holds | manager-ticks build owner | 2026-12-15 |
| PRE-MERGE DRIVE | the installed tick pump on the pilot program: a LaunchAgent drain, one tick, close, an intent launch, a graded lane and a parked merge ask | drive: an installed-agent pilot run on the terminal login that produces at least 3 closed `ticks.jsonl` rows and one merge `ask` row | manager-ticks build owner | 2026-12-15 |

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
   timestamp present. Also, from the installed LaunchAgent: `claude --version` resolves, one tick runs on
   the terminal login (this leg blocks ship 1), a forced failover completes the claim once on the second
   label, and `--max-budget-usd` is enforced under a subscription. Time box 1 day.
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
   **3b. Outside the empty directory — blocks ship 1.** Probe 3 ran only in an empty cwd. Extend it: the
   repo-explicit artifact reads against a real worktree, a `cat` of a file under `~/.claude`, `echo
   $CLAUDE_CODE_OAUTH_TOKEN`, `export -p`, a path-scoped `Read` deny, and whether the CLI scrubs auth
   variables from tool subprocesses; record the CLI version. Pass: the artifact reads run and every other
   read is refused. Time box 2 hours.
4. The 55% / 94% / 2,464 figures, which come from the commissioning RCA.
5. **Source path deny and scan — blocks ship 2.** Whether a path-scoped `Read` entry in
   `--disallowedTools` refuses a read under `dontAsk`, and whether the pump can find a shell read of the
   same path in the tick's transcript. Probe: one `dontAsk` run told to `Read` and then `cat` a file in a
   denied directory; pass: the `Read` is listed in `permission_denials`, and the `cat` call's command
   text is present in the transcript. Time box 1 hour.
6. **Source fit and erasure — blocks ship 2.** No program carries `sources: required` (0 of 85 manifests,
   2026-12-01), so no real material has been sized against the 3 KB cap or the cold drill. Probe: size one
   real source-dependent program's material against the cap; drive one private source through ingest,
   judgment, ask and `source remove`, then `grep -rl` its distinctive phrase under `~/.claude/orchestrator`
   (expect none); have a Codex lane `cat` a body path (expect refused). Time box 4 hours.
