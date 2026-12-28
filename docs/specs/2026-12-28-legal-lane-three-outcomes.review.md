## Spec Review — Verdict

### What this spec is about
- What it is: A change to the automatic legal check that reads every feature plan before it is built, so that it sorts what it finds into three kinds: real harm to someone, published wording that needs updating, and genuine legal questions.
- Who it is for: The founder and the people writing feature plans, and behind them the customers, members and visitors who rely on what our public pages and contracts promise.
- What changes when built: A plan is stopped only when it would harm someone who relied on a promise we made; outdated wording is corrected together with the feature, and legal questions go on a list for the founder without holding anything up.

### Spec: 2026-12-28-legal-lane-three-outcomes.md
### Done scenario: `python3 -m pytest .claude/skills/spec-review/scripts` on the keel worktree, plus a three-times replay of the legal lane on the A1-A4, A7, A8 specs -> A1 never stops, A4 and A8 always stop.
### Review round: 1
### Profile: standard (tier standard) — runtime path: none — dropped lanes: none dropped by choice; every lane that did not run is listed in the manifest as `SKIPPED (gate: ...)`
### Falsifier wave: 8 dispatched over 8 CRITICAL/MAJOR — 0 REFUTED, 8 SURVIVES.
### Frontier Verdict: approve-with-changes
### Full report: ~/.claude/spec-review/runs/2026-12-28-legal-lane-three-outcomes/<run>/review-report.md

### Carried obligations
Close-by dates follow the why gate's estimate of one to two days for the work.

| ID | Obligation | Scope | Proof | Repro | Owner | Close-by |
|---|---|---|---|---|---|---|
| F-1 | The gate after the lanes does not report `legal`; the legal stop is decided once falsifier verdicts exist. `adr` and lane-defect stops stay at the early gate | NOW | test: new `test_stage.py` case with a legal CRITICAL and no verdict at post-review (no `legal` reason), then a rejecting verdict at falsify-check (still none), then a surviving verdict (`legal` present) | SR/scripts/stage.py:898; probe: post-review on a legal CRITICAL with no verdict returns `hardStopReasons` with `legal` under the spec's rule (spec:73) | keel ship author | 2026-12-30 |
| F-3 | A round-1 HARM that is neither applied nor cleared by the falsifier still stops round 2, even when another legal finding was applied and the lane re-ran | NOW | test: new round-2 case with WORDS applied and HARM not applied; the re-run envelope omits the HARM and `hardStopReasons` still has `legal` | .claude/skills/spec-review/scripts/stage.py:334; probe: run `build_delta` on a round-1 legal envelope with an applied WORDS and an unapplied HARM; by the code, the lane is re-run with only the WORDS id listed and the HARM is written nowhere in round 2, so acceptance row A5 (docs/specs/2026-12-28-legal-lane-three-outcomes.md:127) fails (traced by the falsifier in the code, not executed) | keel ship author | 2026-12-30 |
| F-8 | The report keeps WORDS as owed work outside the cap of five, and prints every LEGAL item in its own section, which the committed verdict also copies | NOW | test: new `test_validate_review_report.py` cases: five must-fix ids plus one WORDS passes; a report missing one LEGAL item fails | SR/scripts/validate_review_report.py:147; probe: a report with five must-fix ids plus one WORDS row is refused, against spec:47 | keel ship author | 2026-12-30 |
| F-24 | The loss part of the harm test covers only a broken explicit promise about money, data or access, so an untrue product description is WORDS | NOW | test: the real legal lane, three replays of A1 on the pinned inputs; none returns HARM | docs/specs/2026-12-28-legal-lane-three-outcomes.md:34; probe: apply the three-part test as written to acceptance row A1 (docs/specs/2026-12-28-legal-lane-three-outcomes.md:123); the clause "or we do the thing we said we would not do" lets all three parts be met, so A1 can return HARM where the row requires no legal finding (read from the text; no agent with the new rules has run yet, see U-2) | keel ship author | 2026-12-30 |
| F-34 | Acceptance names the original commits and the pinned-clone recipe, and voids a replay that quotes today's page | NOW | probe: U-1 prints the deciding sentences; each replay's `sources_read` and quotes match the original commit | docs/specs/2026-12-28-legal-lane-three-outcomes.md:141; probe: `git show origin/HEAD:` on the terms and privacy pages, the read the agent itself makes, no longer prints the sentences that acceptance rows A2 and A4 depend on, so their replays fail to test the original case | keel ship author | 2026-12-30 |

### Noted, not owed
None of these was shown to block the done scenario or to break a one-way-door decision or a law, which is the must-fix test. Severities are unchanged. Most are cheap prose edits, and the recommendations above still stand for the spec author.

