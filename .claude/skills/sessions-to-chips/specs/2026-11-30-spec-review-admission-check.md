# Overseer admission, phase 2 (narrow): the spec-review admission check

Founder ruling, 2026-11-29: phase 2 is authorized in one narrow scope, an admission check inside the
`spec-review` skill. Dispatch hooks, a gate on builds, and phases 3 to 4 are not authorized.

Phase 1 (`2026-11-29-overseer-admission.md`) built the ledger, the verbs, the week file and the page. It is
advisory: nothing makes a session ask, so a session can spend a full multi-lane review on work the Overseer
would park. Spec reviews are the largest single spend. **After this change, no spec-review lane runs until the
admission ledger holds a verdict that admits the review, a standing ruling, or a recorded founder override.**

## What exists, and what is missing

| Need | What exists | Gap |
|------|-------------|-----|
| A verdict per review | `admit.py request` and the four Overseer verbs; derived state in `admit_schema.state` | No verb answers "may this review run, and under what ceiling?" in one read. `request` always writes a row, so calling it after a verdict opens a new pending id |
| A point before the first lane | `run_dir.py plan` spends nothing; `stage.py why-gate` is the first gate that dispatches a lane (one Opus why lane); `stage.py prepare` starts the miners | Nothing reads the ledger. A re-review (`prepare --prior`) skips `why-gate` entirely (`cmd_prepare`: `and not a.prior`) |
| A ceiling the review obeys | `ceiling.review_tier` and `ceiling.lanes_max` exist in the row schema | No reader applies them. `plan_lanes` enforces the floors but knows nothing of a ceiling |
| Trust in a verdict | `admit.decide` needs `--program overseer` | No caller check. The doorbell message prints the exact `admit` command, so the requesting session can run it on its own id, by mistake or on purpose |

## Design

### 1. Module shape: one owner per rule

| Rule | Owner | Notes |
|------|-------|-------|
| What the ledger says about one (ticket, kind): the id, its derived state, the decision row and its trust, the ceiling | `admit.gate_view` in `sessions-to-chips/scripts/admit.py`, CLI `admit.py gate` (new, read-only) | The only reader of the ledger outside `admit.py`'s own verbs. Writes nothing |
| What a review does with that answer: proceed, stop, file, bypass, override; the receipt | `stage.admission_gate` in `spec-review/scripts/stage.py` (new) | Called by `cmd_why_gate` (non-check form) and by `cmd_prepare`. It is idempotent and rereads the ledger on every call |
| Clamping a resolved plan to a ceiling without crossing a floor | `run_dir.apply_ceiling` in `spec-review/scripts/run_dir.py` (new) | Reuses `plan_lanes`, `tier_rule_errors` and `path_floor_errors`; no floor rule is copied |
| Self-decision refusal | `admit.decide` | One added check, §6 |

**The process boundary.** `stage.py` never imports `admit.py`. It runs `python3 <admit.py> gate|request|ruling
--json` as a subprocess and reads one JSON object. The path is `$SPEC_REVIEW_ADMIT_PY`, else the sibling skill
`<spec-review dir>/../sessions-to-chips/scripts/admit.py`. A JSON contract over a subprocess is the narrowest
coupling the repo contract allows; see Founder decisions owed, item 1.

### 2. Where the check runs

The check runs at the top of `stage.py why-gate` (the non-`--check` form), after `run_dir.py plan` has written
`plan.json` and before the why prompt is written. The plan spends no lane, and the why lane is the first spend,
so no lane runs before a verdict. The check runs before the hotfix and `--docs-only` skip decisions, so a skipped
why gate still passes admission.

`stage.py prepare` calls `admission_gate` again, to catch a skipped `why-gate` and a `--prior` re-review, which
never runs it. A stop exits 1 with `hardStop: true`, `hardStopReasons: ["admission"]`. Every later gate already
refuses without a `prepare` state, so no third call site is needed.

### 3. The admission key

A review's key is `(ticket, kind "review")`. The ticket comes from one place: a new `admission` block in
`<runDir>/inputs/frame.json`, the file Step 1 already writes.

```json
"admission": { "ticket": "<id or empty>", "track": "<line|core|none>", "program": "<slug or empty>",
               "why_now": "<one line>", "smallest_cut": "<one line>" }
```

`why-gate --ticket` is deleted; the why prompt reads `admission.ticket` from the frame. One source, no drift. A
missing block or a missing key refuses with `frame.admission.<key> is required`. The requester is `program` when
set, else `$CLAUDE_SESSION_ID`.

