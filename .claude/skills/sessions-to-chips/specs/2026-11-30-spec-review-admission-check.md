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
| What the ledger says about one (ticket, kind), and filing or joining the request when it says nothing | `admit.gate_view` in `sessions-to-chips/scripts/admit.py`, CLI `admit.py gate` (new) | One operation under the ledger lock: read, then file or join only when no answer exists. With an answer it writes nothing |
| What a review does with that answer: proceed, stop, file, override; the receipt | `stage.admission_gate` in `spec-review/scripts/stage.py` (new) | Called by `cmd_why_gate` (non-check form) and by `cmd_prepare`. It is idempotent and rereads the ledger on every call |
| Clamping a resolved plan to a ceiling without crossing a floor | `run_dir.apply_ceiling` in `spec-review/scripts/run_dir.py` (new) | Reuses `plan_lanes`, `tier_rule_errors` and `path_floor_errors` on the resolved manifest; no floor rule is copied |
| Self-decision refusal | `admit.decide` | One added check, §6 |

**The process boundary.** `stage.py` never imports `admit.py`. It runs `python3 <admit.py> gate|ruling --json` as a
subprocess and reads one JSON object from stdout on every exit code: a writer refusal arrives as `{"ok": false}`
with exit 1, and it is an answer, not a crash. The path is `$SPEC_REVIEW_ADMIT_PY`, else the sibling skill
`<spec-review dir>/../sessions-to-chips/scripts/admit.py`. A JSON contract over a subprocess is the narrowest
coupling the repo contract allows; see Founder rulings, item 1.

### 2. Where the check runs

The check runs at the top of `stage.py why-gate` (the non-`--check` form), after `run_dir.py plan` has written
`plan.json` and before the why prompt is written. The plan spends no lane, and the why lane is the first spend,
so no lane runs before a verdict. The check runs before the hotfix and `--docs-only` skip decisions, so a skipped
why gate still passes admission.

`stage.py prepare` calls `admission_gate` again, to catch a skipped `why-gate` and a `--prior` re-review, which
never runs it. A stop exits 1 with `hardStop: true`, `hardStopReasons: ["admission"]`.

**A stop is final for the run's later stages.** A stop writes `admission: stopped` into `state.json` and removes
`prompts/why-gate.md`. `why-gate --check` and `finish-prepare` refuse while the state says stopped, and
`finish-prepare` also refuses a run dir with no successful `prepare` in `state.json` (today it falls back to the
planned labels). A later check that proceeds clears the mark. The guarantee covers the skill's own flow: a
session that hand-launches lanes outside `stage.py` is out of scope, as it is for every other gate.

### 3. The admission key

A review's key is `(ticket, kind "review")`. The ticket comes from `why-gate --ticket`, the flag that exists
today. `why-gate` gains one optional flag, `--track <line|core|none>` (default `none`), used only when a request
is filed. The gate writes the key into its receipt (§7). `prepare` reads the key from that receipt; it gains
`--ticket` and `--track` for the one case with no receipt, a `--prior` re-review. The requester is
`$CLAUDE_SESSION_ID`, else `--sid` (`why-gate` gains the flag `prepare` already has; a Codex session passes its
rollout id). With neither, the gate stops with `refused: no requester identity`.

**No ticket.** With `--ticket` absent or empty, the ticket string becomes `spec:<spec path relative to --root>`. That is a valid free string in
the row schema, so the review files and waits like any other. Omitting a ticket cannot dodge a park on the real
ticket: the new key has no verdict, so it waits for the Overseer.

**Which id answers.** `gate_view` reads the ledger once and resolves, first match wins:

1. Among the ticket's `spec` and `review` ids whose state is not `withdrawn`, the first of:
   - the most recently ruled id across `review` ids and `spec` ids whose `what` has the word "review",
     ordered by the timestamp of each id's last decision, with the latest-opened id winning a timestamp tie.
     If that decision is unexpired, the latest-opened `review` id answers when it is pending or timed out
     and opened strictly after the decision;
   - the latest-opened `spec` id whose `what` has the word "review";
   - the admitted `spec` id with the largest `lanes_max` (no `lanes_max` counts as largest), so a small
     spec-writing row never cuts the wave;
   - otherwise the latest-opened `review` id, else the latest-opened `spec` id.

   The gate joins the open id it selected. A standalone request uses the same order among open ids.