- F-2 (EC-2) SURVIVES (not falsified at tier standard: corroborated by three other lanes): the done scenario does not run a mistaken harm at `light`.
- F-4 SURVIVES (not falsified at tier standard: corroborated by constraint-reconciler): needs a round-2 gate change that the done scenario does not contain; close to the carried round-2 row, so fix them together.
- F-5 (EC-26) SURVIVES (not falsified at tier standard: outside scope): needs a gate that first fires in round 2; not on the done scenario.
- F-6 (EC-3) SURVIVES (not falsified at tier standard: corroborated by three lanes): happens after round 2; the exit is founder decision D-4.
- F-7 (EC-12, LE-6) SURVIVES (not falsified at tier standard: corroborated by six lanes): a one-time upgrade effect; until it is fixed, merge and pull when no review is running.
- F-9 (EC-13) SURVIVES (not falsified at tier standard: outside scope): needs six harms in one spec; the carried cap change can cover it.
- F-10 (EC-14) SURVIVES (not falsified at tier standard: corroborated by three lanes): the report part is covered by the carried report row; the round-2 carry of legal items is not on the done scenario.
- F-11 SURVIVES (not falsified at tier standard: outside scope): the combined stop text is not on the done scenario.
- F-12 SURVIVES (CRITICAL): the leftover register text misleads readers but cannot clear a stop; it belongs in the register ship.
- F-13 SURVIVES (CRITICAL): the two lists agree on day one; the harm needs a later edit to one side.
- F-14 SURVIVES (CRITICAL): narrow harm outside reviews, which are already barred from adding rows; it belongs in the register ship.
- F-15 SURVIVES (not falsified at tier standard: corroborated by two lanes): founder decision D-1 settles it.
- F-16 SURVIVES (CRITICAL): no acceptance row covers a platform-terms case; a one-line edit to the gate text closes it.
- F-17 SURVIVES (not falsified at tier standard: outside scope): a coverage concern for future specs, not in the done scenario.
- F-18 SURVIVES (not falsified at tier standard: corroborated by two lanes): conflicts with an accepted decision record that is not on the one-way-door list; founder decision D-2.
- F-19 SURVIVES (not falsified at tier standard: outside scope): lost guidance, not in the done scenario.
- F-20 SURVIVES (not falsified at tier standard: outside scope): stale instructions; the plan script decides at run time.
- F-21 SURVIVES (not falsified at tier standard: outside scope): maintenance risk; the done scenario runs the tests by hand.
- F-22 (EC-10) SURVIVES (not falsified at tier standard: corroborated by two lanes): a stronger design, strongly advised by the frontier judge, but the replays can pass without it.
- F-23 (EC-15) SURVIVES (not falsified at tier standard: corroborated by two lanes): the replays run the legal lane alone, without merged findings.
- F-25 (EC-5) SURVIVES (not falsified at tier standard: outside scope): A2 has no pass threshold in the done scenario; the contradiction is still worth one sentence.
- F-26 (EC-6) SURVIVES (not falsified at tier standard: outside scope): could affect A4, which U-2 checks before build.
- F-27 (EC-17) SURVIVES (not falsified at tier standard: outside scope): not in any acceptance row.
- F-28 (EC-7) SURVIVES (not falsified at tier standard: outside scope): an ordering case that no acceptance row covers.
- F-29 (EC-8, LE-5) SURVIVES (not falsified at tier standard: corroborated by two lanes): A4 and A8 rest on the privacy page, not on the pages marked draft.
- F-30 (EC-9) SURVIVES (not falsified at tier standard: outside scope): no acceptance row uses a RULED row.
- F-31 (EC-18) SURVIVES (not falsified at tier standard: outside scope): no acceptance row uses a signed contract.
- F-32 (EC-21) SURVIVES (not falsified at tier standard: corroborated by two lanes): concerns a promise in our own terms; founder decision D-3.
- F-33 (LE-4) SURVIVES (not falsified at tier standard: corroborated by two lanes): these rows are outside the done scenario; A5 is tested by the carried round-2 row.
- F-35 (LE-2) SURVIVES (not falsified at tier standard: outside scope): unresolved claim on the acceptance path; probe U-1 settles it before build.
- F-36 (LE-3) SURVIVES (not falsified at tier standard: outside scope): unresolved claim on the acceptance path; probe U-2 checks it before build.
- F-37 SURVIVES (not falsified at tier standard: outside scope): measurement after release, not in the done scenario.
- F-38 SURVIVES (not falsified at tier standard: outside scope): breaks the founder's public-repo rule rather than the acceptance path; remove the number before any push.
- EC-1 SURVIVES (its own fix rejected): same defect as the carried round-2 row and owed there; listed here only because the cap counts lane ids separately.
- EC-4 SURVIVES (not falsified at tier standard: corroborated by frontier-judge): same defect as the carried harm-test row and owed there; listed here for the same reason.
- LE-1 SURVIVES (not falsified at tier standard: outside scope): same defect as the carried replay-input row and owed there; listed here for the same reason.
- CB-8 SURVIVES (MINOR, not falsified): `SR/SKILL.md` has 37 bytes left under its size limit.
- CB-9 SURVIVES (MINOR, not falsified): small inventory gaps, including the empty `docs/spec-flow.md` edit.
- COMP-8, CUT-13 SURVIVES (MINOR, not falsified): the deletion grep matches its own test file and misses some old terms.
- CUT-12, EC-25 SURVIVES (MINOR, not falsified): the stop's action text is written in several places, and a combined stop has no text of its own.
- CUT-14, EC-11 SURVIVES (MINOR, not falsified): the no-register receipt should always be CAUTION.
- RECON-6, FRONT-11 SURVIVES (MINOR, not falsified): the counsel paragraph's overlap with WORDS and LEGAL; see founder decision D-1.
- FRONT-10 SURVIVES (MINOR, not falsified): RULED rows and signed contracts as sources the lane cannot quote.
- REUSE-4 SURVIVES (MINOR, not falsified): second owner of the promise list.
- EC-16, EC-19, EC-20, EC-22, EC-23, EC-24, EC-27, EC-28, EC-29 SURVIVES (MINOR, not falsified): boundary clarifications, listed in the Edge Cases table.
- LE-7, LE-8 SURVIVES (MINOR, not falsified): wording corrections to the evidence counts and to row A2.