**No ticket.** The ticket string becomes `spec:<spec path relative to --root>`. That is a valid free string in
the row schema, so the review files and waits like any other. Omitting a ticket cannot dodge a park on the real
ticket: the new key has no verdict, so it waits for the Overseer.

**Which id answers.** `gate_view` reads the ledger once and resolves, first match wins:

1. The latest-opened id with kind `review` for the ticket, if its state is not `withdrawn`.
2. Otherwise, the latest founder `ruling` on the ticket whose subject kind is `review` or `census`. This is the
   **standing ruling**. The census rows ruled whole items, so they cover the item's review. A ruling of kind
   `spec` or `build` does not cover a review.
3. Otherwise, nothing: state `none`.

An Overseer verdict on a `spec` or `build` id never admits a review. The review is its own spend.

### 4. What the gate does in each state

`gate_view` returns `{source, ledger_rows, bad_rows, id, state, verdict, decided_by, decision_session, trusted,
ceiling, changes, reason, revisit_when, deadline, ruling_cmd}`. `admission_gate` acts on it:

| State | Gate does | Prints |
|-------|-----------|--------|
| `admitted` (trusted) | Proceeds. If the admit carries a ceiling, applies it as for `amended` | `admission: <id> admitted by overseer` and the ceiling result |
| `amended` (trusted) | Applies the ceiling (§5), then proceeds | The `changes` text verbatim, with `apply these to the spec before the review lanes run`; the tier and lane count before and after |
| `ruled: admit` or `ruled: amend` (standing ruling) | Same as admitted or amended. No new request | `admission: <id> standing ruling (<rank>)` and the founder's quote |
| `parked`, `killed`, `ruled: park`, `ruled: kill` | Stops | The reason, the `revisit_when` for a park, and the appeal command (`admit.py appeal --id <id> --text "…"`), which moves it to the founder |
| `none`, or a `withdrawn` id | Files `admit.py request --kind review` (§4a), then stops as `pending` | The doorbell payload or `ledger-only: <why>`, and the deadline |
| `pending` | Stops. It never files a second request: `request` from the same requester re-prints the payload and writes nothing | The payload again, the deadline, and `rerun stage.py why-gate when the verdict arrives` |
| `timed-out` | Stops. A timeout never admits | `timed out at <deadline>: the founder holds it (Needs you on the index)`, then the exact override line: `stage.py why-gate --run <run> --admission-override "<the founder's words>"` |
| `appealed` | Stops | `appealed: the founder holds it`, then the same override line |
| a decision with `trusted: false` (§6) | Treated as `pending`: stops | `untrusted decision <ts>: written by a requester session; waiting for the Overseer` |

**4a. The filed request.** `--ticket` and `--track` come from the frame. `--what` is `spec review: <the spec's H1>`,
cut to 200 characters. `--why-now` and `--smallest-cut` come from the frame. `--est-lanes` is the plan's
`planned`, the same unit as `budget.maxLanes`. `--program` is passed when set. The gate files only in state
`none`. On an answered id it never calls `request`, because `request` opens a new id once the old one is answered.

The pending stop is real: the main loop sends the payload from a non-final message and ends the run, then
reruns `why-gate` when the verdict arrives.

### 5. Applying a ceiling: `run_dir.apply_ceiling(run, ceiling)`

A ceiling only lowers. A `review_tier` above the plan's tier, or a `lanes_max` above its count, changes nothing.

1. **Floor tier.** `standard` when any gate fired. `critical` when the frame's spec paths hit a `pathFloors`
   class with no waiver, which is `path_floor_errors` run at `standard`. Otherwise `light`. Hotfix is outside
   the ladder and never clamped.
2. **Tier.** The new tier is `max(floor, min(plan tier, ceiling.review_tier))`. When it is lower than the plan
   tier, `plan_lanes` runs again with that tier and the frame's gates and `lanePlan`. Any `add` that the lower
   tier refuses (a Fable add below critical) is dropped, with the reason recorded.
3. **Lanes.** If the plan still runs more than `lanes_max` lanes, droppable lanes are removed in a fixed order:
   `lanePlan.add` lanes in reverse order, then default-set lanes in reverse manifest order. A lane is never
   removed when it is a floor lane, its gate fired, `keepFrom` holds it at the tier, or it is `codex-frontier`.
   When the protected lanes alone exceed `lanes_max`, they all run.
4. **`legal_lane: true`** adds `legal-auditor` where the repo allows it. `false` never drops a fired legal gate.
   `cut` and `note` are printed, never applied by code.
