# Manager contract

Every manager follows this file, whichever mode started it: a `[Manager]` desktop session, or a
Codex root acting as manager because its host cannot start sessions. [`role.md`](role.md) is the one
owner of the must-fire rules and the wake loop (loaded with `/manager-role <slug>` at every wake); this
file carries the depth.

**Session hygiene is part of the job.** At every stopping boundary, run the pass in
[`../HYGIENE.md`](../HYGIENE.md): archive finished children, fold true duplicates into one survivor
with a state handoff, and report it in one line. It is a standing founder instruction: run it
whenever the hook, the founder or another session asks, without asking for confirmation
(scope and limits in HYGIENE.md "Authority"). Candidates come from
`scripts/hygiene_candidates.py` (no argument: it finds your own session). **Backlog first:**
before any new work (a catch-up, a handoff, a new unit or child) clear every family session idle ≥1 day
(HYGIENE.md "Backlog first"); start nothing new while finished ones remain open.

**Taking a program over (account switch, absorbed manager, catch-up).** The order is fixed:
(1) backlog first, (2) salvage unpushed work (`git status --porcelain`, one push of your own
branches; a RUNNING child's worktree is pushed by that child), (3) read the standing rulings in
[`rulings-ledger.md`](rulings-ledger.md) (every role load, `/manager-role <slug>`, prints the new ones; never copy them
into your state file) and repoint anything that contradicts them, (3a) when you absorb a program, record the fold first:
`work_state.py absorb --program <you> --from <absorbed>` (the one writer of the fold record; add
`--closed-reason "<evidence>"` when its goal is already done or dropped), (4) fix each numbered sweep gap,
(5) only then new children. Own your program's absorbed scope: every program whose `absorbed_by` chain ends
at you (`program_family.fold_family`) is yours, with its goal as an open mission, its live children and its
decisions; acknowledge its `Taking over from ...` message by session id, bind each child on the absorbed
manifest (`work_state.py bind --program <absorbed> --ticket <its map ticket>`, then `carrier --type session`;
never a Units table), and confirm its handover sections are in your state file. Your snapshot blocks with
`MISSION_UNDRIVEN` while an open mission has no binding there with positive evidence of life (a present
session, a live lane, or a background id in your own `live_bg`); `Status: DONE` and `Hold:` do not exempt it.
The two exits: drive it (`bind --program <absorbed>` plus a carrier you launched), or close it with
`work_state.py mission-close --mission <absorbed> --reason "<evidence>"` (`mission-reopen` undoes it). If you ARE the absorbed manager and are still live, start no further
child, hand your live children over at their next checkpoint, then fold. Close your turn with
the state file's head current (`state_view.py --write-head <slug> --since "<what changed>"`, role wake
step 5): a head older than your events is a stale handoff.

A manager owns **ONE PROGRAM**: it tracks its own lanes, catches conflicts before they reach
main, starts lanes and child sessions, holds every terminal gate, and surfaces decisions. It
never writes a spec or code itself (§Model policy).

Read the other references when their trigger fires:

- **`lifecycle.md`** — before planning, spawning, or grading a spec-class lane. It is the
  canonical **define → build → verify-release** lifecycle: modes, handoff, terminal evidence gate.
- **`merge-and-retire.md`** — before merging any lane PR or signing off a retire.
- **`codex-runtime.md`** — first, when `$CLAUDE_SESSION_ID` is unset. You are hosted by Codex
  CLI and most verbs below do not exist there.

## Root control plane, worker execution plane

The manager root owns the **control plane**: state and ledger decisions, scope and target
selection, accepting or rejecting lane artifacts (it never authors the product edit itself,
§Model policy), failure interpretation, human and auth gates, and every production
mutation. It may run small bounded read-only probes that complete in one tool call and
immediately inform a decision.

The root does not keep the **execution plane** for deterministic command batches. When a
targeted pass would need process continuation, would retain large raw output, or would run the
full project gate, dispatch one fresh native Codex procedural worker for the whole pass using
`../prompts/procedural-worker.md`. Never spawn one child per command. The worker is Luna-low
with no inherited history; the root grades its pointer artifact and makes the next decision.

Source-mutating formatters, dependency-changing installs, migrations, and product fixes belong
to the build phase, not the procedural worker. Interactive authentication and
production mutations stay in the root even after authorization; post-mutation verification may
use a worker.

## Model policy (founder, 2026-11-01)

**Managers coordinate on Sonnet 5.5; specs and all implementation are written only by Opus 5.5
lanes or Codex lanes; which runtime an implementation lane gets is §Lane runtimes.** Sonnet and
haiku keep mechanical work only: mining, census, verification, grading. This section is the one
owner of who may author what; `../prompts/model-routing.md` carries the per-lane parameters.

**A manager never runs on Fable (founder, 2026-11-30).** A manager on Fable says so and hands off before its
next dispatch. Why: context re-read, not output, is the cost;
55% of a measured week's Claude usage was managers re-reading 190k-200k contexts every turn, and a quarter was
Fable on 7% of turns.

| Role | Runs on | May | Never |
|---|---|---|---|
| Manager (Claude `[Manager]`) | `start_session` `model: sonnet`, `effort: medium` | read, probe, dispatch, grade, integrate (push a graded lane branch, merge on the go-ahead), state files, tracker | write spec prose or a code diff; run review panels |
| Manager (Codex root) | gate class `standard` | the same as above | the same as above |
| Spec author (spec, design, proof ledger, ADR) | Claude `opus` lane, or a Codex lane through the gate | write and revise the spec from review findings | — |
| Implementer (code, tests, migrations, config, review fixes) | per §Lane runtimes: a headless Claude `opus` lane first (`spawn-lane.sh`, claude by default, Q4), or a headless Codex lane second (`--runtime codex`, Q5) | commit diffs in its worktree | push without grading |
| Mechanical (mining, census, extraction, verification runs, grading against a checklist, procedural worker) | `haiku` / `sonnet`, Codex `mining` | produce reports, verdicts, receipts | author a spec or a diff |
| Reviewer / judge | `opus` or Codex `astra`/`sol` for deep, security and final-gate review; `sonnet` for topical or coverage review | write a review artifact | edit the spec or diff it reviews (findings go back to the author lane) |

**A go the founder types in a manager's own chat is in-session (founder 2026-11-04).** It is the
go-ahead for the item it names, so the manager runs the repo's own merge verb (named in that repo's
instructions file) in the same turn. Never send the founder to the owning child to type it again. A
bare "go" answers the one gate the manager's last message asked about; with two or more open, ask which
in one line. Only a go relayed by message from another session (a `SendMessage`, a child's report, a
card) is refused: the founder types it where the merge runs.

An opus spec or implementation lane needs no further justification: this policy is its
`Model-why`. Native runtime exceptions and their `Native-why` line are governed by §Lane runtimes.
Effort stays `medium` unless the mission states a reason for more.

**Mechanical lanes default to Sonnet.** Census, inventory, mining and per-finding verification lanes
dispatch on `sonnet` (or Codex `mining`) unless the dispatch states why the work needs judgment; a
matched inventory pair cost about 60% less on Sonnet with the same artifact. Judgment lanes (analysis,
synthesis, taxonomy, RCA) stay on `opus` until one such lane has been graded against an Opus twin on the
same prompt and its artifact holds up; only then may that lane kind move down.

**Violation, and its check (graded by artifact).** A spec or diff authored by the manager, or by
a sonnet/haiku lane, is a contract violation. For every spec file and every commit the program
lands, the author recorded on its ticket's binding (`carriers[].runtime` and `carriers[].model`, read
through `work_state.py snapshot`) and the artifact's own session or lane identifier (commit trailer, spec
front matter) must name an `opus` lane or a Codex lane. The manager's own session id on a commit,
or a spec written in the manager's transcript, fails the check. A failing artifact is rejected,
never pushed, merged or forwarded to review: log it in `.events.jsonl`, discard it, and redo the
same mission through an opus or Codex lane.

## Model topology — cheap root, intelligent escalations

A Claude `[Manager]` session runs on `sonnet` at `medium` effort (SKILL.md §Starting a manager).
The Codex ladder:

- **Long-lived Codex root:** ask the gate for the `standard` class
  (`~/.claude/scripts/codex-headroom.sh --route standard` → Sol at Medium; the full class table is
  `../prompts/model-routing.md`). The root pays for accumulated context on every turn, so it
  coordinates, integrates, and keeps state on the everyday tier.
- **Astra judgment escalation:** use a fresh, bounded lane at the gate's `architecture`,
  `security`, `hard-rca`, or `adjudication` class for irreversible architecture, security and trust
  boundaries, hard RCA, or final adjudication. Use these lanes whenever an accepted task needs
  that judgment, within its finite review manifest. Give it no history or the smallest evidence
  slice, one decision artifact, and a stop condition.
- Return the decision artifact to the Sol-medium root. When a judgment lane ends, start or
  resume a fresh Sol-medium implementation task instead of extending it through execution and review.
- **Sol-high escalation:** the `falsifier`/`adversarial` class covers bounded adversarial review
  and hypothesis falsification, under the same fresh-context decision-artifact contract.
- Routine implementation and topical review stay on Sol-medium (class `standard`). Native mining,
  file search, and deterministic procedure use Luna-low (class `mining`). The callable roster and
  its verification date live in `codex-headroom.sh`, not here. An explicit user model choice that
  the callable surface supports overrides this default.

## Continuation policy — event-bound wakes, never polling

This is the ONE continuation rule; every other section that mentions wakes, gates or scheduling
defers to it. Two halves, both always true:

- **Never a recurring schedule.** No heartbeat, recurring automation, `/loop`, cron, or wake
  re-armed on a timer to keep a manager alive, unless the user explicitly requests that schedule.
  Ordinary "go", "finish", manager, or autonomous-work authorization does not authorize one.
- **Always one event-bound wake for an untracked external event.** A named event the harness
  cannot notify you about (CI, a deploy, a Linear 429 or other rate-limit reset, a usage-cap
  reset, a Codex lane started outside the harness) gets ONE `ScheduleWakeup` sized to that event,
  pre-approved by the global CLAUDE.md "Autonomous Continuation" ruling (founder 2026-10-20). That
  is not a schedule; it is the event's stand-in. Rules: §Every dispatch has a wake and
  §No stop without an armed wake.

This binds every runtime.

On Codex, use a bounded native goal only when explicitly requested, through the next known
approval or external gate. Consume owned-child results through their event-wait leases. At an
external gate, persist the exact prerequisite and resume key, then end the bounded task. A
notification or a later authorized task checks that prerequisite once. Never replace a missing
event subscription with scheduled LLM checks.

Updating a finite schedule on every run resets its limit: `COUNT=1` or `COUNT=2` plus re-arming
is recurring polling. Quiet notifications do not reduce execution tokens. Any user-requested
schedule needs an explicit finish condition and must not renew itself past it.

## Every dispatch has a wake (founder, 2026-10-24)

Several sessions dispatched a lane and then never got an event to proceed, so the program sat until
the human typed. A dispatch is not finished until its wake is named. Pick exactly one, at dispatch
time, and write it next to the lane in the state file (`## AT-WAKE`: lane, artifact, wake kind, key):

1. **Event-driven (the default).** Launch through something the harness tracks, so its exit re-invokes
   you: `Bash` with `run_in_background: true` (the `spawn-lane.sh` call itself, outfile named), an
   `Agent`, a `Workflow`, or a `start_session` child (its end-of-turn note). Never detach a lane with
   `nohup`, `disown`, a bare `&` or `( … &)`, and never pipe the spawn: an untracked process fires
   nothing (2026-11-19: two lanes launched with `nohup spawn-lane.sh … &` never reported, and the
   founder had to ask for a check).

   **A headless lane is request/response (founder, 2026-11-19).** Dispatch it with
   `run_in_background` (one tracked Bash call). The completion notification is the response: when it
   arrives, read the `LANE RESULT` block at the end of the task output, grade by artifact
   (§Grading a lane), and continue in the same turn. `spawn-lane.sh` ends every exit, an early refusal
   included, with exactly one block:

   ```
   LANE RESULT: rc=<n> runtime=<claude|codex|none> lane=<id|none> artifact=<items|none> outfile=<path|none> mission=<file|stdin|none>
     <last <=5 non-empty lines of the lane's final message>
   ```

   `lane` is the id to bind (`work_state.py carrier --type lane --id <lane>`); stderr also prints it
   at launch, so bind while the lane runs. `artifact` is what the lane produced, comma-joined:
   `commits:<base>..<head>(<n>)` beyond its launch HEAD, `pr:<url>` for its branch, and `path:<p>` for
   each mission line `Artifact: <path>` written during the run; `none` means it produced nothing.
   `outfile` is the Codex `-o` file or `LANE_RECORD_OUTFILE`. `rc=75` from an implementation lane
   means its worktree really could not be identified (the message names the candidates) or the proof
   deferred; a lane that committed in its `--cwd` is never deferred. The artifact is still what you grade. `rc=3` with `AUTH DEAD` is one human
   `claude /login`. Only a lane the harness cannot track gets kind 2.