2. Otherwise, the latest founder `ruling` on the ticket whose subject kind is `spec`, `review` or `census`. This is
   the **standing ruling**. The census rows ruled whole items, so they cover the item's review.
3. Otherwise, nothing: state `none`.

`spec` and `review` are one subject (founder, 2026-12-02): managers file a spec review under either, so
`admit_schema.kinds_for` is the one rule for the gate's lookup, for joining an open request and for the pool's
review checks. A `build`, `burn` or `fix` verdict never admits a review.

**What one admit covers.** An admitting verdict covers the review of that ticket and its re-reviews (`--prior`)
until a later decision or open review takes precedence, or its `ceiling.expires` date passes. When the winning
verdict has expired, the gate applies rule 1 to the pending and timed-out ids. Without one, it reads `none` and
files a fresh request. The receipt names the run dir, so two runs under one admit are visible.

**Existing authorizations.** A review the Overseer already authorized on a `spec` id can satisfy the gate
under rule 1, including for a re-review with a newer decision.

### 4. What the gate does in each state

`gate_view` returns `{source, ledger_rows, bad_rows, id, state, verdict, decided_by, ceiling, changes, reason,
revisit_when, deadline, ruling_cmd}`. `admission_gate` acts on it:

| State | Gate does | Prints |
|-------|-----------|--------|
| `admitted` | Proceeds. If the admit carries a ceiling, applies it as for `amended` | `admission: <id> admitted by overseer` and the ceiling result |
| `amended` | Applies the ceiling (§5), then proceeds | The `changes` text verbatim, with `apply these to the spec before the review lanes run`; the tier and lane count before and after |
| `ruled: admit` or `ruled: amend` (standing ruling) | Same as admitted or amended. No new request | `admission: <id> standing ruling (<rank>)` and the founder's quote |
| `parked`, `killed` (an Overseer verdict on a review id) | Stops | The reason, the `revisit_when` for a park, and the appeal command (`admit.py appeal --id <id> --text "…"`) when the caller is a requester of the id; otherwise the override line |
| `ruled: park`, `ruled: kill` (a standing ruling) | Stops | The reason, the `revisit_when`, and the override line. Never `appeal`: a ruled id has no requester and is not appealable |
| `none` | `gate` files the request (§4a) in the same locked operation, then the review stops as `pending` | The doorbell payload or `ledger-only: <why>`, the deadline, and who acts next: the Overseer at its next role load, then the founder at the deadline |
| `pending` | Stops. A caller that is not yet a requester of the id is joined to it in the same locked operation, so it gets the verdict and can appeal. A caller already on the id writes nothing | The payload again, the deadline, and the full rerun command with every flag of this call |
| `timed-out` | Stops. A timeout never admits. A new caller is joined as for `pending` | `timed out at <deadline>: the founder holds it (Needs you on the index)`, then the exact override line: `stage.py why-gate --run <run> --admission-override "<the founder's words>"` |
| `appealed` | Stops | `appealed: the founder holds it`, then the same override line |

**4a. The filed request.** `--ticket` and `--track` come from the flags. `--what` is `spec review: <the spec's H1>`,
cut to 200 characters. `--why-now` is the `Trigger:` line of `<runDir>/inputs/context.md`, cut to 200 characters;
the skill now writes that file in Step 1, before the why gate. With no Trigger line it is `spec review of <spec
path>`. `--smallest-cut` is `spec review at tier <tier>, <planned> lanes`. `--est-lanes` is the plan's
`planned`, the same unit as `budget.maxLanes`.

`stage.py` never calls `admit.py request`. Reading the answer and filing are one `gate` call under the ledger
lock, so a verdict that lands between the two cannot leave a second pending id, and an answered id is never
re-requested.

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
   A `lanePlan.drop` that the lower tier does not allow is ignored, also with a recorded reason. The pass keeps
   each lane's `floor` and `keepFrom` from the resolved manifest, and recomputes the spec's paths from the spec
   file, so a path floor cannot pass on a stale plan.
3. **Lanes.** If the plan still runs more than `lanes_max` lanes, droppable lanes are removed in a fixed order:
   `lanePlan.add` lanes in reverse order, then default-set lanes in reverse manifest order. A lane is never
   removed when it is a floor lane, its gate fired, `keepFrom` holds it at the tier, or it is `codex-frontier`.
   When the protected lanes alone exceed `lanes_max` (including `lanes_max: 0`), they all run.