5. **Record.** The original plan is kept as `plan.pre-ceiling.json`. The new `plan.json` carries
   `ceiling: {from_id, tier_before, tier_after, lanes_before, lanes_after, floor_reason, dropped}`.
   `floor_reason` names the gate or path class whenever the floor beat the ceiling.

### 6. Trusting a verdict: the caller check

Included, for one concrete mistake path. The request doorbell ends with the exact `admit.py admit --program
overseer --id <id>` command, and the gate prints that payload into the requesting session's own context. One
mistaken step, and the session admits its own review. Once a verdict gates spend, that row unlocks real spend.

The check has two sides and needs no new designation.

- **Writer.** `admit.decide` refuses `refused: a requester of <id> cannot decide it` when the caller session is
  empty or equals the `session` of any `request` row on the id.
- **Reader.** `gate_view` marks a decision `trusted: false` when its `session` is empty or a requester's.
  Rows written before this change can carry that shape, so the reader check stays.

The founder-approved Overseer designation (phase 1 §2, review F-3) is not built: claiming the `overseer` role
through role load is deliberate and visible (`claim_owner` rewrites the manifest). No mistake path needs it.

Rulings are not session-checked: `--quote` needs the founder's verbatim words, so a false one is a deliberate
lie, shown on the page.

### 7. Fail-open or fail-closed

| Case | Mode | Observable |
|------|------|-----------|
| No `admit.py` at the resolved path (keel used without `sessions-to-chips`) | Open | Receipt `decision: skipped`, `why: no admission layer at <path>`; `prepare` notes print it |
| `admit.py` present, and neither `overseer.json` nor `admissions.jsonl` exists in the programs dir (a machine with no Overseer) | Open | Receipt `decision: skipped`, `why: no Overseer program on this machine` |
| `overseer.json` exists but the ledger is missing | Closed | `refused: ledger missing while the overseer program exists`. The gate never creates the ledger |
| Ledger unreadable (a source error) | Closed | `refused: ledger unreadable: <why>` |
| Ledger not migrated | Closed | `refused: ledger not migrated: run admit.py migrate-seed --apply` |
| No Overseer session present | Closed | The request goes `ledger-only`; the gate stops as `pending` and the Overseer decides at its next role load |
| The deadline passes with no verdict | Closed | State `timed-out`: the founder's (§4) |
| The subprocess fails, or its output is not one JSON object | Closed | `refused: admit.py gate failed: <exit code> <first stderr line>` |

**The receipt.** Every call writes `<runDir>/inputs/admission.json`, on pass, stop, skip or refusal alike:
`{checked_at, admit_py, programs_dir, ledger_rows, bad_rows, source_error, key: {ticket, kind}, id, state,
decided_by, decision_session, trusted, ceiling, ceiling_result, decision, why}`. `decision` is one of `proceed`,
`stop`, `skipped`, `bypass`, `override` or `refused`. A pass and a fail-open are different values, so nobody can
mistake a skip for an admit. `prepare` adds `admission: <decision> <id> <state>` to its notes. The run dir is
archived by `report-check` as before, so the receipt survives the session.

### 8. The founder override

There is one flag, `stage.py why-gate --admission-override "<the founder's words>"`. The flag needs a value and
refuses an empty one. It writes one ledger row through `admit.py ruling --verdict admit --quote "<words>"
--reason "spec-review override"`, using `--id <id>` when an id exists and `--new --ticket … --track … --kind
review` when none does. The ruling carries no ceiling, so the founder's admit replaces any amend. The receipt
records `decision: override` with the new row's id. The override is refused as `override not needed` when the
gate would proceed anyway, so it adds no noise. `prepare` has no override flag. It reads the ruling the override
wrote.

### 9. Hotfix

Tier `hotfix` bypasses the wait (prod down, minutes matter) and is never silent. In state `none` the gate files
the normal `request`, with `--what "hotfix spec review: <H1>"`, and proceeds. In any other state it proceeds,
except on `killed` or `ruled: kill`, which stop it. The receipt says `decision: bypass`. The request sits in the
Overseer's queue for an after-the-fact verdict, and the page shows it. Hotfix runs at most 5 lanes and 3M tokens
(`lanes.json`), which bounds what a false hotfix costs.

### 10. The rule-based fast path

Left out. The gate works without it: the 65 census rulings answer every planned item as standing rulings (§3).
Only work that is new since the census waits for the Overseer, which is the point.

## What is deleted or replaced