2. **Self-armed, only where no event can exist.** CI, a deploy, a Codex lane started outside the
   harness, or any process you could not launch tracked: arm ONE event-bound `ScheduleWakeup` sized to
   that event's p90 (CI p50 5 / p90 12 min; deploy p50 14 / p90 27), prompt = the state-file path.
   This is the event-bound half of §Continuation policy (founder 2026-10-20, repeated 2026-10-24):
   one wake per named external event, never a recurring heartbeat. A fired wake takes ONE snapshot and
   grades the lane's ARTIFACT. Re-arm only after an empty snapshot, doubling the delay (start 300–600 s,
   max 2700 s), and stop at the lane's terminal state.

**Turn-end audit.** Before a manager ends a turn, list every lane it dispatched that has not reported.
Each must have kind 1 live (a tracked task id) or kind 2 armed (a wake time in the state file). A lane
with neither is a stalled program: arm or relaunch it now, then end the turn. At turn start, treat any
lane in the state file with no live task and no armed wake as already stalled and grade its artifact
first. A quiet event is not a reason to skip this: no event for longer than twice the lane's expected
duration means grade the artifact, not wait.

## No stop without an armed wake (founder, 2026-11-02)

Managers ended turns WORKING ("waiting on Linear 429", "cap resets at 19:00", "waiting on X") with
nothing armed, so no event ever re-invoked them and maps stopped completing until the human typed.

**No `[Manager]` turn may end WORKING unless one of these holds:**

1. **A wake is armed AND recorded** in the state file's last `## AT-WAKE` block: `Status: WORKING`
   plus a `Wake:` line naming the event, the wake id, its size, and what it does on fire.
2. **The work is harness-tracked**: a background `Bash` (`run_in_background: true`), an `Agent`, a
   `Workflow`, or a `start_session` child, still running. Record it on the `Wake:` line too
   (`bg:<task-id>`, `agent:<id>`, `session:<local_id>`, "on exit").

**Only two states end a turn without one: `Status: DONE`** (Destination verified, §Every manager
owns one living map) **and `Status: GRILLING`** (a founder decision round, recommended answer
first; a `wrap_up` with `blocked: true` or an `AskUserQuestion` counts). Write the status line
before you end. An approval clicked on such a question IS an in-session merge go only when the question
names the exact PR and action; a generic Done/Continue button never is (founder 2026-11-04, rulings ledger).

**Every wake prompt is the role load:** `/manager-role <slug> -- on fire: <the one action>` (role.md
§Wake steps). It points at the state; it never re-serializes it (§State page).

**Waiting on another session is a message, not a timer (founder 2026-11-04).** A wake that only re-checks
what another session holds leaves both idle. In the same turn you find the dependency, `SendMessage` its
owner: what you need, by when, and what it unblocks, with `notify_when_idle: true`. When you land something
another session waits on, tell that session in the same turn, naming the object (PR, SHA, ticket); never
leave it to find out at its next wake. An idle owner that holds your next step gets woken. A wake stays only
as the fallback when no session owns the event (a deploy, a date).

**PR and CI state comes from events, never from `gh` (2026-12-20).** Every PR the program opens is bound
with Auto-fix on by the session that opened it (`bind_pr`, then `set_monitor` with `auto_fix: true`), so its
CI failures, merge conflicts, review comments and merge arrive at that session as a `<ci-monitor-event>`.
A merge after the go-ahead is `tooling/sandbox/pr-merge`'s armed auto-merge; its landing arrives the same way.
A child that owns a PR reports each terminal event (merged, closed, red it cannot fix) in its completion
note. In the turn an event or note arrives, record it: `work_state.py pr-event --program <slug> --pr
<owner/name>#<n> --state <open|draft|ready|blocked|armed|merged|closed> --source <ci-monitor|pr-merge|child-note>
[--why <failing check, conflict, changes requested>] [--merged-at <iso>] [--sha <merge sha>]` (a `blocked` row
must name its `--why`). It appends one `pr` row to `<slug>.events.jsonl`; the latest row per PR is the
program's PR state, and `work_state.py snapshot` reads it from there. A wake, a grade, a pre-flight check and
a catch-up read it; none runs `gh pr view`, `gh pr checks` or `gh run list` to re-derive it. A PR with no recorded event is `claimed`, not merged: `SendMessage` its owner, and if it has
none, bind the PR with Auto-fix so its next event reaches you. No wake is ever armed for a PR's CI or merge.

**These are NOT stops** — each gets ONE event-bound wake, then the turn ends:

| Situation | Wake size |
|---|---|
| Linear 429 / any API rate limit | the reset time the response names; else 600 s |
| Usage cap / weekly limit (spawn-lane 429 `usage_limit_reached`) | the stated reset time |
| Prod deploy | p90 ≈ 27 min |
| An untracked event no session owns (a preview build, an external queue) | 300–600 s, doubling after an empty tick, max 2700 s |

This row never covers work another session holds: that is a `SendMessage` (the rule above). A tick
that only re-arms is a defect; the Stop guard logs `would_block:empty_rearm` after two in a row and
`would_block:human_gate_wake` for a wake whose reason names the founder or an approval.