4. **Applied keys (amended 2026-12-08).** `review_tier` and `lanes_max` lower the plan. `legal_lane: true`
   adds `legal-auditor` and protects it from the cut, and at `critical` the cut also keeps `codex-adversarial`.
   `falsifiers_max` caps the falsifier batches; at 0 every unit in scope is reported `UNFALSIFIED`. The last two keys
   apply to `hotfix` too. A `--prior` re-review never carries the required lanes forward (`ceiling.required`).
   The rest of the ceiling is printed verbatim.
5. **Record.** The first call saves the original plan as `plan.pre-ceiling.json` and no later call overwrites
   it. Every call starts from that file, so clamps never compound, and a verdict with no ceiling (an override)
   restores it. `prepare` uses the plan this call returns. The new `plan.json` carries
   `ceiling: {from_id, tier_before, tier_after, lanes_before, lanes_after, floor_reason, dropped}`.
   `floor_reason` names the gate or path class whenever the floor beat the ceiling.

### 6. The self-admit refusal

One check, on the writer only (founder ruling 3, below). The request doorbell ends with the exact `admit.py
admit --program overseer --id <id>` command, and the gate prints that payload into the requesting session's own
context. One mistaken step, and the session admits its own review. Once a verdict gates spend, that row unlocks
real spend.

`admit.decide` refuses `refused: a requester of <id> cannot decide it` when the caller session is empty or equals
the `session` of any `request` row on the id. The reader does not judge who wrote a row: `gate_view` carries no
trust field. This is a mistake guard, not a forgery defense. The Overseer's own specs follow from it: the
Overseer cannot decide a request it filed, so its review waits for the founder.

The founder-approved Overseer designation (phase 1 §2, review F-3) is not built. Rulings are not session-checked:
`--quote` needs the founder's verbatim words.

### 7. Fail-open or fail-closed

| Case | Mode | Observable |
|------|------|-----------|
| No `admit.py` at the resolved path (keel used without `sessions-to-chips`) | Open | Receipt `decision: skipped`, `why: no admission layer at <path>`; `prepare` notes print it |
| `admit.py` present, and neither `overseer.json` nor `admissions.jsonl` exists in the programs dir (a machine with no Overseer) | Open | Receipt `decision: skipped`, `why: no Overseer program on this machine` |
| `overseer.json` exists but the ledger is missing | Closed | `refused: ledger missing while the overseer program exists`. The gate never creates the ledger. `gate_view` checks that the file exists itself: the shared reader returns the same empty list for a missing file and an empty one |
| The ledger is readable and empty | Closed | State `none`: the gate files the request |
| The ledger has rows that do not parse | Closed | `refused: <n> malformed ledger rows`. The page and the queue keep their tolerant reader |
| Ledger unreadable (a source error) | Closed | `refused: ledger unreadable: <why>` |
| Ledger not migrated | Closed | `refused: ledger not migrated: run admit.py migrate-seed --apply` |
| No Overseer session present | Closed | The request goes `ledger-only`; the gate stops as `pending` and the Overseer decides at its next role load |
| The deadline passes with no verdict | Closed | State `timed-out`: the founder's (§4) |
| The subprocess prints no JSON object on stdout | Closed | `refused: admit.py gate failed: <exit code> <first stderr line>` |

No refusal writes a ledger row.

**The receipt.** Every call appends one row to `<runDir>/inputs/admission.jsonl`, on pass, stop, skip or refusal
alike, so a later check never erases an earlier stop or override:
`{checked_at, checkpoint, run_dir, admit_py, programs_dir, ledger_rows, bad_rows, source_error, key: {ticket,
kind, track}, requester, id, state, decided_by, decision_ts, spec_sha, ceiling, ceiling_result, decision, why}`.
The latest row is the current answer. When `prepare` finds a different `decision_ts` than the why gate did, it
prints the new verdict's `changes` again. `decision` is one of `proceed`, `stop`, `skipped`,
`override` or `refused`. A pass and a fail-open are different values, so nobody can
mistake a skip for an admit. `prepare` adds `admission: <decision> <id> <state>` to its notes. A completed run
is archived by `report-check` as before. A stopped run is not archived: its durable record is the ledger, which
holds the request row and any ruling.

### 8. The founder override