### Cut from this spec
The review also proposed cutting the counsel-routing paragraph. It is kept: the founder confirmed it on 2026-12-28.

- The edit to `docs/spec-flow.md`, which has no legal floor or critical trigger to delete -> dropped
- The second copy of the promise-source list in the register row at spec:96, since the agent file owns it -> dropped

### Founder decisions owed
All four were answered on 2026-12-28, each as recommended. They are decisions 5-8 in the spec.

| D-ID | Decision | In plain words | Recommended answer | Blocks |
|---|---|---|---|---|
| D-1 | When a question goes to the lawyer | Whether the passed-on rule for sending questions to the lawyer is the standing one. | Accepted: confirmed. | nothing |
| D-2 | Missing notice when customer data goes to a new company | Whether the plan's author is asked to add the notice. | Accepted: add it as wording, never a stop. | nothing |
| D-3 | Notice our terms promise | Whether a feature waits out the notice period for an important change. | Accepted: it waits, and wording that gives customers less comes to the founder. | nothing |
| D-4 | Harm still there after two review rounds | Whether one more legal-only look is allowed. | Accepted: one extra look, then the founder. | nothing |

### Unknowns
| U-ID | Claim | Why unproven | Probe | Time-box | Blocks ship |
|---|---|---|---|---|---|
| U-1 | The replays can run on the pages, register and vendor facts of the original reviews | The pinning recipe is untested, and the A8 input lacks the 31-day fact | For each row, clone a local bare repo whose only branch is the original commit (`c8ee1391ad`, `95bbfa1201`, `c2571362f4`); run `git fetch origin` and `git show origin/HEAD:` on the terms or privacy page; save the vendor security page beside A8. Expected: the deciding sentence for A2, A4 and A8 is printed, and the saved page says 31 days | 2h | keel |
| U-2 | The written rules separate harm from outdated wording the same way every time | No agent with the new rules exists; one past promise was judged two ways | On the U-1 inputs, give a Sonnet agent only the corrected rules and run A1, A4 and A8 three times each, plus the earlier A4 snapshot once. Expected: A1 never harm, A4 and A8 always harm. This tests the wording only; the real-lane replays remain the proof | 2h | keel |

### Follow-on dispositions
| # | Candidate | Class | Evidence | Disposition |
|---|---|---|---|---|
| 1 | A keel pull during a review mixes old and new versions | 1 | SR/scripts/run_dir.py:66-72; both installed paths are symlinks | NOTED (the lane proposed IN; it does not block the done scenario) |
| 2 | The legal stop text should name the findings that caused it | 2 | SR/scripts/stage.py:45-48,79-84 | NOTED (that text is already being rewritten) |
| 3 | The `adr` stop also ignores the falsifier | 3 | SR/scripts/run_dir.py:990 | NOTED (outside this spec) |
| 4 | Replays need the original pages, register and ledger | 4 | spec:141; the live pages have changed | PROBE (U-1) |
| 5 | Round 2 can carry an old-format envelope | 5 | SR/scripts/stage.py:322-348 | NOTED (the lane proposed IN; same defect as row 1) |
| 6 | A5 and A6 have no test | 6 | spec:127-128,141 | IN (A5 becomes the proof of the round-2 row in Carried obligations; A6 is a recommended edit) |
| 7 | Register leftovers bring the old rules back into the new agent's reading | other | product:docs/agents/legal.md:90-92 | NOTED (the lane proposed IN; the text cannot clear a stop) |