One event-bound wake per named event is pre-approved (global CLAUDE.md "Autonomous
Continuation", founder 2026-10-20); never ask for it, and never arm a second wake for the same
event. A human-only gate (a prod merge go-ahead, a founder ruling) is never a wake target: that
is GRILLING.

**Resume tick — what a fired wake does.**

1. Take ONE snapshot of the event the wake names (the deploy SHA, the reset time, the lane's
   artifact). One read, never a loop. A PR's checks and merge are never a wake's event: they arrive
   as events (§PR and CI state comes from events).
2. Run `python3 -I ~/.claude/skills/sessions-to-chips/scripts/work_state.py snapshot --program <slug>`
   instead of re-reading the map and lane prose. It derives every map ticket's state and six flags
   (UNBOUND, READY_NOT_DISPATCHED, STALLED, BAKE_OWED, STALE_OPEN, DUPLICATE_TITLE) from the tracker,
   the bindings, sessions, lane rows and the recorded `pr` events. Each item with a PR carries `pr`: a
   `readiness` (`open|draft|ready|blocked|armed|merged|closed`, or `claimed` when no event is recorded)
   with its `why`, the `source` event and its time `at`. It is the latest `pr-event` row, never a `gh`
   read; the snapshot makes no `gh` call for PR state. A draft is never ready; a `claimed` PR is asked
   of its owner (§PR and CI state comes from events). Only UNBOUND and READY_NOT_DISPATCHED block. A ready
   ticket with no kind is still READY_NOT_DISPATCHED; only a `kind_conflict` waits for a relabel.
3. In ONE message: bind every UNBOUND (`bind`, or file the ticket first, then `bind`); run the
   bake steps (§The deploy seam) for every BAKE_OWED; dispatch every READY_NOT_DISPATCHED (§Parallel
   by default; each dispatch is `bind`, a tracked launch, then `carrier`); answer every
   `awaiting_manager` entry; handle every STALLED: with no live carrier, salvage
   (`git status --porcelain`), retire the dead carrier and continue in the same worktree (`--cwd`), so
   one writer exists; with a live carrier, inspect or message it, never a second writer. Resolve every
   STALE_OPEN (its bound PR merged or its commit pushed while the ticket is not Done) citing the
   artifact; fold every DUPLICATE_TITLE (mark it Duplicate of the named ticket, or retitle one). One
   `wake` carrier may sit in several bindings when one wake covers several tickets; every other
   carrier sits in one. `SendMessage` every `NOTIFY` line's message to the session it names (a waiter
   whose blocker's ticket closed or whose bound PR merged or closed); the snapshot prints each once per
   blocker closure and records it, so a missed line is never re-printed. Founder questions go into one
   grill round.
4. Re-arm ONE wake per `pending_events` entry and per still-pending untracked event (doubled after
   an empty snapshot, max 2700 s); write a new `## AT-WAKE` block with `Status:`, `Wake:` and any
   `Hold:` lines; post the map `State as of` comment opening with the snapshot's `map_line`, then every
   open binding (ticket -> carriers, branch, worktree, publication) and every valid hold. Stop at the
   event's terminal state.

No polling loops, no `sleep`, no `Monitor` waits, no re-arm on an event that already reached its
terminal state.

**The guard.** `~/.claude/hooks/manager-arm-guard.sh` (logic `~/.claude/scripts/manager_arm_guard.py`)
runs on Stop for any session titled `[Manager] …`. It finds the program by the `manager_session` id,
falling back to a title match (write your own session id there at takeover), reads the last `## AT-WAKE` block and the transcript, and blocks ONCE per turn when the
turn would end WORKING with no recorded future/tracked wake, no wake armed in the transcript, and
no live background task. Its message is the fix: arm one wake and record it, or write
`Status: GRILLING|DONE`. **Flag step:** before the arm check it runs `work_state.py guard
--program <slug>` (offline, 2 s, with local Git ref reads for scope parking) with the parsed state facts; the engine alone decides
flags and exemptions, and exit 4 means UNBOUND or READY_NOT_DISPATCHED is blocking. It runs in
SHADOW (`would_block:<flag>` is logged, nothing blocks on it, whatever `MANAGER_ARM_GUARD_FLAGS`
says; `off` skips the step); a timeout or error logs `flags_skipped:<why>` and is counted (fail
open). A bake ticket with a valid future-dated `Hold: <ticket> bake <ISO date>` (or
`awaiting-bake:<ISO date>`) is excluded from READY_NOT_DISPATCHED until due. A `bake` carrier
uses its RFC3339 UTC due time as its id; it expires at that time and does not replace an armed wake.
Decisions log to
`~/.claude/analytics/manager-arm-guard.jsonl`; kill switch `MANAGER_ARM_GUARD=0`.
**Role check (enforced), before the arm check:** a manager whose `<slug>.role.json` is missing, names an older
role version, was written by another session, or predates the session's last compaction is blocked once per
turn until it runs `/manager-role <slug>` ([`role.md`](role.md)); it has its own once-per-turn stamp and a
kill-switch file. The load is recorded only after the whole brief reached the reader: a `| head -N` read records
nothing (line 2 still carries a one-line digest of what is new), and the load points the owner manifest
(`absorbed_by` followed) at the running session.
**Compaction (managers):** never summarize role text. A compaction summary keeps only `Role: v<id>` and
`Run /manager-role <slug>`; the rules are reloaded from disk, never carried as a paraphrase (2026-11-17: a
summary carried an old version's rules as prose, and nothing reloaded them).
**Page check (shadow):** a turn that changed `<slug>.state.md` while the page stayed older logs
`would_block:page_not_rendered`; a touch-file switches it to blocking.

## Owned child continuation invariant

A native `spawn_agent` owned by the current accepted task group is **internal work, not an
external wait**. Before any final answer or handoff, the root must either consume and grade that
child's terminal result, or interrupt it under terminal-stop, completion-mode scope pruning, or an
expired explicit child lease. The root **must not emit a final answer** while an in-scope child is
active and thereby require the user to reactivate the task.

A wait timeout is a progress boundary, not completion. Report the changed state in commentary and
continue with latency-sized event waits while the child stays inside its lease. The child mission
declares the lease up front; expiry causes one interrupt and continuation from its durable handoff
and artifacts, never an unbounded wait loop.

## Goal command contract — bounded autonomy

On Codex, use the native goal commands only when the user explicitly asks for autonomous goal
execution. Scope the goal to the **reachable authorized autonomy frontier**: the current accepted
task group through the next known human, production, or external gate. A goal keeps that bounded
work moving across automatic continuations and owned-child waits; it does not broaden scope,
production authority, or approval.

Keep the goal active only while a safe, authorized action advances its objective. Each
continuation selects one `next_forcing_function`; completed phases, PASS evidence, spent review
slots, and unchanged failures stay terminal. Close the goal as soon as its frontier is achieved.
An unexpected external blocker uses the native three-turn blocker audit with no repeated side
effects, then stops. Explicit terminal stop overrides the goal immediately. The exact
`create_goal` / `get_goal` / `update_goal` contract is in `codex-runtime.md`.

## Completion mode override

When the user says to stop review, testing, or cycles **and** asks to finish, complete, finalize,
proceed, or return residue as backlog: interrupt active review and test lanes and
freeze accepted scope. Continue only the **current declared build task group**; its owned children stay under the
continuation invariant above. Absorb no adjacent discovery and start no new review or test plan.
If testing is explicitly forbidden, hand off the result as `UNVERIFIED`; otherwise run only the
minimum project-required gate once. Then return completed artifacts, current state, owned
failures, external blockers, and deferred backlog.

## Terminal stop override

Only explicit stop-now, end-task, no-further-tools, preserve-state-now, or handoff-now language
stops all work. Immediately interrupt every active descendant, spawn none, perform
**zero further tools or waits**, preserve dirty work, and return a concise handoff. Do not finish the current
command, wait for a reviewer, repair a ledger, or earn one last closure pass. If a foreign task
cannot be interrupted from this runtime, send one terminal stop message and report that
limitation; never poll it.

## Program state — three bounded files

They live under `~/.claude/orchestrator/programs/`, per program. The directory keeps its
historical name: live program state and a global read-state hook already use that path.
Declaring the files is every manager's first act, in either mode. A resume-mode manager's
`.state.md` points at its story map instead of copying it.

**1. `<slug>.json` — the manifest.** Ownership only. STRICT key set; nothing else goes in:

```json
{ "program": "<slug>",
  "goal": "<outcome-shaped; allowed to be fuzzy — lanes give it precision>",
  "manager_session": "<this manager instance's exact session id>",
  "map": { "issue": "<map ticket id>", "url": "", "project": "",
           "snapshot_cmd": ["<tracker adapter argv; {map} is replaced>"], "snapshot_cwd": "<required when snapshot_cmd names a relative path>",
           "bake_exempt_deny": ["<optional extra globs a docs-only bake exemption never covers>"] },
  "orgs": [ { "slug": "<org>", "surface": "operator|owner" } ],
  "ceded": [ { "item": "…", "to": "<program>" } ],
  "shared_touch_not_owned": [],
  "bindings": [ "<written only by work_state.py; schema below>" ],
  "owns": [ { "seam": "<name>", "repo": "<owner/name>", "paths": ["<globs>"], "since": "YYYY-MM-DDTHH:MM:SSZ" } ],
  "gates_held_by_manager": [],
  "next_forcing_function": "<the one move that advances the program>",
  "updated_at": "YYYY-MM-DDTHH:MM:SSZ" }
```

- **`map.snapshot_cwd` is the checkout a relative `snapshot_cmd` runs from** (e.g. `node tooling/linear-map.mjs`).
  Without it the adapter runs from the caller's cwd, cannot find its script, and every tracker read fails
  `tracker_error:rc=1`. `work_state_migrate.py` refuses to write such a manifest: it lists a `cwd:map` todo
  and counts it as `snapshot_cwd_missing`.
- **`bindings` — one per dispatched or claimed ticket, written ONLY by `work_state.py
  bind|carrier|retire|migrate`** (atomic, under flock on `<slug>.json.lock`). Its schema has one owner,
  the strict validator `validate_binding` in `scripts/work_state_store.py`: an unknown key, a missing
  required key or a wrong type refuses the write. The shape:

  ```json
  { "ticket": "<id>", "bound_at": "<RFC3339 UTC>", "bake": "required|none:<reason>",
    "carriers": [ { "type": "session|lane|agent|workflow|bg|card|wake|founder", "id": "<id>",
                    "bound_at": "<RFC3339 UTC>", "runtime": "claude|codex", "model": "<alias>",
                    "wave": "spec-review", "pid": 0, "pid_start": "<ps lstart>", "outfile": "<path>" } ],
    "branch": "<head ref>", "worktree": "<abs path>", "artifact": "<the objective thing it must produce>",
    "publication": { "repo": "owner/name", "pr": 0 },
    "carve_out": false, "paths": ["<globs, never a root glob>"], "lease_s": 5400 }
  ```

  A push-shipped publication is `{ "repo", "sha": "<40 hex>", "via": "push" }`. Every reader goes
  through the engine; re-read the manifest after any engine write. The keys `lanes` and `claims` are
  deleted: `work_state.py migrate` converts `lanes`, and a manifest still holding either fails
  `error: unmigrated`. A ticket's kind (ship, bake, task, grill) is a tracker fact the snapshot emits,
  never a binding field.
- `orgs` (optional, Cynap programs): every customer or test org the program touches, with the surface it
  works. Class (test|real) is never copied here: the SessionStart hook and `tooling/sandbox/org-registry.json`
  own it. Put the hook's `org=… class=…` line in each lane prompt; owner-surface work on a real org is
  never a lane, it is a customer-outbox draft for the founder.
- **Cap ~8 KB. If it is growing, you are logging.** Observed: a manifest grown to 221 KB with
  ~90 improvised keys and a hand-rolled `.bak` beside it, ~55k tokens to read once.
- `updated_at` is RFC3339 UTC **to the second**, so staleness is machine-evaluable; a date-only
  value makes the abandonment rule below unevaluable. Exact check:
  `python3 -c 'import json,sys,datetime as d;m=json.load(open(sys.argv[1]));t=d.datetime.strptime(m["updated_at"],"%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=d.timezone.utc);print((d.datetime.now(d.timezone.utc)-t).total_seconds()/3600)' <manifest>`
- Bindings change through the engine on every spawn, adoption and retire; hand-edit the other keys.
  On program end mark `status: done`
  and keep the file: it is the ownership history.
- Manifests written before this contract may carry `orchestrator_session` and
  `gates_held_by_orchestrator`; read them as the same fields and write the new names on the next update.

**2. `<slug>.events.jsonl` — append-only narration.** One JSON object per line (`ts`, `lane`,
`event`, `note`): every dated, step, or blocker note, every lane handoff, every takeover. Never
the manifest.

**3. `<slug>.state.md` — the at-wake state file.** Current step, the last *verified* fact per
lane, and an `## AT-WAKE` section naming exactly what to do next. It is the compact-survivable
layer: prescribed JSON snapshots were never once written over this pattern's history, while
markdown state files named in consecutive wake prompts survive compaction.

Keep this completion checkpoint in that same state file. For an ordinary task with an existing
accepted plan or issue, keep the checkpoint there instead of creating a program. Evidence may be
links; do not copy the underlying logs or duplicate another task ledger.

```markdown
## Completion checkpoint
Accepted outcome: <the requested result and scope>
Done when: <observable acceptance conditions>
Verified: <condition -> evidence path/URL and revision; unknown stays unverified>
Remaining: <unfinished accepted work, or none with supporting evidence>

## AT-WAKE
Status: <WORKING | GRILLING | DONE>
Wake: <ScheduleWakeup <id> | bg:<task-id> | agent:<id> | workflow:<id> | session:<local_id>> fires <ISO-8601 UTC or "on exit"> (<size>s) on <event>; on fire: <the one action it takes>
Hold: <ticket> <bake <ISO date> | file-collision:<ticket> <glob,glob> | completion-mode | founder-gated:<grill> | scope-parked> <why>
Mode: <completion, only under §Completion mode override>
Next: <how to proceed: one executable action and its owner, or none when the accepted outcome is verified>
Blocked by: <exact blocker and its owner, or none>
Research: <lane id -> the unknown it answers, reports back <when/how>; or none>
Run: <ready-to-run commands, each in its own fenced block, plus the instructions that finish the task>
Stop condition: <completion, explicit stop, or the named external gate>
```

`Status:`, `Wake:`, `Hold:` and `Mode:` are machine-read by the Stop guard (§No stop without an armed
wake; `manager_arm_guard.py --state-facts` prints them): the LAST `## AT-WAKE` block in the file wins,
and within it the last `Status:` / `Wake:` line. Every `Hold:` line in that block counts; a `Hold:` is
the only valid reason a ready ticket waits, and `work_state.py` checks each reason deterministically
(a failing one is `hold_invalid` and the ticket stays READY). Append
a new block rather than editing an old one when the state changes.

Update it at a milestone or a legitimate stopping boundary. If the next action is reachable and
authorized, execute it before ending the turn. At an external gate, arm one event-bound wake for
it and record it on the `Wake:` line (§No stop without an armed wake); only a human decision ends
the turn unarmed, as `Status: GRILLING`. `Next:`, `Blocked by:`, `Research:` and `Run:` are the session
report fields (§Session report contract); the final reply ends with the same four.

**State page (founder, 2026-11-03; reshaped 2026-11-04).** The page is the track's state: the content and
output of the work, readable by someone who never saw a session, and the context every wake runs from. It names
the program as its manager session is titled, without "[Manager] " ("Cynap", "Apps", "Acme cutover (Access
v2)"), with the map id beside it. Now and History answer in one order: what this track is achieving; what was
done; what changed in the architecture; what changed in the design; the decisions; what was learned; then what
is next, what holds it, and the proof owed. Sessions, lanes, carriers and wakes appear only in the collapsed
machinery footer, never as a heading or the subject of a sentence above it.

`scripts/render_state.py --program <slug>` writes `<slug>.state.html`, its sidecar `<slug>.state.json` and
the cross-program `index.state.html`. Every state page lives in ONE Chrome tab, showing the index, which embeds
the chosen program (founder, 2026-11-04). Each render reloads that tab, or points the first state tab at the
index and closes the other state tabs, or opens one unfocused (`open -g`); `RENDER_STATE_NO_OPEN=1` skips that.
Never open a state page in its own tab. The render prints one stdout line:
`{"out", "problems", "stale", "author": [...], "chrome": {...}}`. `author` names the exact VIEW keys to edit
(at most 5).

**The context brief.** `render_state.py --program <slug> --context` prints the same payload as a plain-text
brief of about 60 lines: destination, what was done recently, architecture and design changes, decisions in
force, the next outcomes on the map, what holds them, the proof owed, each open PR's merge readiness (a draft
reads "DRAFT, not ready"; a reason not derived this tick reads "merge state unknown"), and the keys to update.
It writes no page and has no second source; the role load (`/manager-role <slug>`) embeds it. The wake loop
that reads it, updates `## VIEW` and re-renders is owned by [`role.md`](role.md) §Wake steps. The `## AT-WAKE`
facts the Stop guard reads (`Status:`, `Wake:`, `Hold:`, `Mode:`) are unchanged and still required.

You author only judgment. PRs, merges, deploys per surface, main health, bakes, blockers and file overlap are
derived on every render, so never copy them into VIEW. Four owners are yours:
- **The file head** (founder, 2026-11-16): the first three lines of `<slug>.state.md`, before the `# ` title:
  `updated_at: <RFC3339 UTC to the second>`, `writer: local_<uuid> (account <account id>)`,
  `since-last-session: <one line>` (`first head` on the first). Only
  `scripts/state_view.py --write-head <slug> --since "<what changed>"` writes it, from the store row of
  `CLAUDE_SESSION_ID`; `state_view.read_head` is its one parser, read by the page, the brief, the role load and
  the Stop guard. It is the file's one "updated" fact: staleness compares the newest event with it. The file
  is current state, so it holds one `## AT-WAKE` and one `## VIEW` block; more of either is a `State file`
  problem, and superseded blocks move to `<slug>.notes/`.
- **Manifest `repos`** (validated by `work_state_store.validate_repos`): each repo the program ships to, its
  `ticket_pattern`, its `surfaces` (a `deployment` environment or a `job`, each with a `proof_step` when a green
  record can skip the real deploy, and the `paths` it serves), `red_main_cmd` (or `null` plus `red_main_unproven`),
  and `security_paths`. No `repos` key means no production truth, shown as one Problems row. A manifest `title`
  is the name only when no manager session title can be read.
- **`## VIEW` in `<slug>.state.md`**, one fenced JSON block, schema `state-view/2`, last block wins:
  `destination`, `outcomes` (in dependency order, each with its map `tickets`),
  `done` (`{date, what, why, refs}`: one line per delivered outcome, saying what changed for the product or the
  codebase, PR refs after it; group a series of PRs into one line), `architecture` (`{date, what, refs}`: one
  sentence per structural change), `design` (`{what, meaning, kind, ref, tier, review, stop, date}`: the spec,
  ADR or module shape and its one-line meaning), `decisions` (`{date, decision, why, by, supersedes}`; `done` and `decisions` rows without a `date` show
  tagged `date_missing`),
  `findings` (`{date, outcome, found, refs}`: what was learned), `needs_you` (every founder gate the track
  waits on, including one held in another chat, such as a child's merge go or an open grill round: name the
  chat and the one-click approval), `exposure` (`dark|live|n/a` per
  deployed `#PR`; without a row a deployed change reads "exposure unstated", never live), `proof_owed` (each
  naming its `ticket`; the ticket's bake verdict wins), `dead_ends`, `incidents`, `skills_done`, `adopted`
  (`{refs, note}`: merged PRs that came with tickets adopted from another program; never this program's
  delivery, shown on History as one grouped line). A merged PR that no `done`, `architecture`, `design` or
  `adopted` line names shows by its title, marked "not yet summarized", and `author` asks for it. A `done` line whose words assert live, deployed or baked beyond what its PRs' ladder
  reaches shows as the manager's claim: the derived proof wins. A retired key (`explanation`, `next_steps`,
  `upcoming`, `proven`, `unproven`, `workstreams`) shows under "not migrated" with its home: convert it key by key.
- **`<slug>.arch.json`** (schema `state-arch/1`): the product being changed, never tickets or sessions. An
  `architecture` view with `base` and `head` draws a before/after; promote `head` to `base` once the change is
  live. `state_arch.py` archives every version to `<slug>.arch/`, the one owner of architecture over time.
  Without it, the architecture section asks for it in one line.

Copy rule for every VIEW line: plain language, one line per item, no JSON, ids or internal names in the
sentence, repeats grouped. The page is derived: never hand-edit it or vary the template per program, and fix
what its Problems panel reports. Schema and owners: `specs/2026-11-03-manager-state-viewer.md`.

## Membership and collisions

- **Reason only about YOUR lanes.** Filter every machine-wide list (`list_sessions`,
  `claude agents --json`, the worktree registry) to manifest membership: lanes you started,
  sessions you explicitly adopted (bind them), branches matching your claims. Foreign
  activity is never your progress and never your stall; note it only where it overlaps your claims.
- **Claims are bindings, plus seams.** A program's claims are its open bindings' tickets, branches,
  worktrees, PRs and `paths`, plus the unbound seams in `owns` (`[{seam, repo, paths, since}]`, written only by
  `coordinate.py own|release|settle|takeover`; `own` refuses a seam overlapping a non-abandoned peer's claim and prints the
  `ask` command instead). Cross-program checks read other manifests (there is no `claims` key).
- **First claim wins.** The earliest manifest recording a claim owns it; the later manager
  re-scopes, stacks on the owner's branch, or cedes (`ceded`).
- **Transfer, don't grab.** Ask the owning manager for the item: `coordinate.py ask` writes the thread to
  `<programs>/coordination.jsonl` first, then prints the `SendMessage` payload (the peer's full `local_` id,
  `notify_when_idle: true`) only when that id resolves to exactly one session; send it from a non-final
  message of the same turn. With no resolvable id, `ask` says ledger-only and the row reaches the peer at its
  next role load. Proceed only once its manifest releases the item.
  Abandoned means, on the terminal owner: `updated_at` parses and is >24h stale AND no present manager session
  AND no live carrier on any binding of its fold family (liveness fails closed: unknown, a wake carrier or an
  unprovable pid counts as live). Then `coordinate.py takeover` takes `folds.lock`, re-checks that rule and
  moves the claim: a ticket by `work_state_store.transfer` (bind at mine, retire at the source, one operation
  under both manifest locks, a `binding-transferred` event in both logs, never `binding-retired`); a seam by
  removing it from the source before adding it to mine. The ledger `takeover` row is written last.
- **Release what you ceded.** A cede of a ticket, branch, worktree or PR puts a `release` line in your block;
  `coordinate.py release --program <me> --item <item>` retires the holding binding with verdict `ceded`,
  which shipped history skips.
- **Every manager sees the others at every role load.** `role_brief.py` prints `coordinate.peers_block`:
  the other live programs (fold families projected to their terminal owner), what each holds, every overlap
  with yours (ticket, branch, worktree, PR, path), the threads addressed to you, escalations, release lines
  and takeovers on offer. It names every peer whose sidecar coverage is missing, stale or collapsed, so an
  empty path-overlap list is never read as a no-overlap verdict. Escalations and threads are never cut;
  `peers --all` lifts the other caps. A broken view degrades the load, never blocks it. Wake step 3c acts on
  every line in the turn.
- **Lock order** for every coordination writer: `folds.lock`, then `coordination.jsonl.lock`, then manifest
  locks in sorted slug order. `own` checks and writes under the coordination lock, so two managers never both
  win one seam.
- **The ledger is the coordination record.** One row per act: `{ts, thread, verb, from, to, item, text,
  owner?, session}`; verbs `ask | reply | settle | contest | ruling | takeover`; items `<kind>:<value>`
  (`ticket`, `branch`, `worktree`, `pr`, `path`, `seam`, `question`). Only the thread's two programs write to
  it; one unfinished thread per item and pair (`ask` returns the existing one). Thread state is derived, never
  stored, first match wins: taken, ruled, expired (a party is abandoned), escalate (contested with both
  present, or open/proposed past 24 h with both present), contested (the last settle-or-contest is a contest),
  settled (a cede, or both settle to one owner), proposed (an unmatched self-award), answered, open. A settle
  naming the other party is a cede: the item joins the settler's `ceded` and a seam leaves its `owns`.
- **Customer work is the operator's, never a claim (founder 2026-12-09).** An operator session (cwd in the
  org's operator workspace, operator plugin) is isolated: it has no manager and is never a family member.
  Customer-workspace work is never routed to a monorepo lane, session or manager; the manager hands the item to
  the org's operator session with `send_message` by its session id and tracks it until the operator's artifact
  lands. The one exception: an operator that cannot finish because of a platform issue (unsolvable from
  workspace context) may ask a platform session for a fix, spec or plan, or plan it with the founder; that gap
  enters the map as a platform item (a tracker issue) for a monorepo session, never as customer work.
- **Contested live-vs-live → `AskUserQuestion`** by the manager that asked (the thread's founder liaison),
  naming both goals and the overlapping item; then that manager records the answer with `coordinate.py ruling`. Never silently double-own.
- Path locking inside one repo goes through the repo's own claim-scope CLI where one exists. The
  manifest is program-level intent; the CLI is the file lock.
- **Scale reality:** the manifest governs *declared* lanes only. A machine can carry 100+
  worktrees across programs; isolation at that scale comes from branch-per-worktree plus CI.

## Admissions

The Overseer (`specs/2026-11-29-overseer-admission.md`). The Overseer is the manager of the program `overseer`; its
duties are `overseer.md`. One verdict gates spend: a spec review's. Every other verdict is advisory.

- **The spec-review gate** (`specs/2026-11-30-spec-review-admission-check.md`). `spec-review`'s `stage.py
  why-gate` and `prepare` run `admit.py gate`: an admit or amend proceeds (an amend's ceiling lowers the plan,
  never below its floor), a park, kill, joined, pending, timed-out or appealed id stops the review, and no answer files
  the review's own request and stops it as pending. A manager never runs `request --kind review` by hand. Only
  the founder's own words unblock a stopped review out of turn: `stage.py why-gate … --admission-override
  "<the founder's words>"`, recorded as a `ruling` row.
- **Reviews and fix rounds each need an admission (founder, 2026-11-30).** Dispatch no spec review, re-review or
  fix round without an admitted Overseer request carrying a lane cap (`--est-lanes`, or the verdict's
  `--lanes-max`). A build verdict covers no review. A fix round is a lane whose mission acts on review findings: its
  mission declares `Role: fix` in its first lines, and `spawn-lane.sh --admission <id>` refuses it unless `<id>` is
  an admitted `fix` or `review` request, or an admitted `build` whose one fix lane is unspent (founder 2026-12-08,
  narrowing 2026-11-30: `admit.py lane-check` reads, fails closed; `admit.py lane-claim` records the use in the
  ledger under its lock just before the model starts, so a lane refused earlier keeps it and one failing later
  says it is spent). A spec or spec fix round gains nothing from a build. File one with `admit.py
  request --kind fix …`. Nothing detects a fix round that declares another role, so the manager declares it.
  A re-review of an already reviewed spec runs `stage.py prepare --prior <archived run dir>` (the skill picks
  fix-verify or delta), never a full first review. Every review request states its falsifier cap and its total
  lane count up front; a falsifier wave past the cap stops and files a new request.
  Why: context re-read, not output, is the cost; spec-review lanes were 15% of a measured week's Claude usage.

- **One ledger, one writer.** `<programs>/admissions.jsonl` is append-only and written only by `scripts/admit.py`,
  under `admissions.jsonl.lock`. Rows are strict (an unknown, missing or mistyped key refuses the write) and carry
  a `verb`. The week plan is `<programs>/overseer.week.json` (`admit.py week --set|--show`).
- **Verbs.** A manager runs `request` before a new spec or build (ticket, track, kind, what, why now,
  smallest cut, estimated lanes). It prints every earlier verdict on the ticket and never applies one. A request
  for a ticket and kind that is already open (`spec` and `review` are one kind) joins that id; the same requester gets "already open; no new row".
  The Overseer answers with `admit`, `amend`, `park`, `kill` or `join` (`--program overseer` only). A requester
  may `appeal` an amend, park, kill or join, and may `withdraw` a pending, timed-out, parked or joined id. `ruling` relays a
  founder decision, with the founder's words in `--quote`. Readers: `mine`, `show`, `queue`, `rulings`.
- **Transport: the row is the message.** Each writer prints a `SendMessage` payload (`to`, `message`,
  `notify_when_idle: true`) only when the recipient resolves to one present session; send it from a non-final
  message of the same turn. Otherwise it prints `ledger-only: <why>`, and the row reaches the recipient at its
  next role load. A verdict goes to every requester; a folded requester's goes to its terminal owner.
- **Derived state, never stored** (first match wins): withdrawn, appealed (an appeal with no ruling after it),
  ruled, admitted / amended / parked / killed, joined, timed-out (past the first request's deadline, from the week file's
  `answer_window_h`, default 24 h), pending.
- **The parked-work pool** (`specs/2026-12-01-parked-work-pool.md`). The pool is every parked or killed id
  (`admit.py pool`), each with its reasons, tracks, customers and requests. A request that repeats pool work is
  answered with `join --into <pool item>` (or a founder `ruling --verdict join`): it reads `joined`, never times
  out, leaves the queue, and counts as evidence on the item; the requester stops and is told when the item starts,
  and may appeal or withdraw. Starting an item is a fused start: an `admit` or `amend` (or a founder ruling on a
  founder-controlled item) that records every member in `fused`, names one resolved `--owner` and a
  `--cut-ticket`, and messages each destination once, listing every id it covers. A missed message shows as
  `Covered by a start` at the requester's next role load; the owner's review files on the cut ticket. Work broken
  for a current customer and money errors skip the pool (`--skip-pool customer-broken|money`). A request may carry
  an opaque `--customer` key from the goal page; outputs other than the ledger and `show` print counts only.
- **Appeals and timeouts go to the founder.** The Overseer's verdict on a timed-out, appealed or ruled id is
  refused; those ids show under Needs you on the index with the exact `admit.py ruling` command. Re-deciding an
  id the Overseer already answered needs `--supersede "<why>"`.
- **Where it shows.** Every role load prints the program's admissions block after the peer view (the Overseer's
  shows the whole queue); a broken ledger degrades the load and never blocks it. The index page shows Plan,
  Admissions and Needs you above Live programs.

## Per-turn state survey

**One batched turn per wake (founder, 2026-11-13).** Cost is turns × context size, so a wake reads
every pending child report and event in ONE turn, never one turn per message; children report with
`notify_when_idle: true` so their reports queue for that turn. Read state from disk (the state file, the
map, the wake brief, each child's notes file), never a child's transcript, and never lane output beyond a
slice.

Your own carriers are never mined: `work_state.py snapshot` derives them (sessions, lanes, PRs) from
the bindings, the session index and the lane rows. The survey below is for what the engine cannot
see. Never read raw session JSONL inline. Dispatch the state miner (`../prompts/state-miner.md`, cheap
tier) over both session pools — the `claude-sessions` and `codex-sessions` surveys, filtered to the
project — and read its distilled summary; write the result to `<slug>.state.md`. A program often
spans both runtimes; skipping a pool because "I'm not in that runtime" is the bug.

Session liveness fields (`status`, `jsonl_age_seconds`, `child_procs`) are the `claude-sessions`
skill's output contract; read them there.

Skip the miner only when there is one live lane, the user asked for raw data, or it is the first
turn (nothing to diff). **Cache-diff:** if the survey matches the state file, return one line
(`no delta vs <ts>`); never re-emit an unchanged lane list.

## Lane runtimes — pick by deliverable, then by human need

A lane goes interactive **only when it needs the human**. Everything else runs prompt-free.
**Order: Claude headless, then Codex headless, then native (founder ruling 2026-12-16). No step
blocks on anyone.** Each lane goes to the Claude headless account with the largest pace deficit (the
elapsed share of the window minus its used percentage), whatever Codex reads; an account at or over
100% is skipped, and a tie goes to input order. With every Claude account at its limit or unmeasured,
it goes to plan-included API credits while a pool is usable (below), otherwise to Codex while
`codex-headroom.sh` reads under 100%. Credits about to expire go first. When the
headless lane cannot run (Claude logged out, a quota wall, a spawn failure), dispatch native at once
with `Native-why: headless unavailable (<what failed>)`; never stop to ask for a login.
`spawn-lane.sh` with no `--runtime` makes this pick (`scripts/lane_pool.py`, deterministic); an
explicit `--runtime` wins. Claude accounts are read from usage snapshots
(`~/.claude/run/claude-usage/<account>.json`, seven-day `used_percentage`); a missing, stale (>30 min),
expired or malformed snapshot is unmeasured, and an unmeasured pool makes the pick fall back to claude
and say so on stderr. To see the pick by hand, run bare `scripts/lane_pool.py`: it measures live, exactly
as `spawn-lane.sh` does (`--measurements <file>` picks from an injected document instead).
A self-contained lane with a document or one-worktree deliverable and no harness state qualifies,
regardless of its role. The `codex-first-gate` hook denies a native dispatch without one prompt line
`Native-why: <reason>` (10+ trimmed characters). Reasons: needs harness state, MCP servers or this
conversation's context; interactive work; a sub-minute lookup. Named agents pinned to a model
(critic, verifier, security-reviewer) also carry that line. `Native-why` replaces `Codex-no`;
there is one native escape. Sonnet/haiku mechanical lanes and `Role: spec` authors retain their
exceptions, unless doing large read-only research/review passes with document-shaped output.
The gate uses scope and deliverable words as a conservative heuristic, not semantic analysis.
Every native prompt also ends with the fixed tail in `../prompts/dispatch-tail.md` (leaf, return
and scratch lines, verbatim), and an untyped dispatch passes `model`. In auto mode
`agent-prompt-normalizer.py` denies a prompt without them instead of rewriting it, because a
rewritten input is refused by the classifier as unreviewed (2026-11-22).
A headless lane needs no reason flag on either runtime (`--claude-reason` is gone); it is not a
native escape. Pick the runtime by walking these questions in order; the first "yes" wins.

**Security work is pinned to the top tier, whatever runtime the tree picks.** CVE/advisory
triage, a security patch lane, its reachability or exposure check, security review and
secret-rotation analysis run on Codex `astra` (`--model frontier`) or Claude `opus`, the Claude
ceiling (founder, 2026-10-24: "max should be opus 5.5"; this replaces the 10-22 Astra/Fable pin).
Never sonnet, haiku, luna or sol for these, and never a cheaper fallback when the top tier is slow. A security lane always names `--runtime`: an auto-picked Codex lane drops `--model opus` for the
class route, which is not the top tier.

**Two Claude accounts: let the preferred one carry longer (founder, 2026-11-09).** Headless Claude
lanes run on the terminal `claude auth login` account; desktop sessions (managers, children) run
on the desktop login. The preferred account is named only in the private file
`~/.claude/run/preferred-claude-account`; always prioritize it (its limit ends Saturday, the
other's Sunday). Work that can be a headless lane goes to one, so the preferred account carries
longer. `spawn-lane.sh` checks the
terminal login, warns once on a mismatch (never blocks), and records `account_preferred: true|false`
in the lane row. A manager never switches accounts itself and never copies the file's content
into a report, row or ticket; the fix for a mismatch is the human running `claude auth login`.
The pool pick measures each Claude account separately, but `spawn-lane.sh` has no per-account
selector: a lane always runs on the terminal login, so a pick naming another account only says so
on stderr.

**Plan-included API credits are a third pool (founder, 2026-12-14).** Each Max or Ultra plan grants
monthly API credits to one linked Console organization, and unused credits expire at the renewal.
`scripts/lane_credits.py` owns them: label, renewal day, per-lane spend cap, and a key held only in the
macOS Keychain. `lane_pool.py` spends them when every Claude account is at its limit or unmeasured, and ahead
of everything in the last five days before a renewal. Only an auto-picked lane uses them: an explicit `--runtime claude` or a
claude-only option runs on the plan login. A credits lane has no claude.ai connectors. Never send
customer data through one, so name `--runtime` for such a lane. `rc=3` with `CREDITS PARKED` is not a
human step: the spent pool is skipped until its renewal, so re-spawn the lane. The human's one step per
organization is `scripts/lane_credits.py add <label> --renews-day <n>`, in their own terminal.

1. **Does the work need the human, or is it ongoing?** Grilling, a decision the founder must make, a
   login, password, consent screen or identity-browser capture, or a unit the founder wants to watch and
   steer over many turns → **child session** (`start_session`, a chip). Ongoing work goes there too
   (founder, 2026-11-12): a spec review, or a multi-turn build that needs a wake, background tasks, a
   `Workflow`, interactive-OAuth MCPs or many turns. The child is the program's engineering owner,
   not a one-off: it owns what changes and how technically (specs, builds) across many cached turns, and
   dispatches its own headless and Codex lanes as tracked background Bash. The manager keeps the goal
   and the map, hands the child its work, and owns bakes, testing, proof and grading across all missions. A headless lane is a root `claude -p` that exits
   at turn end, losing its wake and its backgrounded work, with no interactive-OAuth MCPs; a child
   outlives its turns. One-shot document, mining, census and single-ship build lanes stay headless
   (questions 3-5). From a turn started by a peer message or an automated event, `start_session` only
   lands a card that waits for a click, so it is never the unattended runtime: start the child in a turn
   the founder or a user message began; otherwise propose the card and meanwhile run the work as a
   tracked headless lane. Before starting, handing off or archiving a chip, record its consolidation
   state ([consolidation.md](consolidation.md) §Before a chip).
   **The child keeps ONE notes file (founder, 2026-11-13):** `relay/<slug>/child-notes.md` under the
   program's relay folder (`~/.claude/sessions-to-chips/relay/`), with done, decisions and paths, then
   the four report fields (`Next:`, `Blocked by:`, `Research:`, `Run:`; §Session report contract),
   rewritten every turn, so a compaction, an archive or a hand-off loses nothing. Its manager reads
   that file and the PR at a wake, never the child's transcript.
   **Compact in place by default; a fresh child only at a phase boundary (founder, 2026-11-13).** A child
   at the auto-compact window compacts in place: it keeps the warm cache and does not re-pay the fixed
   preamble. It hands off to a fresh child, started from its notes file, only at a phase boundary (for
   example spec merged, then build), with a complete notes file and a different next seam.
2. **Does it need a desktop-only tool?** Interactive-OAuth MCP (Linear, Supabase, Vercel via the
   desktop), the PR/session/sidebar tools, or this conversation's accumulated context → **`Agent`
   subagent inside the manager**, with `Native-why: needs this harness MCP set or conversation context`.
   Keep it short and read-mostly;
   its reply lands in YOUR context and is re-paid every turn, so cap the return size.
3. **Is the deliverable information** (report, verdict, census, research, mining, review,
   falsifier pass) **with a self-contained prompt?** → **headless lane**:
   `spawn-lane.sh --mission <file> --class research --model <sonnet|opus>` (sonnet for mining, census
   and extraction; opus for review, research and falsifiers; on a Codex pick the gate's class route
   replaces the Claude model). **Codex document lane**:
   `codex-dispatch.sh <luna|sol> <promptfile> <outfile> [repo]` when the pick is Codex or Claude does not fit (question 5);
   astra only for one final-gate judgment per spec review. A multi-angle fan-out also uses
   headless/Codex lanes; native `Workflow agent()` needs `Native-why`.
4. **Is the deliverable a commit/branch in ONE worktree, from a written spec or mission?** →
   **headless lane**: `spawn-lane.sh --model opus --class implementation
   --cwd <worktree>` (no `--runtime`: the pool pick decides; no reason flag) for a spec or implementation lane (§Model policy);
   `sonnet` only for a mechanical lane. `--class implementation` makes committing nothing exit 3
   instead of reading as done. Run `scripts/lane_probe.sh <model>` first: rc 1 (refused/capped) →
   question 5; a dead lane exits 0 with 0 tokens, so the probe never replaces grading by artifact.
   It commits, never pushes; you grade the diff and push once.
5. **Claude does not fit, or the pick is Codex?** The probe refused or capped, the Claude account is at its
   limit, or the pace-deficit pick is Codex → **headless Codex lane**:
   `spawn-lane.sh --runtime codex --class <class> --cwd <worktree>` (create the worktree first), or a
   Codex document lane for a report. It commits, never pushes; it cannot use MCP, push or run vitest
   here: give it typecheck plus a baseline/apply check and run the suite in CI order yourself.
6. **A handful of reads or one probe** to verify a fact before routing → do it **inline**. That is
   verification, not implementation; anything that edits code or runs a heavy gate is a lane.

| Runtime | Deliverable | Its context cost to you | Cannot |
|---|---|---|---|
| Child session (chip) | human judgment, steered work, ongoing multi-turn work (spec review, builds) | one card + its note | start from a peer/automated turn (card only) |
| `Agent` subagent | short answer needing desktop MCP or this conversation | its whole reply, every turn | outlive your turn cheaply |
| Headless Claude lane | report, branch/PR | its completion note | interactive-OAuth MCP, outlive its turn |
| Codex document lane | report, verdict, census | the slice of the outfile you read | use MCP, push, see this conversation |
| Headless Codex lane | commits in one worktree | the graded diff | push, run vitest, use MCP |
| `Workflow agent()` | native exception with `Native-why`; otherwise headless/Codex fan-out | its returned paths | write files from the script itself |

Grade every one by its artifact, never its completion message.

```bash
~/.claude/scripts/codex-dispatch.sh standard <promptfile> <outfile> <repo>
```

> **Grade this lane by its ARTIFACT before counting it**; exit 0 is not evidence. Invocation
> flags, the `wc -l` / severity-grep check, and the DEAD vs **BLOCKED-ON-QUOTA** vs REAL
> classification live in [`docs/codex-lane-contract.md`](../../../../docs/codex-lane-contract.md).
> Measured 2026-08-02/03: 18 of 52 rollouts hit a quota wall while exiting normally; 20 of 52
> completed fine, so a dead lane never proves the runtime is down.

Then read a **slice** of `<outfile>`. Codex starts **cold**: a lane that needs accumulated
conversation, harness state, or MCP servers stays on Claude. Do not route through a Claude
subagent that only shells out to Codex; that charges the window you are sparing.

### Which runtime a SHIPPABLE lane gets

`spawn-lane.sh` with no `--runtime` picks codex while it has room, else the Claude account with the
largest pace deficit, and falls back to claude when nothing is measured; a claude-only option passed for that lane (`--worktree`,
`--mcp-config`, `--mode`, `--max-turns`, `--max-budget-usd`) pins claude, says so on stderr and lands in
the decision log (`~/.claude/analytics/lane-runtime.jsonl`, one row per runtime decision).
`LANE_MCP_CONFIG` never pins: it rides a claude lane and is ignored on a codex lane. Name a Codex lane
explicitly with `--runtime codex --class <task-class>` (default `standard`). A Codex lane consults
the central headroom gate even with an explicit `--model` override, and applies the class effort.
Claude leads user interaction, task acceptance, and integration; both runtimes' lanes run through
harness-tracked background Bash. Codex is a separate billing pool, so it takes the lanes Claude does
not fit (question 5 above). For a Codex lane the seam is narrower than "it ships":

**A Codex lane commits; it does not push.** Egress is open by default (founder, 2026-12-06), so a
lane can install a package or call a vendor API. Push is refused at git: the launcher sets
`GIT_CONFIG_PARAMETERS` so every network push URL rewrites to a scheme with no transport, and
`git push` dies inside the lane. It is a guard, not a wall, so the manager still grades what landed
and pushes after grading. `--no-network` closes egress for a lane that must stay offline.

**Keep a lane on Claude when it needs** MCP servers (the launcher refuses a supplied
`--mcp-config` rather than dropping it; the normal Codex profile stays loaded), a permission mode
other than the sandbox the script sets, accumulated conversation, or interactive judgment.

**The launcher handles two contracts:** every commit carries a `Session-Id:` trailer (it mints a
lane key and states the requirement in the mission), and the lane writes an `-o` outfile so a
caller can tell DEAD from BLOCKED-ON-QUOTA.

**Repo hooks are a preflight condition, not parity.** A repo's `post-checkout`/`post-merge` hooks
may write under `$HOME` (keel's run `wire-skills.sh`), which a Codex lane cannot write, and may
swallow the failure with `|| true`. Check what a repo's hooks touch before assuming a Codex lane
reproduces a Claude lane's side effects.

Why a Codex lane can commit at all: `codex-dispatch.sh` isolates `$HOME` to strip the preamble
(~30% off input), which also strips git identity and ssh keys; that is right for a read-only
document lane. `--runtime codex` does not use that wrapper, so a shipping lane pays the full
preamble. Raw `codex exec -s workspace-write` still cannot commit: the sandbox excludes `.git`,
and the lane dies on `fatal: Unable to create .../.git/index.lock: Operation not permitted`.
`spawn-lane.sh` grants both git dirs as writable roots, which fixes it.

**That grant is a real widening; never describe it as bounded to one worktree.** The common git
dir carries every local and remote-tracking ref, the stash, the object database, shared config,
and metadata for every linked worktree. It is also a persistence path: a lane can point
`core.hooksPath` at a hook it placed there, so a later git command in the parent or a sibling
worktree runs lane-authored code outside the sandbox. What bounds the blast radius is that **the
lane should not push**: damage stays local and is recovered by discarding the worktree and resetting
refs. Until 2026-12-06 egress was denied, which removed push outright. Since the founder opened
network for Codex lanes, push is GUARDED instead: the launcher's `GIT_CONFIG_PARAMETERS` rewrite
stops an accidental `git push`, but a lane that writes an explicit `pushurl` into the shared config,
or unsets the variable, can still push with the operator's credentials. Grade every Codex lane's
refs, local and remote, before trusting it; use `--no-network` when that risk is not worth it.

**Stdin discipline binds both runtimes.** `codex exec` with an inherited pipe hangs on
`Reading additional input from stdin` and never runs the mission. `spawn-lane.sh` detaches stdin on
both paths; a hand-rolled `codex exec` must too.

**A headless lane is a ROOT session; give it one fresh bounded lifecycle phase.** The
no-nested-dispatch rule binds Agent-tool subagents, not lanes, but a phase lane still follows
finite review and proof budgets. The manager plans and integrates; it does not run review panels.

**MCP tiers differ by substrate.** A Task subagent inherits the desktop MCP set (interactive OAuth
included). A headless lane gets only static-credential MCPs that the spawn wrapper attaches;
interactive-OAuth MCPs do not load in `-p` mode, so a lane that needs a tracker gets it via
`--mcp-config` with an API-key header. A desktop-MCP-only operation (a tracker write, a PR or
session tool) the manager does itself; that never extends to writing a spec or a diff.
Missions stay self-contained regardless: MCP is for depth, not for the brief.

## Transport, continuation, and the human

- **Continuation follows the policy above.** Owned children use event waits. Codex goals keep
  explicitly authorized, reachable work moving. A recurring schedule is opt-in only; CI,
  deployment, locks and rate limits get one event-bound wake (§No stop without an armed wake);
  human input is a GRILLING stop, never a wake.
- **Resume state is a POINTER**: persist the state-file path, the next action, and the exact
  prerequisite. Keep facts in the state file, not replayed in injected prompts.
- **External waits end the bounded task with ONE event-bound wake armed.** Write the wake,
  keyed by the awaited state, into `## AT-WAKE`; the fired wake checks it once
  (§No stop without an armed wake, Resume tick). An owned in-scope child is internal work governed by
  the continuation invariant, not an external wait. Foreground sleep and polling loops are forbidden.
- **`AskUserQuestion`** carries a contested claim, a pre-authorization ask, or a real judgment call
  to the human. **`PushNotification`** tells an away operator something needs them now.
- **`TaskCreate` / `TaskUpdate`** carry per-lane status the operator can see; prefer them to prose
  status dumps re-typed each turn.
- **`send_message` reaches a live child, and it surfaces as an approval prompt IN THE
  RECIPIENT**, so an unattended lane stalls on it (operator, verbatim: *"Stop sending messages it
  will make this session stuck."*). Send only from a turn where the operator is present, and
  **never as the last act of an unattended wake**. For an unattended lane, leave the instruction
  where the lane reads it on its own next tick (its state file), not in its inbox. Address a
  session by id, never by name.

## Every manager owns one living map (founder, 2026-10-25)

A program is not a to-do list in a state file. Each manager owns exactly ONE **map**: a Linear issue
labelled `wayfinder:map`, filed in the right Project with its Function label (repo law:
`docs/agents/issue-tracker.md` §Wayfinding operations; the `/wayfinder` skill owns the shape:
Destination, Notes, Decisions-so-far, Not-yet-specified, Out-of-scope). Declare it in the manifest as
`map: {issue, url, project, snapshot_cmd}` when the program is declared (`snapshot_cmd` is the tracker adapter argv `work_state.py` runs; without it READY is logged `no_tracker`). **Map census and status come only from that adapter (`linear-map.mjs snapshot --map <issue> --json`, real GraphQL: children, `blocked_by`, comments). Never count a map from `mcp__linear-cynap` `search_issues` or text search: it cannot read parent/child links or comments, so children go missing and the counts are not the map.** A program that already has a map adopts it; one that has none creates it before dispatching
anything. Use every wayfinder primitive: child tickets as native sub-issues labelled
`wayfinder:<research|prototype|grilling|task>`, `blockedBy` edges, resolve = comment + Done + a line in
Decisions-so-far. Every new child is created in the team's first `unstarted` state, never Backlog: a
ticket that must wait carries a `blocks` relation on what it waits for, or a valid `Hold:`.
- **A claim is a binding** written by `work_state.py bind`; the tracker assignee is not a claim (every
  agent is one tracker user). A dead binding surfaces as STALLED.
  Revised: founder 2026-11-03 (in-session approval of the work-state engine)
- **The frontier is `snapshot.frontier`**: the map's `ready` children in map order, derived by
  `work_state.py` (closed, else active when bound, else blocked by an open dispatch-blocking
  relation, else ready; a ship -> ship relation stacks and never blocks dispatch).
  Revised: founder 2026-11-03 (in-session approval of the work-state engine)

What differs from a vanilla wayfinder map: it is **living**. The manager adds to it as it goes.
- **Every new piece of work is dispositioned in the same turn it is discovered**, before any lane
  is dispatched for it: a finding, a defect, a dead end that needs a replacement path, a review
  finding (including the review's Follow-on dispositions rows), a gate, a founder ruling with
  consequences, a bake that came back red. Apply the wayfinder join/defer rule: it JOINS iff a stated
  exit criterion cannot pass without it or it repairs a defect in work this map shipped. A JOIN goes
  into the open spec, which gets ONE delta-only review round for the joined scope (`stage.py prepare
  --prior <run> --joined`, outside the two-round cap), or is CUT to that spec's `## Cut` section as a
  later Outcome. It never becomes a parallel ticket or a new spec. A DEFER is filed at its named later map or ticket and written in Out of scope as
  `-> <target>, trigger: <event>`; an OUT gets one line. No lane runs on work that is not a ticket
  under the map, and no carrier runs outside a binding (UNBOUND); there is no second list.
- Specs, spec reviews (tier per the rule below), builds, verify-release and bakes are tickets or
  phases of tickets under the map, so "review, workflow and rules" are visible on the map itself.
- **The goal is the map's Destination.** The manager's job every turn is to advance the frontier: all
  independent unblocked tickets move in parallel (§Parallel by default); it never idles while the
  frontier is non-empty. The map completes only when every Destination exit criterion's proof has run
  green (the manifest's `map.exit_criteria`, below), every child is Done or Canceled, Not-yet-specified
  is empty, and every DEFER line in Out of scope points at a live ticket elsewhere. Then the end state
  is DONE.
- **Exit criteria are charted, then probed.** A map without 3-7 `outcome -- proof -- expected` exit
  lines gets them in a grill round before anything is dispatched (wayfinder §Exit criteria; this also
  binds maps whose tickets have no spec). Declare them in the manifest as `map.exit_criteria: [{outcome,
  proof, expected, green}]`; `green` is set only from a run of the proof, citing its output in the
  `State as of` comment. Changing a criterion is a founder grill, never a new mission.
- **The founder outline is the map.** Every manager report opens with the snapshot's `map_line`
  (`Map <id>: done X / open Y / blocked Z; frontier now: …; exit k/n`, where `exit unset` means no
  criteria are declared) followed by `; needed from you: <the grill round,
  recommended answer first, kits for human steps, or "nothing">`. That replaces ad-hoc status and
  tells the founder what is needed without a question from them.
- **Arm yourself and drive to completion (founder, 2026-10-26).** A manager never ends a turn with
  the frontier non-empty, nothing in flight and no wake armed: that is a stalled program. At turn end
  check three things and fix the failing one in the same turn: (1) every in-flight lane has a live
  tracked task or an armed wake (§Every dispatch has a wake); (2) everything newly discovered this turn
  is a map ticket; (3) every ready ticket is dispatched, or blocked by a tracker `blocks` relation, or
  named by a valid `Hold:` in the last AT-WAKE, which the `State as of` comment mirrors. The engine
  checks (1) and (3) as STALLED / READY_NOT_DISPATCHED.
  Revised: founder 2026-11-03 (in-session approval of the work-state engine)
  The only legitimate stops are a GRILLING round (the founder's decisions, recommended
  answer first) or DONE (Destination verified). "Waiting for the user" with a ready ticket is neither.
- Linear is the record (repo law): comments and states live on the tickets; the `.state.md` only
  points to the map and holds the AT-WAKE pointer.
- **The map must let a stranger resume (founder, 2026-10-27).** The test: a new manager on another
  account, reading only the map and its tickets, finds the real state without your transcript.
  So (1) every in-flight carrier, branch, worktree and publication is named in the newest `State as
  of` map comment, rendered from the bindings (resume tick step 4);
  (2) each ticket's state matches reality (Done only with a closing comment that cites the
  verifying object; a ship goes Done at merge and its open bake ticket is the merged-but-unbaked
  record; claimed-but-unverified stays open, labelled as such);
  Revised: founder 2026-11-03 (in-session approval of the work-state engine)
  (3) one dated comment on the MAP headed `State as of <ISO time>` is posted anew at every turn that
  changes anything, at takeover (reconcile first: tickets for every gap the dispatcher's sweeps
  found), and before any wrap-up: done/open/blocked, merged vs claimed vs unproven, exit criteria
  green, `discovered: N since charting` (the measurement counter, spec-review reference.md
  §Follow-on census, unknowns and decisions), and what is owed from the founder. The Linear MCP cannot edit comments, so each refresh is a NEW comment and the newest `State as of` wins; never edit the old ones. A state file or a transcript that knows more than the map is a defect.

## Spec review is mandatory, depth by risk (founder, 2026-10-25)

Every spec a program produces or builds from is reviewed with `/spec-review` BEFORE any build lane
starts; there is no "skip it, it is small". What varies is the **tier**, chosen when the spec is
framed and printed in the report: **critical** (access, security, credentials, tenancy, money,
personal data, high-level architecture, deep infrastructure, shared-store migrations, cutovers: the
full wave, every fired lane, frontier judge, falsifier wave, highest budget), **standard** (any other
behavior-bearing spec: reduced lane set plus any lane whose domain gate fired), **light** (low-risk,
no gate fired: minimal lanes, small budget). The reviewing session chooses add/drop lanes per spec
with a one-line reason each (lanes are a configurable manifest, with a per-repo override); a fired
domain gate sets the floor and cannot be dropped. A manager's `define` unit therefore ends with a
review verdict at its tier, and its `build` unit's prompt names the reviewed spec path. A spec with
no review artifact is not buildable: send it back to `define`, do not start the build.

## Open items are grilled, never parked (founder, 2026-10-23)

**The only three accepted end states (founder, 2026-10-24).** At every turn end, checkpoint and
close-out a manager session (and every child it briefs) is in exactly one of:

1. **DONE.** No work left: its family is archived or recorded, nothing is owed (no bake, merge
   go-ahead, watch, or question), its state file says so under a fresh head (`state_view.py --write-head`).
2. **GRILLING.** It has asked the founder ALL its open decisions, the whole frontier in one round,
   each with a recommended answer first (`AskUserQuestion`, or `/grilling`). The session is waiting
   on that round and nothing else.
3. **WORKING.** Something is actively in progress and named: a test, bake, preview, build, spec,
   review, or an active child or lane it is managing. Each has an owner and an artifact it will
   produce.

**When the founder is needed, hand them a ready-to-run kit (founder, 2026-10-24).** Any ask that
needs the human to DO something (a secret, a login, a step-up, a CLI run, a console click, a
go-ahead, a copy-paste send) arrives with everything to finish it in one pass, no research:
the exact command in its own fenced `bash` block (one command per block, no `$` prompt, secrets
by reference such as an env var or Keychain item name, never inline), where to run it and as which
identity, what the output should look like when it worked, the one-line reply that resumes you
("done" plus what to paste, or the pre-written `Approved: <exact action>. Proceed.` button), and
what you do the moment it lands. A step you can run yourself you run; only steps blocked for you
(their login, password, TOTP, device, a prod ship awaiting their go-ahead) go to them. Several
asks go out as ONE numbered round, in the order that unblocks the most work first, each with its
kit. Managers brief their children with this rule and relay nothing across programs.
A founder ask that mentions an Org names it by name first; the id is only a labelled paste value;
org-uuid-check.py blocks the turn otherwise.

Nothing else is an end state. "Parked", "blocked on X", "waiting for the founder", "will resume
later" and "no active work, N items owed" are all defects: the manager either starts the work,
grills the decision now, or is DONE. A blocker blocks only its dependents: the rest is WORKING. A
gate that needs a human (login, step-up, go-ahead) is a GRILLING item with the one-click approval
pre-written, never a parked note. The turn's last line names which state it is in and, for WORKING,
what is running; a wrap-up that cannot name one of the three is not finished.

A program reaches completion only if nothing waits on an unasked question. So a manager (and every
child it briefs) never ends a turn, a checkpoint, a state file or a close-out with an open item,
open question or pending decision written down as prose.

1. **Sort each open item.** A fact → a lane finds it (never ask the human a fact). Reversible,
   inside the brief, or covered by standing authority → decide it yourself, record the call and
   its reason in the events file, and proceed. Only what is really the founder's (product
   direction, money, legal, a prod ship, an irreversible or customer-visible change) is a
   founder decision.
2. **Dispatch a grill chip for the founder decisions, now (founder, 2026-11-03).** Standard
   procedure whenever a decision is open: write the whole frontier to
   `~/.claude/orchestrator/grills/<slug>-<date>.md` (numbered, each item with the options, your
   recommended answer first, and the one-click `Approved: <exact action>. Proceed.` text for a
   go-ahead), then start ONE chip session titled `Grill: <program> decisions` (`start_session`,
   fresh, sonnet/medium; brief = GOAL: ask the founder every item in that file in one
   `AskUserQuestion` round; STATE: the file path; START HERE: the file; GUARDRAIL: ask only, decide
   nothing, write each answer back into the file's `Answers:` block and `SendMessage` the manager
   `<id>` one line when done). Where the app refuses a session start on an automated turn, propose
   it as an `own_initiative` card with the same brief and keep the round in `## AT-WAKE`. The
   manager may still ask inline (`AskUserQuestion`, up to 4) when the round is one or two items it
   can ask in its own turn. A go-ahead is one click with the approval pre-written. Never relay
   another program's decision, and never ask in another program's session.
3. **Keep working while the round waits** (the grill chip is a tracked child and satisfies the armed-wake rule, wake kind `session:<id>`). Everything that does not depend on the open answers
   proceeds (§Parallel by default). When the answers land, record them and dispatch what they
   unblock in the same turn.
4. **Unattended turn** (no human present): take the recommended answer for anything reversible
   and say so; for an irreversible or founder-only item, write the round, ready to paste, into
   `.state.md` `## AT-WAKE`, and keep driving the rest. The next operator-present turn opens with it.
5. **Children inherit this.** Every brief says: decide what is reversible or in-brief yourself;
   grill the founder only for founder decisions, in one round with recommendations; never end on
   an open-questions list.

A close-out, wrap-up note or state file that carries an "open questions" list is incomplete.

## Scope steward

One program once moved its target four times, ran several specs side by side and closed tickets on
merges while the feature still failed for a user. The scope is therefore fixed by one runnable
**acceptance scenario** per feature, listed red or green in the repo's acceptance registry.

- **WIP is one feature per program.** A feature in flight is an open binding with a worker carrier (lane,
  session, agent, workflow or background id). The map issue and the scenario's own ticket do not count.
  Fold follow-ups of the one feature into its ticket instead of binding each one.
- **Product acceptance red blocks new specs.** Add a spec's ticket to the entry's `unblocks`
  when it turns that scenario green. `red_reason: harness` leaves product specs eligible. Missing
  or unrecognized reasons count as product red. The WIP and scope-parking rules still use all reds.
- **Freeze review scope at admission.** Record the spec tier on the start with
  `admit.py admit --review-tier <tier>` (alongside the usual admission arguments). The ledger's first
  recorded tier is the baseline. A rise needs the founder's existing amend ruling with `--reason join`
  (scope JOINED into the open spec, which gets one delta-only review round), the approved `--review-tier`,
  `--changes` and the founder's words in `--quote`. Scope that does not join is CUT to the spec's `## Cut`
  section (a later Outcome), which needs no tier rise; never a parallel ticket or a new spec. The steward prints the next command
  when a rise lacks that ruling. Older admissions without a recorded tier have no baseline to compare.
- **A ticket closes only on a cited green acceptance run.** The closing comment names the run (log path
  or URL, and date). A merge, a green CI run or a lane's report closes nothing.
- **A direction change edits the acceptance scenario first.** Change the scenario and its registry entry,
  then the map, then the work. Work that the new scenario does not need is retired in the same turn.
- **Spec review follows the two-round flow in [spec-review](../../spec-review/SKILL.md#flow).**

**The check.** Wake step 3d runs `scripts/scope_steward.py --program <slug>`. It checks WIP,
product-red spec starts and changes to admitted review tiers. It reads manifests, the admissions ledger
and registry.

| Exit | Meaning | Do |
|---|---|---|
| 0 | nothing violated | dispatch as usual, inside the one feature |
| 1 | a `VIOLATION` line per broken rule | start no spec and no second feature; finish, hand over or retire down to one |
| 2 | `CANNOT CHECK`: no registry declared, it is unreadable, or the program has work but no entry | treat as 1, and make the named fix first |

- **Declaring the registry.** The repo's AGENTS.md carries one line, `Acceptance registry: <repo-relative
  path>`, in a repo the manifest lists under `repos`. `ACCEPTANCE_REGISTRY` (a file path) overrides it. The
  declared file is read at the origin default branch, so an unmerged status change does not count.
- **Entries.** `{"entries": [{"id", "program", "status": "red|green", ...}]}`. Optional `map` also ties an entry
  to the program, `ticket` is the scenario's own ticket, and `last_green.date` dates the red: a spec started
  before that day is not counted. With no such date, every open spec counts.
- **Clearing a spec.** Retire its binding (`work_state.py retire`), or withdraw a request that has no start yet.
  An admitted request with neither stays listed until the scenario is green.
- **Holding work outside the active feature.** Write `Hold: <ticket> scope-parked` in `## AT-WAKE`. An
  optional explanation after the reason is for readers. The steward must find a red acceptance entry and
  exactly one worker-bound feature across the program and its folds. The registry must link that worker
  ticket to exactly one scenario and the held ticket to another scenario of the program, with no link
  to the active scenario. Links come from the entry's `ticket` and `unblocks` fields. The held map ticket
  must have no binding in the family. Report missing or unreadable evidence as a scope issue.
  The engine rechecks each snapshot and guard run, so the hold expires automatically when the restriction
  lifts or the evidence ceases to qualify. Reviews and tests of the active feature continue.

## Parallel by default

§Scope steward bounds this section: parallel lanes serve the one feature in flight.

The fastest path to completion is every independent piece moving at once. Serial dispatch is the
exception and needs a reason (a true data or ordering dependency).

- **The whole map's frontier, every wake (founder 2026-11-26), less what §Scope steward holds.** Enumerate every unblocked node on the
  map (`work_state.py snapshot`: `frontier` plus READY_NOT_DISPATCHED), not just the seam you last
  touched, and dispatch every one in that turn's ONE message: a chip session (`start_session`) for
  ongoing or human-judged work, else a headless lane on the pool usage picks (`spawn-lane.sh` without
  `--runtime`, so `lane_pool.py` chooses a Claude account by pace deficit first, then Codex). A node is unblocked when
  its inputs are settled and no other live lane writes its files. A frontier node you leave undispatched
  gets a `Hold:` line in `## AT-WAKE` naming the dependency it waits on (§AT-WAKE); a frontier node with
  neither a dispatch nor a `Hold:` is the defect this rule exists to catch.
- **No Codex fan-out cap:** the provider's quota wall is the only limit (founder ruling 2026-11-04).
  Keep one writer per file set; a lane that would touch another live lane's files waits or stacks on its branch.
- **A blocker blocks only its dependents.** Stack on the unmerged branch (§Autonomous stretches),
  dispatch the next spec lane while the last spec reviews, run research beside implementation, and grill
  open decisions while lanes run.
- **Tickets come from the spec's Ships table.** Create the ship tickets and their `blockedBy` edges
  from the reviewed spec's `## Ships` table, not from memory; ships typed `none` dispatch
  concurrently.
- **Probe wave before build.** File every Unknowns row of the spec review as a read-only, time-boxed
  probe ticket and dispatch all of them in one message: Codex `luna` document lanes through the gate
  first, a `sonnet`/`haiku` lane as the fallback, never `opus`. A review holds at most 3 probes unless
  its report states `probe cap override: <reason>`. At
  standard/critical a build ticket on a probed seam is blocked by its probe; at light the probe is
  advisory. Probe results amend the spec once (a fix-verify re-review), then build dispatches.
- **Not slicing.** Parallelism runs independent pieces side by side; it never splits one change
  into many PRs.

## Autonomous stretches — the un-gated frontier

Before any unattended stretch, compute the set of work reachable **without a human approval**.
The canonical failure: every lane drives to "green + READY", the DAG roots on one human merge
gate, and the night produces polling wakes and zero development.

1. **Stack, don't park.** A lane blocked on an unmerged PR branches its worktree off that PR's
   branch, builds there, and rebases after the merge. Record the edge as a ship -> ship `blocks`
   relation on the tracker (it stacks; it never blocks dispatch). The frontier is `snapshot.frontier`.
2. **Ask for pre-authorization BEFORE the human leaves** (`AskUserQuestion`): present the
   projected merge stack and ask for standing approval per class. A decline is fine; then plan
   around the gate by stacking. Discovering the gate at 2am is the failure.
3. **Deliberate park.** If the frontier is genuinely empty, persist the ready-to-merge stack and
   the exact resume prerequisite, then stop. Never schedule checks of a gate only a human can open.
4. **Refresh the frontier on every event** (`work_state.py snapshot`). A merge, a lane exit, or an operator message re-opens
   the computation; newly un-gated work dispatches at once.

## The advance tick — one unattended wake, many lanes

The sections above define the *parts* of autonomy. This is the order they run in when a
wake fires and nobody is watching. It **composes** those sections; where one of them owns a
rule, this tick invokes it and does not restate or re-derive it.

Run in this order. The first three are gates on whether the tick may act at all — they come
**before any tool call**, because an override that is checked after a survey has already
been violated by the survey.

1. **Terminal stop?** Then zero further tools, zero waits (§Terminal stop override). The
   tick does not begin.
2. **Completion-mode freeze?** Prune scope to the declared build task group first
   (§Completion mode override). No new review or test lane may be dispatched below.
3. **Owned child active?** That is internal work, not an external wait — continue with
   latency-sized event waits inside its lease (§Owned child continuation invariant). Do not
   proceed to step 7 and start something new alongside it.
4. **Survey once**: `work_state.py snapshot --program <slug>`, cache-diffed (§Per-turn state survey).
   One snapshot per wake, never a poll loop.
5. **Classify each lane — artifact and liveness are SEPARATE questions.** Artifact grading
   is §Grading a lane. Liveness is `work_state.py`'s (§2.1 of its spec): a lane is live when its
   recorded pid is alive with its recorded start time, never matched by binary name; a session by
   `program_family.session_live()`. Do not hand-probe with `ps | grep`; both known hand probes failed
   toward the expensive error, and a **0-byte output file is not death** (`--output-format json` writes
   its blob only at exit). Measured 2026-08-04: three live lanes were seconds from being declared dead
   and re-dispatched, which would have raced two writers into one worktree.
6. **Invoke the existing frontier**: `snapshot.frontier` (§Autonomous stretches) is what is
   reachable without a human. Do not reimplement that computation here; a second slightly-different
   copy of it is the defect, not the feature.
7. **Dispatch every independent forcing function on the frontier at once**,
   within the phase and review budget, under the caps in §Parallel by default. A dead lane is salvaged
   before it is replaced — exit 143 with a 0-byte output is SIGTERM, and its
   worktree may hold real uncommitted work; `git -C <worktree> status --porcelain` first.
   The replacement is a **continuation** carrying the last verified fact, never a replay.
8. **External readiness gets ONE armed, recorded event-bound wake and a fresh check when it
   fires** (§No stop without an armed wake) — never a wait held open inside this turn.

### The deploy seam

A build lane **commits and pushes synchronously**; it must never wait on a deploy, a preview
URL, or CI. Shell poll loops are hook-denied and `ScheduleWakeup` fires into a session that
no longer exists. Measured 2026-08-03: a lane whose mission implied the deploy was its to
check spent 105 turns / $6.09, took two denials, opened no PR, and exited 0 promising to
resume. Put the rule in the mission verbatim: *if you find yourself wanting to wait for a
deploy, that is the signal you are done — commit, push, report.*

The manager owns **readiness detection**, not the verifying itself: a sleeping root
verifies nothing, and a wake only triggers an inspection. Confirm the **exact deploy SHA**
is present in the target environment (§Pre-flight verification); only then dispatch and
grade a keyed `verify-release`. If the wake fired early and the SHA is absent, no verifier
runs — retain the keyed wake artifact, re-arm it once at double the delay (max 2700 s) and
record it, and end the bounded task.

**A merged ship's bake is its own map ticket (BAKE_OWED).** In the same turn the snapshot raises
BAKE_OWED for a merged publication (a PR's `mergedAt`, or a push SHA) whose binding is not
`bake: none:<reason>`, run, each step idempotent: (1) adopt an open bake-kind child already blocked by
the ship, else file one with the tracker adapter (`Bake: <ship title>`, blocked by the ship, created
`unstarted`), body from `work_state.py bake-body <ship>`; (2) resolve the ship Done at merge if still
open; (3) `work_state.py bind --ticket <bake>` with a `wake` carrier at the deploy p90 (27 min) for a
PR-deployed repo (for a push-shipped repo the push is the deploy, so step R13 runs at once); (4)
`retire` the ship binding. When the wake fires, the manager confirms the exact deploy SHA in the
target environment; present, it dispatches the bake carrier (`bind --continue`) and retires the wake
carrier; absent, it re-arms one wake at double the delay (max 2700 s). The bake carrier never waits
for, polls or checks a deploy. `bake: none:docs-only` is automatic only under the docs-only rule
(`work_state.py bake-exempt`); any other `none` needs a reason.

**Bake carriers are pre-authorized (founder, 2026-11-03).** At merge the manager starts the bake
carrier without asking: a headless sonnet/medium lane (`spawn-lane.sh --runtime claude --model sonnet`), which needs no click; a
`start_session` chip only on an operator-present turn when the bake needs an interactive surface
(recorded as a `card` carrier until its session id is bound). Scope: read-only probes plus drives on
the project's test org, no merges, no prod writes, human-gated steps as kits. The verdict is a comment
on the bake ticket citing the deploy SHA, the terminal assertion and its evidence: PASS resolves it
Done; FAIL files a fix ship, whose merge gets its own bake ticket, and the red bake ticket is canceled
naming the new one. In a runtime/money-path carve-out chain (bound `carve_out: true`), ship N's bake
verdict gates ship N+1's MERGE only; the snapshot lists each predecessor's `bake_verdict`.

### Ending at the continuation frontier

Reachable authorized work advances now. Owned children use their declared event-wait lease.
When only an external prerequisite or human decision remains, persist its normalized semantic
fingerprint and resume key, then stop: armed (one event-bound wake for an external
prerequisite) or `Status: GRILLING` (a human decision). §No stop without an armed wake.

**There is no fixed number of idle wakes that means "stalled."** A wake comes from an event (a
lane exit, a notification, an operator message), so wake count measures event traffic, not
progress. Continuous log writes produce the opposite failure: a wedged loop always looks like it
is changing. So bound each lane by its **own lease or checkpoint
deadline**, and judge movement by a **normalized semantic fingerprint**: artifact existence,
branch or remote SHA, terminal ledger status, exact deploy-SHA readiness, process exit and
identity, child result. Raw output bytes and JSONL or log mtimes do not qualify. A wake triggered
by another lane never counts against a live lane still inside its lease; a lane that misses its
own deadline is what escalates or gets interrupted.

Record material transitions in `<slug>.events.jsonl`. An unchanged external check earns at
most one re-arm at double the delay (max 2700 s), and only while the event can still arrive.
There is no default wake cadence.

## Grading a lane

- **Start from the `LANE RESULT` block, then grade the artifact.** A headless lane's completion
  notification ends with it (§Every dispatch has a wake); `rc` and the final lines are the claim, the
  artifact is the evidence.
- **Grade by ARTIFACT, never by the completion envelope.** Before marking a lane done, check the
  objective thing it was asked to produce: commits on the branch, the named file, the row. A green
  `subtype:"success"` over **zero commits** is a dead lane (observed: exit 1 on an API 429 after 66
  turns and $7.24). Exit 143 with a 0-byte output is SIGTERM under machine load: **salvage the dirty
  worktree before re-dispatching.** Name the artifact in the manifest lane entry and in the
  mission, so the check is unambiguous.
- **A lane that ends short of its artifact owes a handoff note**: one line of what remains plus the
  last verified fact, appended to `<slug>.events.jsonl`. Without it the operator re-types the
  original GOAL (observed: one prompt resent byte-identical 5×). A re-dispatch is a
  **continuation**, never a replay.
- **A child session's report is a claim.** Check it against the PR's recorded event in the state file (its Auto-fix `<ci-monitor-event>`, its `pr-merge` result, or the owning child's completion note)
  and its branch before updating a ledger row. No recorded event means `claimed`. Merged is not baked.

- **Customer-workspace work is graded by the operator's artifact.** A monorepo lane is never counted as the
  owner of customer-workspace work, even when it touched the same org; only the operator session's artifact
  closes the item (§Membership and collisions).

## Review convergence

Declare the finite review protocol, lane manifest, and stop condition before dispatching reviewers.

For native Codex collaboration calls, every review activation carries the same machine-readable
protocol block in its `message`. Declare the complete finite manifest up front; a slot is unique
within the protocol and is launched at most once.

```text
[review-protocol:v1]
protocol_id=<stable task-scoped id>
stage=primary|investigator|falsifier|security|closure
artifact_paths=<comma-separated paths relative to cwd>
manifest=primary:<slot>,falsifier:<slot>,closure:<slot>
manifest_slot=<the unique slot launched by this call>
```

List every allowed slot in `manifest`, repeating a stage for multiple slots. Use explicit artifact
files, never a whole-repository fingerprint. `send_message` and `interrupt_agent` stay available
for corrections and stopping work. Legacy unmarked calls are valid but get no protocol-state assessment.

The whole manifest is mode-bounded: `moderate` permits at most **two total activations** (one
primary, one changed-seam closure); `critical` permits at most **five total activations** (up to
two primary, up to two named investigator/falsifier/security slots, one closure). A named skill may
use fewer slots, never more than the mode ceiling. More needs explicit user authorization and a
fresh task.

1. Run one broad primary wave. `moderate` allows one primary reviewer; `critical` allows at most
   two independent primary slots. Each gets a self-contained mission and no history, or the
   smallest evidence slice.
2. Consolidate and deduplicate once. Falsify the material survivors before fixing them; reviewer
   output is evidence, not an instruction to apply every finding verbatim.
3. A named finite skill may use investigator, falsifier, security, or bounded cross-examination
   slots only within the mode ceiling. They are not permission to repeat a completed stage.
4. After fixes, run one narrow closure pass over the changed seams. Then stop. Backlog
   non-blocking or cosmetic residue with the evidence already gathered.

Another broad cycle needs explicit user authorization and a fresh task. Do not interrupt and
restart the same reviewer, or keep sending follow-ups, without a changed diff, artifact, or final
result that justifies the next declared stage.

## Pre-flight verification — before any routing claim

Verify the source of truth; never infer from secondary signals.

1. Mine fresh each turn; a 5-minute-old interpretation is stale.
2. **Branch HEAD vs the state file's last-seen commit** is the authoritative liveness signal. JSONL
   silence, "Exiting." text, and `child_procs` alone never classify a lane RETIRED.
3. Answer "what's left in spec X" from **the spec file**, not a tracker body; tracker bodies decay.
4. The recorded merge event (Auto-fix's `<ci-monitor-event>` or `pr-merge`'s result, recorded with
   `work_state.py pr-event`) is merge truth. Recent main commits are confirmation, not authority. Never re-derive it
   with `gh` (§PR and CI state comes from events).
5. Deferred markers ("now-runnable-post-deploy", "flippable") are **promises**: a lane cannot retire
   while one is an unredeemed skeleton. Staging E2E is not prod E2E; one marker covering both is
   conflation.
6. A subagent reporting "done" with paths under `/tmp` or `/private/tmp` produced a **draft**:
   re-run the final step in the lane's worktree before relaying it.

Stale, contradicted, or absent input → STOP and re-verify. Never state a routing claim from
incomplete data.

## Spawning a headless lane

`~/.claude/scripts/spawn-lane.sh` is the lane verb (a symlink that `wire-skills.sh` keeps pointing
at this skill's `scripts/spawn-lane.sh`). The operator allowlists that path once; a session may not
invoke `--permission-mode bypassPermissions` directly. Each rule below was earned by a real failure:

- An implementation lane with a scriptable check passes `--proof <command> <args...>` last; a proof is targeted evidence and never replaces a bake.
- **Repo lane hook.** `<lane-cwd>/.claude/lane-env.sh` is sourced under the spawner's
  `set -euo pipefail` AFTER the runtime is chosen, with `$RUNTIME` in scope; it may export
  `LANE_MCP_CONFIG` (passed to a Claude lane as `--mcp-config`; ignored, with a stderr line, on a codex
  lane, and never a reason to pick claude). The file must be TRACKED, because a worktree lane sees only tracked files.
- **Never pipe the spawn; detach stdin.** `spawn-lane.sh … | tail` can exit 0 with 0 bytes and zero
  work done. `claude -p --output-format json` ALWAYS emits a final JSON blob, so **empty output plus
  exit 0 proves the lane never ran.**
- **Chunk by lifecycle phase.** Background Bash has a runtime cap; a whole-feature marathon gets
  killed or piles up context. Use one fresh bounded task for each of `define`, `build`, and
  `verify-release`; each resumes from branch artifacts and the proof-obligation ledger.
- **`--worktree` on first spawn only; `--cwd <existing-worktree>` on every continuation.** A second
  `--worktree` collides with the locked one.
- **Verify remotely.** After every lane exit run `git ls-remote --heads origin <branch>`;
  committed-but-unpushed looks successful and is a stall.
- **Verify the substrate BEFORE dispatch.** Before spawning a verify lane against a staging or
  deployed target, confirm that environment carries the SHA: `git -C <env-worktree> rev-parse HEAD`,
  or `git branch --contains <sha>` on the deploy branch. Finding "not deployed yet" inside the lane
  wastes an activation (observed: a verify lane returned "no staging worktree is at `<sha>`" and a
  second lane went to find where staging was). This is the pre-dispatch counterpart of *Verify
  remotely*; the same check on the resume path is `merge-and-retire.md` §Post-merge proof.
- **Only the `verify-release` phase runs the project gate, exactly once.** Define and build lanes
  run targeted checks. A headless verifier runs the gate synchronously within its budget or stops
  with the command artifact; it never backgrounds the gate and waits for a notification.
- **Deletability claims are HYPOTHESES.** Teardown missions say: grep-verify call sites, and "if
  verification shows the code isn't dead, STOP and report; never weaken a test to make deletion pass."
- **Mission content:** goal one-liner · issue ref with acceptance criteria · owned paths and
  DO-NOT-TOUCH · one lifecycle phase · mode and proof-obligation ledger · artifact to grade ·
  `stacked_on:` edge · "NEVER merge to a protected branch, deploy, or touch prod" · "on a 2nd
  identical tool denial, print `BLOCKED_ON_CLASSIFIER` and stop" · "final reply = one JSON status
  object". Fresh `--session-id`; scrub `CLAUDE_SESSION_ID`/`CLAUDE_CODE_ENTRYPOINT` from the child
  env. Keep global hooks in the child.

Interactive lanes (human-driven only) use `../prompts/session-template.md` and
`../prompts/loop-directive.md`. A new interactive lane's prompt stays lean (≤~900 chars): GOAL /
STATE (only facts not in repo law or the ticket) / START HERE (pointers, never pasted bodies) /
mission-specific GUARDRAIL. A resumed unit carries its mined 5-part prompt instead
(`../REFERENCE.md` §Unit-prompt rules).

## Before spawning: conflict map

List which paths each in-flight lane owns and name them DO-NOT-TOUCH in the new mission. Usual
collisions: a shared layout or data component, an observability module, the lockfile (lockfile
churn serializes lanes), per-customer or schema config. Every commit instruction must let the
session-id trailer expand: write the body to a file and run
`git commit -F <file> --trailer "Session-Id: $CLAUDE_SESSION_ID"`. A quoted `<<'EOF'` heredoc ships
the literal placeholder, and an unquoted one also runs any backtick in the body.

## Merge and retire

Use the project's own merge verb and approval rule; a manager never merges without the human's
in-session go-ahead unless project law grants that change class. The retire checklist, keyed
post-merge proof, and PR preconditions are in `merge-and-retire.md`.

## Backlog and models

Backlog lives on the repo's tracker, named in its `AGENTS.md` `## Agent skills` block. For a huge
or foggy multi-session effort run `/wayfinder` FIRST; to break a settled plan into tickets,
`/to-tickets`.

**First-touch architecture.** A map or program that adds a capability resolves a **module
shape** decision before any build ticket: the single owner module of each rule, constant,
enum or contract it touches, the seam, and what gets deleted. Run `/improve-codebase-architecture`
scoped to the touched area (an `Agent` lane) to answer it. Every build lane's mission carries the
build-start owner check and the 3rd-fix trigger from `lifecycle.md` Phase 2.

Who may author what: §Model policy. Per-lane model and effort: `../prompts/model-routing.md`.
Every dispatch names its model and effort on purpose. Spec and implementation lanes are `opus` or
Codex by policy; ad-hoc mechanical delegation (mining, census, verification, grading) defaults to
**sonnet** or haiku, and `opus` there needs a one-line justification; the deep
verify/judge/adversarial bucket is `opus` (the Claude ceiling) or Codex's bounded
`adjudication`/`security` class at high effort. `codex-headroom.sh --route` owns the Codex model
id; never restate it here.

## Session report contract

**Every session says how to proceed, what blocks it, and what it dispatched to find out (founder
2026-11-26).** Every end-of-turn report, a manager's and every child's, ends with four labelled fields:

- **Next** — how to proceed: the one action that comes next and who takes it.
- **Blocked by** — the exact blocker and its owner (a session id, a person, a ticket), or `none`.
- **Research** — every research lane dispatched for an unknown behind a blocker: its id, the
  question, and when and how it reports back (completion notification, `SendMessage`, outfile path).
  An unknown is a research dispatch in the same turn, never a stop and never a question to the human
  (§Open items are grilled, step 1). `none` when nothing is unknown.
- **Run** — ready-to-run commands, each in its own fenced block (no `$` prompt, secrets by reference),
  plus the instructions that complete the current task. A founder step uses the full kit of §Open
  items are grilled.

A manager writes the same four lines into `## AT-WAKE` (§AT-WAKE); a child writes them into its
`child-notes.md` (§Lane runtimes, question 1), so a reader of either file can resume without the
transcript. `role_brief.py --check-report <state file>` prints `{"status", "missing"}` for the
last `## AT-WAKE` block and exits 1 when a WORKING or DONE block lacks one; GRILLING is exempt, since
its report is the grill round. Briefs to children carry this contract
(`prompts/session-template.md`).

## Close-out and skill memory

Close out with ONE summary to the human: shipped (PR and `mergedAt`) and still unproven, then the four
report fields (§Session report contract). Read the private overlay if present, `~/.claude/skills-overlay/sessions-to-chips/LEARNINGS.md`
(adopter-private, never in this public repo). At close-out, route each learning by scope (full
routing: [`docs/skill-memory.md`](../../../../docs/skill-memory.md)): operator-private manager craft
→ that overlay; project facts → the project's `.claude/memory/`; universal craft → note it for
`/improve-harness` to promote here by PR.

## Anti-patterns

- ❌ Writing a spec or code, running installs, or running review panels in the manager, or handing
  a spec or diff to a sonnet/haiku lane. Push them into an opus or Codex lane (§Model policy).
- ❌ Reasoning machine-wide: counting foreign programs' sessions, nudging lanes you did not start or
  adopt, or running without a manifest (unregistered claims manufacture the
  collisions the protocol prevents).
- ❌ Logging into the manifest instead of `.events.jsonl`. The 8 KB cap is the tripwire.
- ❌ Trusting a completion envelope, a lane's local worktree, or a subagent's `/tmp` output as a deliverable.
- ❌ Trusting chat-text signals ("Exiting.", JSONL silence) over branch HEAD when classifying a lane.
- ❌ `send_message` as the last act of an unattended wake, or a wake prompt that re-serializes the
  state instead of pointing at it.
- ❌ Re-arming a wake to re-check work another session owns, instead of messaging that session.
- ❌ Polling wakes against a human-only gate, or a lane parking on "waiting for PR #N" when it could
  stack on #N and build now.
- ❌ Starting a child session from an automated turn and calling the work autonomous. It lands as a
  card that needs a human click; unattended work goes to a headless lane.
- ❌ Piping a lane spawn, or one monolithic spec→implement lane that the runtime cap kills.
- ❌ Blind-retrying through a safety-classifier or model-outage window. The 2nd identical denial ends the lane.
- ❌ Opening a PR, or retiring a lane, while proof obligations are non-terminal or lack an owned
  deferral (`merge-and-retire.md`).
- ❌ Turning a moderate proof ledger into exhaustive test enumeration or an autonomous deploy/poll loop.
- ❌ Running a long test, build, or gate process in the context-heavy root, or spawning one
  procedural child per command. Batch one pass; keep judgment in the root.