There is one flag, `stage.py why-gate --admission-override "<the founder's words>"`. The flag needs a value and
refuses an empty one. It writes one ledger row through `admit.py ruling --verdict admit --quote "<words>"
--reason "spec-review override"`. It uses `--id <id>` only when the answering id is a review id that is not
withdrawn. In every other case (no id, a withdrawn id, a standing census ruling) it uses `--new --ticket …
--track … --kind review`, with the census id named in the reason, so the census item keeps its own verdict, rank
and revisit condition. The ruling carries no ceiling, so the founder's admit replaces any amend. The receipt
records `decision: override` with the new row's id. The override is refused as `override not needed` when the
gate would proceed anyway, so it adds no noise. `prepare` has no override flag. It reads the ruling the override
wrote.

**Who may run it.** Only the session the founder typed the words in. The ruling row and the receipt record that
session id. A quote relayed from another session is not an override: that session's run stays stopped.

### 9. Hotfix

No special path (founder ruling 4). Tier `hotfix` passes the same gate. A prod-down review that cannot wait uses
the founder override (§8): one flag, with the founder's words, recorded as a ruling row. Hotfix is outside the
tier ladder, so a ceiling never clamps it (§5).

### 10. The rule-based fast path

Left out. The gate works without it: the census rulings answer the items they ruled as standing rulings (§3),
admits and parks alike. Work that is new since the census waits for the Overseer, which is the point.

## What is deleted or replaced

| File | Old wording or code | Becomes |
|------|---------------------|---------|
| `references/role.md` card line and `## Changes` | "Before a new spec, spec review or build, run `admit.py request` … In phase 1 the reply is advisory and nothing refuses" | "Before a new spec or build, run `admit.py request` (advisory). A spec review files its own request at its gate and does not run without a verdict." Plus a new `## Changes` line |
| `references/manager-contract.md` | Heading `## Admissions (advisory)`; "Nothing here gates anything: the only refusals are `admit.py`'s own writer rules"; "A manager runs `request` before a new spec, spec review or build" | Heading `## Admissions`. One enforcement bullet: the spec-review gate, its states and its override. "spec review" leaves the manual-request sentence |
| `references/overseer.md` | "Phase 1 is advisory. … nothing refuses work that has none" | "A review verdict gates the review's spend; every other verdict is advisory." New duty: decide review requests first, because a session is waiting on each |
| `scripts/admit.py` docstring; the `admissions_block` header | "advisory in phase 1, nothing here gates anything"; `Admissions (advisory: phase 1 gates nothing)` | "spec reviews are gated by spec-review's admission check; everything else is advisory"; `Admissions (spec reviews gated; the rest advisory)` |
| `spec-review/SKILL.md` Steps 1, 1b and 2 | `why-gate --ticket <id>` with no admission step; `inputs/context.md` written in Step 2 | Step 1 writes `inputs/context.md`. Step 1b says the gate checks admission first and names `--track`, `--sid` and the override flag; Step 2 names `prepare --ticket` for a `--prior` run. The file stays under its byte ratchet |
| `scripts/role_brief.py` manual-request line | Lists kinds inline | Prints every kind from `admit_schema.KINDS` |
| `AGENTS.md` cross-skill coupling rule; both SKILL.md files | "no cross-skill runtime coupling" with no exception | The rule names this one subprocess call as its exception (founder ruling 1) |
| `specs/2026-11-29-overseer-admission.md` §2 | The promise of a founder-approved Overseer designation in phase 2 | Marked superseded: not built in the narrow phase 2 |
| `spec-review/reference.md` | (none) | `## Admission check`: the states table, the fail modes and the receipt, with a pointer to this spec |
| `specs/2026-11-29-overseer-admission.md` §Later phases | "Phase 2: the rule-based fast path … and the spec-review gate. `prepare` refuses an unadmitted spec" | "Phase 2 (narrow, 2026-11-29): the spec-review admission check, `2026-11-30-spec-review-admission-check.md`. The fast path is not built" |

## Files