| File | Old wording or code | Becomes |
|------|---------------------|---------|
| `references/role.md` card line and `## Changes` | "Before a new spec, spec review or build, run `admit.py request` … In phase 1 the reply is advisory and nothing refuses" | "Before a new spec or build, run `admit.py request` (advisory). A spec review files its own request at its gate and does not run without a verdict." Plus a new `## Changes` line |
| `references/manager-contract.md` | Heading `## Admissions (advisory)`; "Nothing here gates anything: the only refusals are `admit.py`'s own writer rules"; "A manager runs `request` before a new spec, spec review or build" | Heading `## Admissions`. One enforcement bullet: the spec-review gate, its states and its override. "spec review" leaves the manual-request sentence |
| `references/overseer.md` | "Phase 1 is advisory. … nothing refuses work that has none" | "A review verdict gates the review's spend; every other verdict is advisory." New duty: decide review requests first, because a session is waiting on each |
| `scripts/admit.py` docstring; the `admissions_block` header | "advisory in phase 1, nothing here gates anything"; `Admissions (advisory: phase 1 gates nothing)` | "spec reviews are gated by spec-review's admission check; everything else is advisory"; `Admissions (spec reviews gated; the rest advisory)` |
| `spec-review/scripts/stage.py` | `why-gate --ticket` and its `Linear ticket:` contract line | Deleted; the contract line reads `frame.admission.ticket` |
| `spec-review/SKILL.md` Step 1 and Step 1b | The frame keys; `--ticket <CYN-n>` | The frame gains `admission`; Step 1b says the gate checks admission first and names the override flag |
| `spec-review/reference.md` | (none) | `## Admission check`: the states table, the fail modes and the receipt, with a pointer to this spec |
| `specs/2026-11-29-overseer-admission.md` §Later phases | "Phase 2: the rule-based fast path … and the spec-review gate. `prepare` refuses an unadmitted spec" | "Phase 2 (narrow, 2026-11-29): the spec-review admission check, `2026-11-30-spec-review-admission-check.md`. The fast path is not built" |

## Files

```yaml
expected_files:
  - .claude/skills/sessions-to-chips/scripts/admit.py              # gate_view, `gate` verb, decide self-check
  - .claude/skills/sessions-to-chips/scripts/test_admit.py
  - .claude/skills/sessions-to-chips/scripts/test_role_brief.py    # pins the block header (test_role_brief.py:224)
  - .claude/skills/sessions-to-chips/references/role.md
  - .claude/skills/sessions-to-chips/references/manager-contract.md
  - .claude/skills/sessions-to-chips/references/overseer.md
  - .claude/skills/sessions-to-chips/specs/2026-11-29-overseer-admission.md
  - .claude/skills/spec-review/scripts/stage.py                    # admission_gate, override flag, --ticket gone
  - .claude/skills/spec-review/scripts/run_dir.py                  # apply_ceiling
  - .claude/skills/spec-review/scripts/test_admission_gate.py      # new
  - .claude/skills/spec-review/scripts/test_run_dir.py
  - .claude/skills/spec-review/scripts/test_stage.py               # why-gate without --ticket
  - .claude/skills/spec-review/SKILL.md
  - .claude/skills/spec-review/reference.md
```

## Tests

Stdlib `unittest` only. Temp programs dirs via `WORK_STATE_PROGRAMS`, temp run dirs, and the real `admit.py`
through `SPEC_REVIEW_ADMIT_PY`. Nothing touches the live programs dir.

`test_admit.py` gains `test_23_gate_view_resolves_review_id_then_standing_ruling_then_none`,
`test_24_gate_view_ignores_spec_and_build_verdicts_for_a_review`,
`test_25_gate_view_marks_a_requester_written_decision_untrusted`,
`test_26_decide_refuses_a_requester_session_and_an_empty_session` and
`test_27_gate_verb_writes_nothing_and_reports_source_errors`.

`test_admission_gate.py` (new):

1. `test_1_no_lane_prompt_written_before_an_admitting_verdict` (pending leaves no `prompts/why-gate.md`).
2. `test_2_none_files_one_request_and_a_rerun_files_nothing`.
3. `test_3_admitted_proceeds_and_writes_a_proceed_receipt`.
4. `test_4_amended_clamps_tier_and_lanes_and_prints_changes`.
5. `test_5_parked_and_killed_stop_with_reason_revisit_and_appeal_command`.
6. `test_6_timed_out_and_appealed_stop_and_print_the_override_line`.
7. `test_7_census_ruling_admits_without_a_new_request`.
8. `test_8_override_writes_one_ruling_row_and_refuses_when_not_needed`.
9. `test_9_hotfix_files_and_proceeds_but_stops_on_kill`.
10. `test_10_prepare_with_prior_runs_the_check`.
11. `test_11_fail_open_without_admit_py_or_overseer_and_receipt_says_skipped`.
12. `test_12_fail_closed_on_missing_unreadable_unmigrated_ledger_and_bad_subprocess_output`.
13. `test_13_no_ticket_keys_on_the_spec_path`.
14. `test_14_untrusted_admit_is_treated_as_pending`.

`test_run_dir.py` gains `test_apply_ceiling_never_lowers_below_a_fired_gate_floor`,
`test_apply_ceiling_never_lowers_below_an_unwaived_path_floor`,
`test_apply_ceiling_lanes_max_keeps_floor_gate_keepfrom_and_frontier_lanes` and
`test_apply_ceiling_never_raises_and_keeps_plan_pre_ceiling`.

All existing tests pass, with `test_stage.py` updated for the deleted `--ticket` flag and `test_role_brief.py`
for the new header.

## Acceptance

| Deliverable | Proof |
|-------------|-------|
| Code and tests | `python3 -m unittest discover` green in `sessions-to-chips/scripts/` and in `spec-review/scripts/` |
| **Live proof** | Run through the installed skill path after the merge and pull. A real session runs `spec-review` on a new spec whose ticket has no census row. `why-gate` stops with a filed request, and its receipt says `stop`, with no `prompts/why-gate.md` in the run dir. The session sends the payload. The live `[Manager] Overseer` session sees the id in its queue and runs `admit.py amend` with `--review-tier light --lanes-max 3` on a spec that frames `standard`, with no gate fired. The requester reruns `why-gate`: the receipt says `proceed`, and `plan.json` shows tier `light`, three lanes and `plan.pre-ceiling.json` beside it. The review completes, and the report's lane plan matches. The ticket records both session ids, the skill dir and commit SHA, the admission id with its rows, both message receipts, both receipts and both plan files. A run from the worktree is a rehearsal and is labelled so |
| Self-admit refused | In the same proof, the requesting session runs the printed `admit` command on its own id and gets `refused: a requester of <id> cannot decide it` |

## Non-goals

Not authorized, and not specified here:
- Any PreToolUse or dispatch hook, and any gate on Agent, Workflow, headless-lane or Codex dispatch.
- Any gate on builds, specs, implementation lanes or new sessions. Their requests stay advisory.
- Phase 3 (the lane, Workflow and session gates) and phase 4 (usage readers, per-ticket actuals, token budgets).
- The rule-based fast path, exempt classes and lane accounting against week budgets.
- The founder-approved Overseer designation and its Stop-guard idle state.

## Ships

| Ship | Scope items | Files and contracts | blockedBy | Dependency |
|------|-------------|---------------------|-----------|------------|
| 1 | `admit.py gate` and the self-decision check; `stage.admission_gate`, the override and the receipt; `run_dir.apply_ceiling`; the wording replacements | Everything in §Files; the `gate` JSON contract (§4) and the frame's `admission` block (§3) | none | none |

One commit series in keel; the `gate` verb and its caller land together. It bakes through the live proof
before any later phase is specified.

## Spec-review tier

Standard. It is a behavior-bearing harness change, local files only, with no access, money, tenancy or personal
data. This spec is itself reviewed before the gate exists, so its review runs ungated.

## Decisions taken

- The check sits in `why-gate` (the first spend) and repeats in `prepare`; a ticket-less spec keys on `spec:<path>`.
- Census rulings of kind `census` or `review` admit a review as standing rulings; spec and build verdicts do not.
- A ceiling only lowers, the floor beats it (always recorded), and `lanes_max` counts review lanes only.
- The override is a founder `ruling` row, and the caller check is a requester-session exclusion: no new schema.
- The gate never creates the ledger, and `why-gate --ticket` gives way to `frame.admission.ticket`.

## Founder decisions owed

1. **May `spec-review` call `sessions-to-chips/scripts/admit.py` across skills?** Recommended: yes, as a
   subprocess with a JSON contract that fails open when `admit.py` is absent, and named as the one exception to
   the "no cross-skill runtime coupling" contract in both SKILL.md files. The alternative is a second ledger
   reader inside spec-review, which is a second owner of the derived-state rule.
2. **On a machine with no Overseer program, does a review fail open?** Recommended: yes, with the receipt saying
   `skipped`. Keel is public, and failing closed would block every outside user.
3. **Does hotfix bypass the wait?** Recommended: yes. It files the request, proceeds, and stops only on a kill.
   The alternative makes a prod-down review wait up to the answer window, which is 24 h by default.