```yaml
expected_files:
  - .claude/skills/sessions-to-chips/scripts/admit.py              # gate_view, `gate` verb, decide self-check
  - .claude/skills/sessions-to-chips/scripts/test_admit.py
  - .claude/skills/sessions-to-chips/scripts/role_brief.py         # manual-request line drops `review`
  - .claude/skills/sessions-to-chips/scripts/test_role_brief.py    # pins the block header (test_role_brief.py:224)
  - .claude/skills/sessions-to-chips/SKILL.md                      # names the subprocess exception
  - AGENTS.md                                                      # qualifies the coupling rule
  - .claude/skills/sessions-to-chips/references/role.md
  - .claude/skills/sessions-to-chips/references/manager-contract.md
  - .claude/skills/sessions-to-chips/references/overseer.md
  - .claude/skills/sessions-to-chips/specs/2026-11-29-overseer-admission.md
  - .claude/skills/spec-review/scripts/stage.py                    # admission_gate, --track, override flag
  - .claude/skills/spec-review/scripts/run_dir.py                  # apply_ceiling
  - .claude/skills/spec-review/scripts/test_admission_gate.py      # new
  - .claude/skills/spec-review/scripts/test_run_dir.py
  - .claude/skills/spec-review/scripts/test_stage.py               # why-gate and prepare with the check
  - .claude/skills/spec-review/SKILL.md
  - .claude/skills/spec-review/reference.md
```

## Tests

Stdlib `unittest` only. Temp programs dirs via `WORK_STATE_PROGRAMS`, temp run dirs, and the real `admit.py`
through `SPEC_REVIEW_ADMIT_PY`. Nothing touches the live programs dir.

`test_admit.py` gains `test_23_gate_view_resolves_review_id_then_standing_ruling_then_none`,
`test_24_gate_view_ignores_spec_and_build_verdicts_for_a_review`,
`test_25_decide_refuses_a_requester_session_and_an_empty_session`,
`test_26_gate_writes_nothing_on_an_answer_or_a_refusal_and_names_each_source_outcome`,
`test_27_gate_files_once_when_a_verdict_lands_first_and_joins_a_second_requester` and
`test_28_expired_ceiling_reads_as_none`.

`test_admission_gate.py` (new):

1. `test_1_no_lane_prompt_written_before_an_admitting_verdict` (pending leaves no `prompts/why-gate.md`).
2. `test_2_none_files_one_request_and_a_rerun_files_nothing`.
3. `test_3_admitted_proceeds_and_writes_a_proceed_receipt`.
4. `test_4_amended_clamps_tier_and_lanes_and_prints_changes`.
5. `test_5_parked_and_killed_stop_with_reason_revisit_and_appeal_command`.
6. `test_6_timed_out_and_appealed_stop_and_print_the_override_line`.
7. `test_7_census_ruling_admits_without_a_new_request`.
8. `test_8_override_writes_one_ruling_row_and_refuses_when_not_needed`.
9. `test_9_hotfix_waits_like_any_tier_and_is_never_clamped`.
10. `test_10_prepare_with_prior_runs_the_check`.
11. `test_11_fail_open_without_admit_py_or_overseer_and_receipt_says_skipped`.
12. `test_12_fail_closed_on_missing_unreadable_unmigrated_ledger_and_bad_subprocess_output`.
13. `test_13_no_ticket_keys_on_the_spec_path`.
14. `test_14_prepare_reads_the_key_from_the_receipt`.
15. `test_15_a_stop_at_why_or_prepare_makes_finish_prepare_and_check_refuse` (on a run dir that was runnable).
16. `test_16_census_park_prints_the_override_line_and_never_appeal`.
17. `test_17_override_on_a_census_or_withdrawn_id_opens_a_new_review_ruling_and_the_census_item_stays_parked`.
18. `test_18_amend_then_override_restores_the_dropped_lanes`.
19. `test_19_receipt_history_keeps_the_stop_row_after_a_proceed_and_reprints_changed_amend_text`.
20. `test_20_empty_requester_identity_is_refused_by_name`.
21. `test_21_two_runs_on_one_admit_both_proceed_and_each_receipt_names_its_run`.

`test_run_dir.py` gains `test_apply_ceiling_never_lowers_below_a_fired_gate_floor`,
`test_apply_ceiling_never_lowers_below_an_unwaived_path_floor`,
`test_apply_ceiling_lanes_max_keeps_floor_gate_keepfrom_and_frontier_lanes` and
`test_apply_ceiling_never_raises_and_keeps_plan_pre_ceiling`, and
`test_apply_ceiling_keeps_the_light_runtime_floor_and_ignores_a_drop_the_lower_tier_refuses`.

`test_role_brief.py` is updated for the new header and asserts the manual line has no `review`.

## Acceptance

| Deliverable | Proof |
|-------------|-------|
| Code and tests | Both discovery suites are red on the base today. The bar is parity: `python3 -m unittest discover` in `sessions-to-chips/scripts/` and in `spec-review/scripts/`, run on the base and on the candidate with one interpreter, fails the same test ids for the same reasons, and every new test passes. Both SKILL.md edits fit their byte ratchets |
| Entry points | The build PR lists every supported start and resume path of a review and shows each one reaches a checkpoint |
| **Live proof** | Run through the installed skill path after the merge and pull. A real session runs `spec-review` on a new spec whose ticket has no census row. `why-gate` stops with a filed request, and its receipt says `stop`, with no `prompts/why-gate.md` in the run dir. The session sends the payload. The live `[Manager] Overseer` session sees the id in its queue and runs `admit.py amend` with `--review-tier light --lanes-max 3` on a spec that frames `standard`, with no gate fired. The requester reruns `why-gate`: the receipt says `proceed`, and `plan.json` shows tier `light`, three lanes and `plan.pre-ceiling.json` beside it. The review completes, and the report's lane plan matches. The ticket records both session ids, the skill dir and commit SHA, the admission id with its rows, both message receipts, both receipts and both plan files. A run from the worktree is a rehearsal and is labelled so |
| Cold Overseer | On the installed skills, with the Overseer quiet for over three hours, a second manager's review stops as `ledger-only`. The ticket records who loaded the Overseer next, who decided, that the same run dir resumed, and the delay. Owner: the build owner. Close-by 2026-12-07 |
| Earlier authorizations | A review the Overseer authorized on a `spec` id before the gate stops once at `why-gate`; the Overseer admits the filed request with the same terms, and `admit.py show` on the new id lists them. Owner: Overseer. Close-by 2026-12-07 |
| Spend bake | For the first five gated reviews: requested and executed lanes, the floor that won, the actual `lane-spend.json` total, and the time from request to resume. Owner: the build owner. Close-by 2026-12-14 |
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
| 1 | `admit.py gate` and the self-decision check; `stage.admission_gate`, the override and the receipt; `run_dir.apply_ceiling`; the wording replacements | Everything in §Files; the `gate` JSON contract (§4) and the receipt (§7) | none | none |

One commit series in keel; the `gate` verb and its caller land together. It bakes through the live proof
before any later phase is specified.

## Spec-review tier

Light, the ceiling on the founder's ruling. It is internal tooling, local files only, with no gate fired and no
access, money, tenancy or personal data. This spec is itself reviewed before the gate exists, so its review runs ungated.

## Decisions taken

- The check sits in `why-gate` (the first spend) and repeats in `prepare`; a ticket-less spec keys on `spec:<path>`.
- Census, `spec` and `review` rulings admit a review as standing rulings; build verdicts do not.
- A ceiling only lowers, the floor beats it (always recorded), and `lanes_max` counts review lanes only.
- The override is a founder `ruling` row: no new schema.
- The gate never creates the ledger. `why-gate --ticket` stays the ticket source; the receipt carries the key to `prepare`.
- `review_tier`, `lanes_max`, `legal_lane` and `falsifiers_max` are applied from a ceiling (amended 2026-12-08).
- Malformed ledger rows refuse the review. Suite acceptance is parity with the red base.
- The receipt is an append-only history. A stopped run's durable record is the ledger.

## Founder rulings

Ruled 2026-11-29, founder, "Approve all four":

1. `spec-review` may call `sessions-to-chips/scripts/admit.py` across skills, as a subprocess with a JSON
   contract that fails open when `admit.py` is absent. Both SKILL.md files name it as the one exception to the
   "no cross-skill runtime coupling" contract.
2. On a machine with no Overseer program, a review fails open, and the receipt says `skipped`.
3. The self-admit check is kept as the one writer-side refusal in `admit.decide`. The reader-side trust marking
   is cut.
4. Hotfix has no bypass. It uses the founder override.

Ruled 2026-11-29, founder, "Approve all three", on the decisions the review raised:

5. One admit covers the ticket's review and its re-reviews until superseded or expired (§3).
6. Revised 2026-11-29, founder, "Approve": reviews the Overseer already authorized on a `spec` id are not
   carried forward; the gate files the request and the Overseer admits it with the same terms (§3). The first
   ruling, to carry them forward before enablement, had no verb to run it.
7. Only the session the founder typed in may run the override; a relayed quote is refused by rule, not by code
   (§8).
