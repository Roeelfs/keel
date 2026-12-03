## Spec Review — Final Report

### Spec: 2026-11-30-manager-ticks.md
### Profile: standard (tier standard) — runtime path: local launchd tick pump (`tick_pump.py` drain/sweep launching `claude -p`) plus `spawn-lane.sh`; no deployed or portal path — dropped lanes: architecture-auditor, provider-fit-auditor, observability-auditor, spec-drift-scout, critic-hotfix, codex-standard, codex-adversarial, codex-research, fable-frontier-judge `SKIPPED (gate: not in tier standard (profile standard))`; adr-auditor `SKIPPED (gate: adrTouched not fired (no docs/adr file or Accepted ADR changed))`; legal-auditor, operator-plane-architect `SKIPPED (gate: cynap-only lane, repo keel is not a cynap repo)`; runtime-wiring `SKIPPED (gate: runtimeWiring not fired (no deployed function; the token read is a local CLI process))`; performance-architect `SKIPPED (gate: liveSurface not fired (harness tooling only; no live system named))`; dependency-currency `SKIPPED (gate: dependencyChange not fired (no package or version change))`; system1-elevation `SKIPPED (gate: decisionSurface not fired (the tick is itself the model decision; the pump's rules are mechanical by design))`; critic-adversarial `SKIPPED (gate: codex-adversarial produced its artifact)`; critic-frontier `SKIPPED (gate: codex-frontier produced its artifact)`
### Lane plan: tier standard (profile standard) — planned 7 lanes (2 Codex), ran 7 (2 Codex); advisory budget: max 11 lanes / 2 Codex, token ceiling 22000000, falsifier scope critical. Manifest files: ~/code/keel/.claude/worktrees/ticks-rereview/.claude/skills/spec-review/lanes.json.
- spend: 15122807 tokens (Claude 14806043, Codex 316764) = 0.687x the 22000000 ceiling
- completeness-reviewer: tier standard default set
- codebase-verifier: tier standard default set
- cutover-architect: gate cutover fired: replaces manager sessions and states a switch-over: specs/2026-11-30-manager-ticks.md `## Decision 8 — migration and rollback` and Ships row 3 `Delete the legacy list in decision 8`
- edge-case-miner: tier standard default set
- security-miner: gate security fired: adds a credential path: specs/2026-11-30-manager-ticks.md:209-213 maps labels to macOS keychain items in tick-accounts.json and injects each account's long-lived `claude setup-token` token into the tick environment
- live-evidence-auditor: gate externalShape fired: asserts CLI shapes no unit test can instantiate: specs/2026-11-30-manager-ticks.md `**Unverified:**` lists whether `claude -p` honours `CLAUDE_CODE_OAUTH_TOKEN` and whether the `-p` JSON envelope carries a parseable cap reset time
- codex-frontier: tier standard default set

Lane notes: this is a delta re-review (rr2). edge-case-miner is **carried forward** (inputs unchanged; prior run ~/.claude/spec-review/runs/2026-11-30-manager-ticks/spec-review-ticks): it was not re-run, and its EC rows come from the prior run's envelope minus refuted and already-applied findings. The falsifier wave re-checked three of its rows (EC-5, EC-14, EC-23) against the revised spec. The other six lanes ran fresh on keel `96aee42`.

### Lane manifest
| Lane | Status | Agent / model |
|---|---|---|
| completeness-reviewer | run | general-purpose / opus |
| codebase-verifier | run | codex-dispatch / gpt-6-sol |
| cutover-architect | run | cutover-architect |
| edge-case-miner | carried forward (inputs unchanged; prior run ~/.claude/spec-review/runs/2026-11-30-manager-ticks/spec-review-ticks) | general-purpose / opus |
| security-miner | run | general-purpose / opus |
| live-evidence-auditor | run | general-purpose / opus |
| codex-frontier | run | codex-dispatch / gpt-6-astra |
| architecture-auditor | SKIPPED (gate: not in tier standard (profile standard)) | - |
| adr-auditor | SKIPPED (gate: adrTouched not fired (no docs/adr file or Accepted ADR changed)) | - |
| legal-auditor | SKIPPED (gate: cynap-only lane, repo keel is not a cynap repo) | - |
| runtime-wiring | SKIPPED (gate: runtimeWiring not fired (no deployed function; the token read is a local CLI process)) | - |
| provider-fit-auditor | SKIPPED (gate: not in tier standard (profile standard)) | - |
| observability-auditor | SKIPPED (gate: not in tier standard (profile standard)) | - |
| performance-architect | SKIPPED (gate: liveSurface not fired (harness tooling only; no live system named)) | - |
| operator-plane-architect | SKIPPED (gate: cynap-only lane, repo keel is not a cynap repo) | - |
| dependency-currency | SKIPPED (gate: dependencyChange not fired (no package or version change)) | - |
| system1-elevation | SKIPPED (gate: decisionSurface not fired (the tick is itself the model decision; the pump's rules are mechanical by design)) | - |
| spec-drift-scout | SKIPPED (gate: not in tier standard (profile standard)) | - |
| critic-hotfix | SKIPPED (gate: not in tier standard (profile standard)) | - |
| codex-standard | SKIPPED (gate: not in tier standard (profile standard)) | - |
| codex-adversarial | SKIPPED (gate: not in tier standard (profile standard)) | - |
| codex-research | SKIPPED (gate: not in tier standard (profile standard)) | - |
| fable-frontier-judge | SKIPPED (gate: not in tier standard (profile standard)) | - |
| critic-adversarial | SKIPPED (gate: codex-adversarial produced its artifact) | - |
| critic-frontier | SKIPPED (gate: codex-frontier produced its artifact) | - |
| Investigation Workflow | SKIPPED (gate: no investigation Workflow ran) | - |

### Falsifier wave: 12 dispatched over 12 CRITICAL/MAJOR — 1 REFUTED, 11 SURVIVES.
At tier standard the falsifier scope is CRITICAL only. The wave covered the 12 CRITICAL ids: CB-3, CB-4, CB-5, CB-7, CB-14, CUT-1, CUT-2, CUT-3, CUT-4, Sec-1, Sec-2 and EC-14. Only EC-14 was refuted. A MAJOR id inside a falsified unit carries that unit's verdict. Every other MAJOR id carries SURVIVES with a "not falsified at tier standard" note.
### Codex Standard Verdict: SKIPPED (gate: not in tier standard (profile standard))
### Codex Adversarial Verdict: SKIPPED (gate: not in tier standard (profile standard))
### Codex Research Verdict: SKIPPED (gate: not in tier standard (profile standard))
### Codex Frontier (Astra) Verdict: approve-with-changes. Build the stateless-manager pilot, but make fleet adoption depend on recovery, ownership and cost receipts, not on the calendar alone. Astra names close check 6 (a byte-compare of shared ledgers) as the decision most likely to be wrong.
### Investigation Verdict: skipped (no investigation Workflow ran; no brief)
### Spec Drift Verdict: SKIPPED (gate: not in tier standard (profile standard))

Totals across all lanes: 12 CRITICAL, 64 MAJOR, 28 MINOR. After falsification, 11 CRITICAL and 64 MAJOR survive. The 76 CRITICAL/MAJOR ids merge into 44 F-N units (`merged.json`).

### Consensus Issues (2+ reviewers)
1. [F-3] [CRITICAL] Close check 3 and the pump's launch recheck exclude both ordinary and ticketless lanes. Members CB-3 (CRITICAL) and COMP-3 (MAJOR), flagged by codebase-verifier and completeness-reviewer. SURVIVES. Falsifier evidence: `work_state.py:487` marks a ticket active once it is bound, `work_state.py:620` limits the frontier to ready tickets, and `work_state_store.py:377` binds before launch, so check 3 and the frontier recheck cannot both pass. Ingest, judgment and condense lanes name no ticket.
   Codex confidence: n/a | File: scripts/work_state.py:480-511,620; spec:235,352-357,569-571,586-589,596-597
   Recommendation: define the launch recheck over a bound, unlaunched ticket and its current blockers, not over frontier membership. Give check 3 an explicit exemption kind (or a bound source ticket) for ingest, judgment and condense lanes, and name where their admission comes from.
2. [F-11] [CRITICAL] Fold admission and the readers still enforce driver ownership through `manager_session`, and that ownership is not persisted across ticks. Members CB-4 (CRITICAL), CUT-2 (CRITICAL) and AST-10 (MAJOR), flagged by codebase-verifier, cutover-architect and codex-frontier. SURVIVES. Falsifier evidence: `work_state_store.py:541-552` `destination_ok` requires `manager_session` and a manifest status, and `work_state_waiters.py:24,37-41` routes notices by `manager_session`. The spec names neither.
   Codex confidence: n/a | File: scripts/work_state_store.py:541-552; scripts/work_state_waiters.py:24,37-41; scripts/work_state_sources.py:374; scripts/program_family.py:187-206
   Recommendation: in ship 1, migrate `destination_ok` to "the owner has a reachable driver" via `program_driver(slug)`. Turn waiter notices to a ticked owner into an inbox enqueue. Land the generation bump at the fold writer, under a lock order shared with adopt, release and close. In ship 3, delete `manager_session`, `orchestrator_session` and their readers.
3. [F-12] [CRITICAL] The adopted Overseer has no registered wake for an inbound request and no callable verdict path, so the cutover can lose wakeups. Members CB-5 (CRITICAL) and AST-2 (MAJOR), flagged by codebase-verifier and codex-frontier. SURVIVES. Falsifier evidence: Decision 3's event table has `admission-decided` but no inbound request event, while Decision 7 deletes the doorbell, and unknown event kinds fail loud. The tick allow list also lacks the verdict, `queue` and `pool` verbs that Decision 6 needs.
   Codex confidence: n/a | File: scripts/admit.py:124-131,315-341,465-499; scripts/admit_schema.py:104-147; spec:113-136,301-319,447-453,474-485
   Recommendation:
   - Register an inbound `admission-requested` event kind.
   - Grant and stage the verdict verbs only for a verified Overseer claim.
   - Ship compatible `admit_schema.py` readers before writing `tick_id` or account metadata.
   - Keep the `_deliver` fan-out to requesters, fused members and the binder fallback.
   - Before removing the doorbell, prove that a legacy requester wakes a cold, tick-driven Overseer and receives its ruling.
4. [F-13] [CRITICAL] Founder and decider authority can be forged through caller-supplied session ids and `claim.json`. Members Sec-1 (CRITICAL), Sec-2 (CRITICAL) and AST-6 (MAJOR), flagged by security-miner and codex-frontier. SURVIVES. Falsifier evidence: `admit.py:677` defaults `--session` to the env var `CLAUDE_SESSION_ID`, and the ruling path at `admit.py:465-499` checks no caller. At `spawn-lane.sh:84`, lanes run under `bypassPermissions` with no deny list and no `TICK_ID`, so a lane can forge the Overseer session id or write `claim.json`. The spec states neither a mitigation nor a residual risk.
   Codex confidence: n/a | File: scripts/admit.py:362-376,465-499,677; spec:139-145,418-420,451-453
   Recommendation:
   - Founder and decider verbs refuse to run when `CYNAP_HEADLESS_LANE` or `TICK_PROGRAM` is set.
   - Every lane launch passes `--disallowedTools` for the founder and decider verbs.
   - Overseer verdicts become staged tick effects. The pump applies them only for a claim it created itself (claim dir mode 0700, inode recorded in `ticks.jsonl`).
   - Recheck authority at both admission checkpoints, and state the same-uid residual.
   - Ship 1 proof: a lane running `decide.py answer --session <overseer id>` is refused.
5. [F-14] [CRITICAL] Replay and recovery are not idempotent at the receiving writers. Members AST-5 (MAJOR) and EC-5 (MAJOR), flagged by codex-frontier and edge-case-miner. One further member of this unit was refuted (see Resolved). SURVIVES. Falsifier evidence: the spec says each effect writer is idempotent on an operation id. In fact `admit.py:141-177` dedupes only while a request is open, so a decided id files again, and the strict `admit_schema.py` rows have no op-id key. No writer carries an operation id. The revised Decision 3 id `<producer>:<subject>:<transition>` answers EC-5's narrower "event id undefined" reading.
   Codex confidence: n/a | File: scripts/admit.py:141-177; scripts/admit_schema.py:141-149; scripts/work_state.py:649-666; scripts/work_state_store.py:338-364
   Recommendation:
   - Record the operation id and its result with the admission row or waiter event, under each writer's own lock.
   - On recovery, find the original admission id after a verdict, and rebuild the told marker from the existing notice.
   - Ship compatible admission readers first.
   - Kill-test inside both writers: after the append, and between effects.
6. [F-17] [CRITICAL] The strict `tick/1` state shape cannot carry valid holds or the AT-WAKE and founder facts. Members CB-7 (CRITICAL) and EC-23 (MAJOR), flagged by codebase-verifier and edge-case-miner. SURVIVES. Falsifier evidence: `validate_hold` at `work_state.py:268-302` needs `h.ticket` and `args`, or it fails with `not_a_map_ticket`, and a `founder-gated` hold needs a founder carrier. But `tick/1` holds are `{rule, reason, until}`. `GRILLING`, Role, the wake timestamp and the stop condition have no field. EC-23's narrower "holds and mode are absent" reading is now stale.
   Codex confidence: n/a | File: references/manager-contract.md:438-470; scripts/work_state.py:212-216,268-302,377-385; scripts/render_state.py:63-127,553-575
   Recommendation:
   - Give `tick/1` holds the shape `{ticket, rule, reason, args, until}`, or name a guard-free adapter that feeds the snapshot and the renderer.
   - Map `GRILLING` to WAITING plus ask rows.
   - Define the forward mapping, and the reverse mapping used by release, for Role, wake time and stop condition.
   - Preserve `live_bg` evidence for background carriers.
7. [F-25] [CRITICAL] The scoped token reaches bypass lanes, and the deny list is an open set. Members CB-14 (CRITICAL), Sec-3 (MAJOR) and Sec-4 (MAJOR), flagged by codebase-verifier and security-miner. SURVIVES. Falsifier evidence: Decision 4 says ticks and lanes are denied `env`, `printenv` and `security`, but Decision 1 says lanes run under `bypassPermissions` with nothing denied. `spawn-lane.sh:488` passes no `--disallowedTools`. The spec concedes that unlisted read-only commands run under `dontAsk`.
   Codex confidence: n/a | File: scripts/spawn-lane.sh:84,203-206,473-475,487-525; tooling/leak-check.py:29-44,66-81; spec:126-137,385-393
   Recommendation:
   - Do not inject the token into lane environments. The alternative is to pass it only to the `claude` binary and prove the CLI scrubs it from tool subprocesses.
   - Fix the Decision 4 sentence so it matches Decision 1.
   - Close the tick's read set: tools without Bash, Read, Grep or Glob, plus a local stdio MCP that exposes the tick verbs under `--strict-mcp-config`. Failing that, deny generic env reads and credential paths explicitly.
   - Add a transcript check against the injected credential itself, and join the configured labels to the hashed `claude_snapshots` labels.
8. [F-1] [MAJOR] Close check 6 byte-compares shared ledgers that legitimate concurrent writers change. Members COMP-2 and AST-1, flagged by completeness-reviewer and codex-frontier. SURVIVES (not falsified at tier standard: outside scope; corroborated by 2 lanes)
   Codex confidence: n/a | File: spec:241-242,339,346,566; scripts/admit.py:144-177; scripts/jsonl_ledger.py:13-52
   Recommendation: replace the byte compare with a check on what the tick read and is authorized to change. Under the program lock, validate the claim, holder, generation and prior rev. At each effect writer, validate the binding, admission or decision revision the effect relies on. Acceptance: two simultaneous ticks plus a founder answer all commit, while a changed ceiling on tick A's own ticket blocks A's launch.
9. [F-4] [MAJOR] The brief budget has a 1 KB source index and a 24 KB cap, with no per-section budget or truncation rule. Members COMP-4 and EC-25, flagged by completeness-reviewer and edge-case-miner. SURVIVES (not falsified at tier standard: outside scope; corroborated by 2 lanes)
   File: spec:77,103,131,562,574
   Recommendation: give each section a budget with slack. Cap event payloads (for example at 512 B), with `tick.py slice --event <id>` for the rest. Events that do not fit are not claimed. Print fewer index rows or shorter gists so the index fits in 1 KB.
10. [F-5] [MAJOR] Source removal and privacy do not reach derived copies, and the privacy boundary is keyed on mission text. Members COMP-5, CB-12, AST-3 and Sec-8, flagged by completeness-reviewer, codebase-verifier, codex-frontier and security-miner. SURVIVES (not falsified at tier standard: outside scope; corroborated by 4 lanes)
    File: spec:257-258,559-576,586-610; scripts/spawn-lane.sh:284-296,512-525; scripts/program_family.py:226-252
    Recommendation:
    - Put a structured source reference on every launch and every derived artifact, and carry `shareable` through outfiles, asks and knowledge.
    - List what `source remove` deletes or redacts: decision quotes, outfiles, commit records, and shadow and drill files.
    - Store bodies with mode 0700 outside lane-readable roots, and deny `Read(sources)` on every lane.
    - Keep a durable decision-id lookup beyond the two-month reader window.
    - Prove it by driving one private source through ingest, judgment, ask and removal.
11. [F-6] [MAJOR] `sources: required` is a hand-set marker that nothing detects, and pilot cost results can hide fleet-only work. Members COMP-6, AST-4 and AST-8, flagged by completeness-reviewer and codex-frontier. SURVIVES (not falsified at tier standard: outside scope; corroborated by 2 lanes)
    File: spec:514,612,657,690-706,717
    Recommendation:
    - Exclude programs that depend on `sources` from the pilot criteria.
    - `adopt` refuses, or asks, when the marker is unset and there is no "no session-only sources" declaration.
    - Before the fleet deletion, measure one source-dependent program and one shared Overseer batch.
    - Dedupe requests on `(message.id, requestId)` across transcript chains.
    - Pair cost with outcomes, and fix the success and stop thresholds before reading the results.
12. [F-8] [MAJOR] A parked merge ask has no executor, and nothing proves the merge that should follow the answer. Members COMP-8 and LE-3, flagged by completeness-reviewer and live-evidence-auditor. SURVIVES (not falsified at tier standard: outside scope; corroborated by 2 lanes)
    File: spec:120,209-210,412,672-674,708-709
    Recommendation: name the executor. The recommended executor is the Overseer session, which runs the repo's merge verb after `decide.py answer` and records the founder's quote. Add one answered merge to the ship 2 proof. This is founder decision D-1.
13. [F-9] [MAJOR] Lane receipts duplicate the lane registry, and neither pre-adopt lanes nor SIGKILLed wrappers ever emit `lane-finished`. Members CB-1, EC-2 and EC-3, flagged by codebase-verifier and edge-case-miner. SURVIVES (not falsified at tier standard: outside scope; corroborated by 2 lanes)
    File: scripts/spawn-lane.sh:123-156,284-296; scripts/work_state_store.py:751-773; spec:171,290,327-332,400
    Recommendation:
    - Keep one authoritative lane identity: reuse `lane-parents.jsonl`, or replace it and repoint its readers.
    - Reserve the attempt id before spawn, and register the real process identity.
    - `adopt` inventories open lane carriers as `wake_on` lane keys.
    - `sweep` reconciles carriers whose PID and start time are dead into `lane-finished rc=unknown`.
    - Allow a verified `fail` that carries a death receipt.
14. [F-19] [MAJOR] Sweep change detection keeps no per-key fingerprint, and it reads API errors as transitions. Members EC-6, EC-7 and AST-12, flagged by edge-case-miner and codex-frontier. SURVIVES (not falsified at tier standard: outside scope; corroborated by 2 lanes)
    File: scripts/work_state_sources.py:22-35,81-139,144-185; spec:175,301-325
    Recommendation:
    - Store a semantic fingerprint per watched key, outside the disposable cache.
    - Emit an event only on a fresh, schema-valid read that differs from the fingerprint. Errors and cached reads never emit.
    - K consecutive errors produce one deduped `source-error` ask.
    - Persist the pending transition and its stable event id before advancing the fingerprint.
15. [F-21] [MAJOR] The account cap and failure model caps an account on any non-zero exit, has no failed-twice status, and has no proof of quota recovery. Members EC-21, EC-24 and AST-7, flagged by edge-case-miner and codex-frontier. SURVIVES (not falsified at tier standard: outside scope; corroborated by 2 lanes)
    File: spec:126,192-193,217-221,373-401; scripts/lane_pool.py:77-95,107-135
    Recommendation:
    - Cap an account only on a recognised rate-limit signature (`error: rate_limit` or `apiErrorStatus: 429`). Mark `auth_dead` on an auth failure. Every other failure counts toward the two-failure stop.
    - Clamp the reset time to `[now+1m, now+24h]`.
    - The two-failure stop sets PARKED and writes a decision row.
    - Prove recovery across two installed accounts (U-2).
16. [F-23] [MAJOR] The ship 3 deletion is incomplete: it misses an import failure, the grep roots, leftover AT-WAKE branches and the converters. Members CB-11, CUT-8 and CUT-11, flagged by codebase-verifier and cutover-architect. SURVIVES (not falsified at tier standard: outside scope; corroborated by 2 lanes)
    File: scripts/render_state.py:5,68,84-98; scripts/role_brief.py:413-414,514-525; scripts/work_state_sources.py:219-228; scripts/work_state.py:293; scripts/test_state_file.py:14-38; templates/CLAUDE.md.template:99; install.sh:43-59
    Recommendation:
    - Ship 3 deletes `release`, `adopt`'s AT-WAKE parser, the `manager` driver kind, the `driver` field and every AT-WAKE branch.
    - After ship 3, rollback is by revert.
    - Repoint `test_state_file.py` before deleting `mine_all.py`, and port the `RealGuard` assertions.
    - Widen the deletion probe to the template and to copied installs.
17. [F-24] [MAJOR] The unit gate has no command and no discovery contract, and the suite stays outside pre-commit. Members CB-13 and CUT-9, flagged by codebase-verifier and cutover-architect. SURVIVES (not falsified at tier standard: outside scope; corroborated by 2 lanes)
    File: .githooks/pre-commit:7-10; spec:643-646,687-688
    Recommendation: name the suite command and the discovery roots for both skills, and put at least the pump-order and kill-the-pump tests in `.githooks/pre-commit`.
18. [F-26] [MAJOR] The write boundary rests on the CLI's read-only classifier, which was probed once on an empty cwd and has no canary. Members Sec-6 and LE-2, flagged by security-miner and live-evidence-auditor. SURVIVES (not falsified at tier standard: outside scope; corroborated by 2 lanes)
    File: spec:113-133,672-673,798-803
    Recommendation:
    - Record the CLI version on every `ticks.jsonl` row. When the version changes, re-run the probe 3 fixture (a denied write, a denied `printenv`, a denied founder verb) before the next tick.
    - Extend probe 3 to artifact reads against a real worktree, and to an unlisted read outside the cwd.
    - Name the `git -C` and `gh --repo` forms in `TICK_TOOLS`.
19. [F-34] [MAJOR] The advance order lives in prose and in pump code. Its gates must run before any survey and be rechecked before launch. Members CUT-7 and AST-11, flagged by cutover-architect and codex-frontier. SURVIVES (not falsified at tier standard: outside scope; corroborated by 2 lanes)
    File: scripts/test_advance_tick.py:1-14,24-59; references/manager-contract.md:1083-1121; spec:345-357
    Recommendation:
    - Write the order as an explicit rule list in `tick_pump.py`, with executable tests that count model calls and launches.
    - The first three gates (terminal stop, completion scope, live owned child) run before any survey or model call.
    - Freeze or diff-test the prose during ships 1 and 2.
20. [F-36] [MAJOR] With more than 200 claimed events, close check 1 either cannot pass or loses dedupe on the trimmed ids. Members EC-1 and AST-9, flagged by edge-case-miner and codex-frontier. SURVIVES (not falsified at tier standard: outside scope; corroborated by 2 lanes)
    File: spec:100-105,128,139,184,227-234
    Recommendation: `drain` claims bounded batches and leaves the rest durably queued. Check 1 compares against the claim set. A repeat delivery of an id older than the window is harmless at the effect writer.

### Codex-Only Findings (investigate — possible Claude blind spot)
Category: Implementation (codebase-verifier, sol)
1. [F-10] [MAJOR] The ship 0 scope opens hotspot files and leaves out the live launcher and Workflow contracts. Members CB-2 and CB-10. SURVIVES (not falsified at tier standard: outside scope)
   Body: `spec-review.workflow.js` (23 fixes in two months) and `stage.py` (13 fixes) are repeat-fix files. `spec-review/SKILL.md` still dispatches a Workflow for every stage, so a port confined to the named files leaves ordinary invocations running on Workflow.
   File: .claude/skills/spec-review/SKILL.md:11-36; .claude/skills/spec-review/scripts/stage.py:545-577; spec:630-642,655 | Confidence: n/a
   Recommendation:
   - Re-audit who owns stage dispatch before adding a second execution path.
   - Update the launcher and `reference.md`.
   - Port the tests that pin the Workflow entry, the Why stage and turn-cap parity.
   - Keep the plan and receipt producer that `prepare --prior` uses.
2. [F-15] [MAJOR] With notices off, building the brief still writes snapshots, and the notice effector has a replay window. Member CB-6. SURVIVES (not falsified at tier standard: outside scope)
   Body: `run_snapshot` and `render_state --context` (via `build_payload`) both write caches and indexes. `claim_notices` appends the `waiter-notice` before it replaces the told record.
   File: scripts/work_state.py:643-666; scripts/render_state.py:135-155,560-576,812-818; scripts/work_state_store.py:338-363 | Confidence: n/a
   Recommendation: specify an observational mode through both brief entry points, and dedupe the notice at its durable write.
3. [F-18] [MAJOR] The daily sweep lacks a replacement roots producer, account context and routing for mixed drivers. Member CB-8. SURVIVES (not falsified at tier standard: outside scope)
   Body: `mine_all` produces `candidates.json` and `--here`. A keychain label is not the account-directory prefix that `resolve_here` accepts, so two detectors emit empty lists.
   File: scripts/mine_all.py:55-62,110-123,268-321; scripts/handoff_sweep.py:309-445; scripts/mine_report.py:74-98,203-230 | Confidence: n/a
   Recommendation:
   - Keep a durable last-success cursor, and name the roots producer.
   - Resolve legacy findings to their terminal owner and driver.
   - Keep the manager route during coexistence.
   - Keep the finding subject and revision stable across adoption.
4. [F-22] [MAJOR] New decisions reach the brief while the program index stays stale. Member CB-9. SURVIVES (not falsified at tier standard: outside scope)
   Body: only the full render writes the `*.state.json` sidecar and rebuilds `index.state.html`. Ticks use `--context`, which returns before either happens.
   File: scripts/render_state.py:429-437,585-617,812-829; scripts/state_index.py:77-169 | Confidence: n/a
   Recommendation:
   - Name a publisher effect that runs after adopt, ask, answer and close.
   - Test one answer all the way through to the program page and the index count.
   - Keep the template's question-link and wake-label contract.

### Claude-Only Findings
1. [CRITICAL] [F-29] cutover-architect, CUT-1: after the change, "live vs done" has four copies, and the spec repoints only `state_index.live_program`. SURVIVES. Falsifier evidence: `_live` at `work_state_waiters.py:11-12` and `work_state_store.py:549-550` still read the manifest status. Fix: one `program_live(slug)` over the `tick.json` status. Delete `_live`, and have `destination_ok` and `build_overview.py:58` call `program_live`.
2. [CRITICAL] [F-30] cutover-architect, CUT-3: the interactive `/program` tick is a second plane with no named identity, no staging trigger and no tool enforcement. SURVIVES. Falsifier evidence: verbs stage only when `TICK_ID` is set, which only the pump sets, and a desktop session takes no `--allowedTools`. Fix: one `tick_context()` that reads one claim file, written by both the pump and `/program`. Either name an enforcement file covered by `tick_schema.py --check`, or state that the interactive boundary is advisory and `close` is the enforced boundary (D-6).
3. [CRITICAL] [F-31] cutover-architect, CUT-4: the shadow run is an unowned rehearsal plane that contradicts the drain, close and producer rules, and it has no removal step. SURVIVES. Falsifier evidence: Decision 3 says drain and sweep refuse non-ticked programs, while Decision 8 runs a shadow tick on a manager-driven pilot that writes `<slug>.shadow/`. Fix: one `--shadow` switch on the real pump and close, seeded from `adopt --dry-run`, with events replayed read-only. Delete the switch at the pilot adopt.
4. [MAJOR] [F-2] completeness-reviewer, COMP-1: the learned-state check is not mechanized. Non-event brief inputs are unchecked, `ignored` reasons are unverified, `acted` needs no effect, and `--nothing-learned` is interactive-only. SURVIVES (not falsified at tier standard: outside scope). Fix: verify `ignored:duplicate` against `handled`, require `acted` to name a staged effect or state change, and cover non-event inputs.
5. [MAJOR] [F-7] completeness-reviewer, COMP-7: `release` never loads `knowledge.md` or the source index into the restored manager. SURVIVES (not falsified at tier standard: outside scope). Fix: the role brief loads both on release, and the release drill runs on a program that has sources.
6. [MAJOR] [F-16] edge-case-miner, EC-15: a partial or refused intent launch is never recorded or fed back. SURVIVES (not falsified at tier standard: outside scope). Fix: write an `intent-launched` or `intent-refused` row per intent, and enqueue an event on a refusal.
7. [MAJOR] [F-20] edge-case-miner, EC-13: the 3-per-drain cap bounds a burst, not a day. SURVIVES (not falsified at tier standard: outside scope). Fix: a rolling per-program ceiling on ticks per day and tokens per day. A breach sets PARKED and writes a decision row.
8. [MAJOR] [F-27] security-miner, Sec-7: ingest and judgment lanes read raw customer text under `bypassPermissions`. SURVIVES (not falsified at tier standard: outside scope). Fix: a read-only profile for ingest, judgment, condense and drill lanes: `dontAsk`, no Bash, `source slice` only, outfile only. Add an injection proof to ship 2.
9. [MAJOR] [F-28] security-miner, Sec-5: `decide.py round` prints tick-authored ask text, unfenced, into the session that holds founder authority. SURVIVES (not falsified at tier standard: outside scope). Fix: fence every tick-authored field, make `answer` require a founder-typed `--quote`, and cap ask field lengths in `tick_schema.py`.
10. [MAJOR] [F-32] cutover-architect, CUT-5: `knowledge.md` restates decisions, and the citation check accepts withdrawn or superseded ids. SURVIVES (not falsified at tier standard: outside scope). Fix: refuse withdrawn and superseded ids, and render decision text from `decisions.jsonl`.
11. [MAJOR] [F-33] cutover-architect, CUT-6: `know --bootstrap` is a second `knowledge.md` writer that runs outside close. SURVIVES (not falsified at tier standard: outside scope). Fix: bootstrap calls the same `tick_schema` validator.
12. [MAJOR] [F-35] cutover-architect, CUT-10: founder-typed carriers are a second ask channel, invisible to check 5 and to `decide.py round`. SURVIVES (not falsified at tier standard: outside scope). Fix: check 5 refuses a staged `work_state carrier --type founder`, or one reader serves both channels.
13. [MAJOR] [F-37] edge-case-miner, EC-11: events for DONE or PARKED programs either reopen them or grow the inbox without bound. SURVIVES (not falsified at tier standard: outside scope). Fix: only `kick` and `founder-answered` tick such a program, and the pump dispositions every other event without a model run.
14. [MAJOR] [F-38] edge-case-miner, EC-12: a `wake_at` in the past or far in the future passes check 4. SURVIVES (not falsified at tier standard: outside scope). Fix: refuse `wake_at <= now+5m` and `wake_at > now+7d`, and bound timer-only re-ticks per day.
15. [MAJOR] [F-39] edge-case-miner, EC-16: the `decide.py ask` dedupe key is undefined, and so is re-asking after an answer. SURVIVES (not falsified at tier standard: outside scope). Fix: a required key matching `^[a-z0-9-]{3,64}$`, re-asking after an answer or withdrawal only with `--reopen`, and non-empty bounded fields.
16. [MAJOR] [F-40] edge-case-miner, EC-18: the interactive lease and the drain flock are separate locks, and close does no rev CAS. SURVIVES (not falsified at tier standard: outside scope). Fix: drain treats an unexpired lease as held, and `close` CAS-checks `rev` and exits 5 on a mismatch.
17. [MAJOR] [F-41] edge-case-miner, EC-30: `Edit` cannot be scoped to the tick's own VIEW, and close does not verify the bytes outside it. SURVIVES (not falsified at tier standard: outside scope). Fix: close verifies that the state.md bytes outside `## VIEW`, and other programs' files, are unchanged.
18. [MAJOR] [F-42] live-evidence-auditor, LE-1: the launchd PATH precedent no longer resolves `claude` because the pinned 2.1.295 was removed, and ship 1 never launches a tick from the installed agent. SURVIVES (not falsified at tier standard: outside scope). Fix: `tick_pump.py install` writes an absolute, non-versioned `claude` path, and `sweep` health-checks `claude --version`. The ship 1 proof includes one tick from the installed agent.
19. [MAJOR] [F-43] live-evidence-auditor, LE-4: "green CI" in the finish line is vacuous on keel, which has no `.github/workflows` and zero runs. SURVIVES (not falsified at tier standard: outside scope). Fix: the pilot repo must have required checks, or the finish line names at least one successful check run on the PR head (D-4).
20. [MAJOR] [F-44] live-evidence-auditor, LE-5: the `tick-accounts.json` order duplicates the live `preferred-claude-account` file, which already owns account order. SURVIVES (not falsified at tier standard: outside scope). Fix: name one owner of account order (D-3).

### Edge Cases (from Edge-Case Miner — semantic boundary enumeration; carried forward from the prior run)
| EC-ID | Entity / Operation | Boundary | Spec Coverage | Recommended Resolution | Severity |
|---|---|---|---|---|---|
| EC-1 | `tick/1.handled` vs claim set | over 200 claimed events | MISSING | bounded claim batches; check 1 against the claim set | MAJOR — SURVIVES (not falsified at tier standard: corroborated by lane codex-frontier AST-9; unit F-36) |
| EC-2 | `lane-finished` for a pre-adopt lane | no `TICK_PROGRAM`; exit goes to an archived session | MISSING | adopt inventories lane carriers; sweep synthesizes `lane-finished` | MAJOR — SURVIVES (not falsified at tier standard: corroborated by lane codebase-verifier CB-1; unit F-9) |
| EC-3 | wrapper SIGKILLed before its EXIT trap | no event; the child may keep writing | MISSING | sweep liveness reconciliation, `rc=unknown` | MAJOR — SURVIVES (not falsified at tier standard: corroborated by lane codebase-verifier CB-1; unit F-9) |
| EC-4 | EXIT-trap enqueue fails | silent loss | MISSING | atomic rename; sweep drains a dead-letter file | MINOR |
| EC-5 | duplicate `lane-finished` | event identity | MISSING | deterministic producer-keyed ids | MAJOR — SURVIVES (unit F-14 verdict; the revised Decision 3 event id answers this member's narrow claim) |
| EC-6 | sweep change detection | no fingerprint vs the TTL cache | MISSING | per-key fingerprint outside the cache | MAJOR — SURVIVES (not falsified at tier standard: corroborated by lane codex-frontier AST-12; unit F-19) |
| EC-7 | sweep on an API error | error read as a transition | MISSING | errors never emit; deduped `source-error` after K errors | MAJOR — SURVIVES (not falsified at tier standard: corroborated by lane codex-frontier AST-12; unit F-19) |
| EC-8 | tracker rate-limit reset | per-slug cache vs per-workspace quota | MISSING | machine-wide `rate_limited_until` per adapter | MINOR |
| EC-9 | cache write skipped under contention | double fetch | IMPLICIT | fingerprint outside the cache | MINOR |
| EC-10 | drain with an empty claim set | zero-event tick | MISSING | tick only on a non-empty claim or a due timer | MINOR |
| EC-11 | DONE/PARKED program with events | reopen, or unbounded inbox | MISSING | only kick/founder-answered tick | MAJOR — SURVIVES (not falsified at tier standard: outside scope; unit F-37) |
| EC-12 | `wake_at` in the past or far future | timer loop, or silent park | MISSING | bounds in check 4 | MAJOR — SURVIVES (not falsified at tier standard: outside scope; unit F-38) |
| EC-13 | per-drain cap vs sweep | burst vs day | IMPLICIT | rolling per-day ceiling | MAJOR — SURVIVES (not falsified at tier standard: outside scope; unit F-20) |
| EC-14 | pump dies after close, before the end row | replay double-grades | MISSING (prior spec) | recovery via the `tick.json` commit point | CRITICAL — REFUTED (see Resolved) |
| EC-15 | partial or refused intent launch | half-applied | MISSING | `intent-launched`/`intent-refused` rows | MAJOR — SURVIVES (not falsified at tier standard: outside scope; unit F-16) |
| EC-16 | `decide.py ask` key | identity | MISSING | defined key, `--reopen` | MAJOR — SURVIVES (not falsified at tier standard: outside scope; unit F-39) |
| EC-17 | answer on a withdrawn or folded ask | lifecycle | MISSING | refuse unless the last row is `ask` | MINOR |
| EC-18 | lease vs flock | two locks | IMPLICIT | lease checked before flock; rev CAS | MAJOR — SURVIVES (not falsified at tier standard: outside scope; unit F-40) |
| EC-19 | enqueue to an unknown slug | orphan inbox | MISSING | resolve via `terminal_owner`; refuse unknown slugs | MINOR |
| EC-20 | `tick/1` value limits | encoding | MISSING | list the limits in `tick.md` | MINOR |
| EC-21 | cap parsing / auth death | misclassified exit | MISSING | signature-based cap, `auth_dead` | MAJOR — SURVIVES (not falsified at tier standard: corroborated by lane codex-frontier AST-7; unit F-21) |
| EC-22 | all accounts capped vs the failure counter | spurious stop | MISSING | cap exits do not count | MINOR |
| EC-23 | adopt of `Hold:`/`Mode:` | schema evolution | MISSING | explicit mapping or refusal | MAJOR — SURVIVES (unit F-17 verdict; this member's narrow "absent fields" claim is answered, but the hold-shape mismatch survives) |
| EC-24 | status enum | failed-twice / all-capped | MISSING | PARKED plus a decision row | MAJOR — SURVIVES (not falsified at tier standard: corroborated by lane codex-frontier AST-7; unit F-21) |
| EC-25 | brief 24 KB cap | section budgets | MISSING | per-section budgets, payload cap | MAJOR — SURVIVES (not falsified at tier standard: corroborated by lane completeness-reviewer COMP-4; unit F-4) |
| EC-26 | lease expiry mid-conversation | stale close | IMPLICIT | rev CAS; name the 80k mechanism | MINOR |
| EC-27 | ledger growth | unbounded scan | MISSING | rotation or an open-ask index | MINOR |
| EC-28 | retry after failed-twice | fate of the claim set | MISSING | an answer moves the claim back and resets the count | MINOR |
| EC-29 | overlapping sweeps / post-sleep storm | long-lived process | MISSING | non-blocking flock, FIFO by `wake_at` | MINOR |
| EC-30 | `Edit` scope vs VIEW | forbidden but valid | IMPLICIT | close verifies the bytes outside VIEW | MAJOR — SURVIVES (not falsified at tier standard: outside scope; unit F-41) |

### Security Findings (from Security Miner — project-policy audit)
Keel has no `docs/security-policy.md`. The lane audited against `AGENTS.md`/`CLAUDE.md`, the global rules and portable categories 1-8.

| Sec-ID | Category | Spec Section | Violation | Severity | Recommended Resolution |
|---|---|---|---|---|---|
| Sec-1 | 1 / 6 | D5 "Who may answer" (spec:418-420); D7 (spec:470-473) | founder verbs are gated on a caller-supplied `--session` and on `TICK_ID` being absent, so lanes can forge an answer or a ruling | CRITICAL — SURVIVES (falsifier, unit F-13) | refuse under lane env; `--disallowedTools` on lanes; record the transcript path; ship 1 refusal proof |
| Sec-2 | 1 / 6 | D1 (spec:139-145); D6 (spec:451-453) | decider authority rests on a writable `claim.json` plus env | CRITICAL — SURVIVES (falsifier, unit F-13) | pump-applied staged verdicts; claim dir 0700 with a recorded inode |
| Sec-3 | 2 | D4 (spec:385-393); D1 (spec:132-133) | the token reaches bypass lanes and repo code, and D4 contradicts D1 | MAJOR — SURVIVES (unit F-25 verdict) | no token in lane env, or accept it by ruling (D-2); lane `printenv` proof |
| Sec-4 | 2 / 7 | D1 (spec:126-137); D4 (spec:388) | `TICK_DENY` enumerates an open set (`echo $VAR`, `export -p`, `ps -E`, credential files) | MAJOR — SURVIVES (unit F-25 verdict) | close the tool set via a stdio MCP; widen the transcript scan |
| Sec-5 | 4 | D5 (spec:422-427) | `decide.py round` prints tick-authored text, unfenced, into the founder session | MAJOR — SURVIVES (not falsified at tier standard: outside scope; unit F-28) | fence fields; founder-typed `--quote`; length caps |
| Sec-6 | 7 | D1 (spec:126-133) | the write boundary is the CLI's moving read-only classifier | MAJOR — SURVIVES (not falsified at tier standard: corroborated by lane live-evidence-auditor LE-2; unit F-26) | per-version canary fixture |
| Sec-7 | 4 / 6 | D9 (spec:569-572,586-588) | ingest and judgment lanes read customer text under bypass | MAJOR — SURVIVES (not falsified at tier standard: outside scope; unit F-27) | read-only lane profile |
| Sec-8 | 5 | D9 Privacy (spec:605-610) | the `shareable` boundary is keyed on mission text, not on access | MAJOR — SURVIVES (not falsified at tier standard: corroborated by lanes completeness-reviewer, codebase-verifier, codex-frontier; unit F-5) | 0700 store outside lane roots; `Read(sources)` deny; Codex sandbox probe |
| Sec-9 | 6 / 7 | close check 6 (spec:241-242) | the compare set omits other programs, `overseer.json` and lane receipts | MINOR | define the compare set; receipt its size |
| Sec-10 | 2 | D4 (spec:387) | the keychain ACL granted to a Python launcher is unspecified | MINOR | small signed fixed-argv launcher; ACL proof |
| Sec-11 | 4 | D2/D9 (spec:202-204,561) | the source id and extension fall outside the name rule | MINOR | name rule plus an extension allowlist |
| Sec-12 | 1 / 7 | D5 `/program` (spec:430-436) | a desktop session cannot take tool flags, and the `TICK_ID` status is unstated | MINOR | state that the boundary is advisory (see F-30) |
| Sec-13 | 4 | D6 (spec:447-450) | admission request text is unfenced in the Overseer brief | MINOR | fence and cap it |
| Sec-14 | 3 | D3 (spec:295-296,308) | N/A: a forged enqueue only spends capped ticks | MINOR | record the producer on inbox files |

### Live-Evidence Premise Audit (from the Live-Evidence Auditor)
All probes were read-only, run on 2026-12-01 with `claude 2.1.330`. Scratch output is in `scratchpad/le-audit-rr2/`.

| LE-ID | Premise (spec §) | Check run | Result | Verdict | Severity |
|---|---|---|---|---|---|
| LE-1 | a launchd plist with a working PATH launches `claude -p` (D3:296-299) | `plutil -p ~/Library/LaunchAgents/ai.local.workflow-wake.plist`; `env -i PATH=... sh -c 'command -v claude'` | the precedent pins the removed `2.1.295`; the lookup returns NOT-FOUND; only `~/.asdf/shims/claude` resolves | premise false for the precedent; the finding SURVIVES (not falsified at tier standard: outside scope; unit F-42) | MAJOR |
| LE-2 | `dontAsk` runs unlisted reads, and ticks read via `git log`/`gh pr view` (D1:113-132) | parsed the probe transcripts `*probes-tick-cwd-{base,stripped,deny,deny2}` | holds inside the cwd; `git log` exits 128 "not a git repository"; no read outside the cwd was probed | partial; the finding SURVIVES (not falsified at tier standard: corroborated by lane security-miner Sec-6; unit F-26) | MAJOR |
| LE-3 | the pilot reaches a merge-ready PR and a merge follows (Ships:672-674) | `grep -n -i 'merge\|executor\|ccd_pr'` over the spec | no merge executor and no post-answer proof | the finding SURVIVES (not falsified at tier standard: corroborated by lane completeness-reviewer COMP-8; unit F-8) | MAJOR |
| LE-4 | the finish line requires "green CI" (Ships:672) | `git ls-tree --name-only origin/master .github/workflows`; `gh run list -R Roeelfs/keel --limit 5` | both return empty | premise vacuous on keel; the finding SURVIVES (not falsified at tier standard: outside scope; unit F-43) | MAJOR |
| LE-5 | `tick-accounts.json` owns account order (D4:376-383) | `cat ~/.claude/run/preferred-claude-account` (redacted); `spawn-lane.sh:304-325`; `manager-contract.md:707-714` | a live preferred-account file and the 2026-11-09 founder rule exist; the spec has 0 hits for `preferred` | two owners; the finding SURVIVES (not falsified at tier standard: outside scope; unit F-44) | MAJOR |
| LE-6 | the cold request is far under 40k, and the peak stays within budget (D1:89-111) | `probe.py`; `lanes.py` over `lane-parents.jsonl` | cold request 5,750 stripped (CAPTURED); lanes min 61,950, p95 216,699, 0 of 398 under 40k | the cold floor HOLDS; the peak is UNVERIFIABLE | MINOR |
| LE-7 | `--max-turns 40` is supported | `claude --help`; `spawn-lane.sh:489-490` | hidden from help but forwarded (2026-11-04 probe) | HOLDS | — |
| LE-8 | the CLI flags exist | `claude --help` | all listed; `--max-budget-usd` works only with `--print` | HOLDS | MINOR (budgets untraced) |
| LE-9 | headroom snapshots are absent | `ls -d ~/.claude/run/claude-usage` | absent | HOLDS | — |
| LE-10 | a pilot candidate exists | `pilot.py` | 82 manifests, 24 with a `snapshot_cmd` | HOLDS | — |
| LE-11 | gh and git push work from launchd | `gh auth status`; `launchctl getenv SSH_AUTH_SOCK` | interactive auth holds; the launchd run is unverifiable until the agent is installed | HOLDS (partial) | — |
| LE-12 | programs-dir census | `ls programs \| grep -c` | 148/79/21/38, against 85/77/21/30 a day earlier | DRIFTED; re-derive at build time | MINOR |

Budget traceability: the cold floor and the lane peaks are measurements, and the brief's section sums are a consistent named constant. These numbers trace to nothing:
- `--max-turns 40` and `--max-budget-usd 1.00`
- 30 ticks per day, 3 per drain, 3 machine-wide, and the 10-minute sweep
- the +60-minute cap default and the 2-hour lease
- the 80k and 60k rotation thresholds, and the Fable weight

The envelope records this untraced-budget item as MINOR.

Bake feasibility is **at risk**. Ship 1 needs LE-1 proven from the installed agent and LE-2 fixed. As written, the finish line can pass vacuously (LE-4) and stops before any merge (LE-3).

### Coexistence / Contract-Copy Findings (from Cutover Architect)
- Verdict: **COEXISTS**. The current gate, `.githooks/pre-commit:9-10`, runs only `role_brief.py --check-staged` and `tooling/leak-check.py --staged`. The spec adds `tick_schema.py --check`.
- Contract x representation. Each row gives the copy count before the change, then during coexistence and after ship 3, and the target:
  - **C10, live vs done.** Copies: `state_index.py:44-45`, `work_state_waiters.py:11-12`, `work_state_store.py:549-550`, `build_overview.py:57-58`, and the new `tick.json` status. Count goes 3+1 → 5 / 4. Target: one `program_live(slug)`. CUT-1, CRITICAL — SURVIVES (unit F-29).
  - **C7, recipient/owner.** Copies: `program_family.py:187-206`, `role_brief.py:29,474-499`, `coordinate.py:159,189-207`, `work_state_waiters.py:24,37-41`, `work_state_store.py:541-552`, `work_state_sources.py:374`. Count goes from 1 field with 19 readers → 2 / 2. Target: `program_driver(slug)`. CUT-2, CRITICAL — SURVIVES (unit F-11).
  - **C20, tick runtime plane.** The pump vs `/program`: 0 → 2 planes with 3 forked contracts. Target: one `tick_context()`. CUT-3, CRITICAL — SURVIVES (unit F-30).
  - **C21, shadow plane.** `<slug>.shadow/`: 0 → a second runtime with no owner and no removal step. Target: one `--shadow` switch, deleted at the pilot adopt. CUT-4, CRITICAL — SURVIVES (unit F-31).
  - **C4b, founder asks.** `decisions.jsonl` plus founder carriers (`render_state.py:434-436`): 3 → 2 / 2. CUT-10, MAJOR — SURVIVES (not falsified at tier standard: outside scope).
  - **C22, decision content, and C23, knowledge writer.** 0 → 2 / 2. CUT-5 and CUT-6, MAJOR — SURVIVES (not falsified at tier standard: outside scope).
  - **C17, advance order.** The prose at `manager-contract.md:1083-1118` plus `tick_pump.py`: 1 → 2 / 1. CUT-7, MAJOR — SURVIVES (not falsified at tier standard: corroborated by lane codex-frontier AST-11).
  - **C1r/C1s, AT-WAKE after ship 3.** `release`, the adopt parser, the `manager` kind and the `driver` field remain, plus AT-WAKE branches in `render_state.py`, `role_brief.py`, `work_state_sources.py:219-228` and `work_state.py:293`. That leaves 2 hand copies and 4 files of dead branches. CUT-8 and CUT-11, MAJOR — SURVIVES (not falsified at tier standard: corroborated by lane codebase-verifier CB-11).
  - **Gate.** The suite sits outside pre-commit. CUT-9, MAJOR — SURVIVES (not falsified at tier standard: corroborated by lane codebase-verifier CB-13).
- MIGRATE ledger:
  - Ship 1 adds the `program_live()` and `program_driver()` owners and gives `destination_ok` the driver rule. Waiter notices enqueue to ticked owners. The staging trigger keys on `tick_context()`. The advance order becomes a rule list. Check 5 refuses founder carriers. The citation check refuses withdrawn and superseded ids.
  - Ship 2: bootstrap uses the same validator.
  - Ship 3 deletes `release`, the AT-WAKE parser, the `manager` kind, `driver`, `manager_session`/`orchestrator_session`, `_live` and every AT-WAKE branch.
- Probes. Run these after the change; the expected counts are in the lane report, `lanes/cutover-architect.md:86-105`:
  - the pre-commit command list includes `tick_schema --check` and the suite
  - exactly one `program_live` definition
  - 0 `manager_session|orchestrator_session` readers after ship 3
  - one `tick_context` definition, and no raw `TICK_ID` reads anywhere else
  - 0 `--shadow|.shadow/` hits after the pilot adopt
  - 0 AT-WAKE residue after ship 3
  - the advance order lives only in `tick_pump.py`

  The spec's acceptance criteria must run these probes after implementation. `tick_schema.py --check` must land in the gate in the same change.
- Minor findings:
  - CUT-12: grills from manager-driven programs are absent from `decide.py round` during coexistence.
  - CUT-13: `tick/1` status has no `GRILLING`.
  - CUT-14: storage for the two-failure counter is unnamed.
  - CUT-15: `child_ledger.py` loses its input after the mode-2 delete.

### Resolved (non-issues after cross-checking)
- EC-14 [CRITICAL]: if the pump dies after a successful close but before the end row, replay double-grades or double-dispatches. **REFUTED**. Falsifier evidence: revised Decision 2 recovery reads `tick.json`, not `ticks.jsonl`. A committed tick with pending effects finishes them with no model call, and `handled` is kept until it is reconciled. The stale no-end-row design no longer exists. Unit F-14 survives on its other members.
- EC-5 and EC-23: the per-id falsifier found that the revised spec answers their narrow readings. EC-5: Decision 3 now defines `<producer>:<subject>:<transition>` ids, and `enqueue` drops ids already in the inbox, an open claim or `handled`. EC-23: `tick/1` now carries `holds` and `mode`, and `adopt` refuses a field it cannot map. Both remain SURVIVES under their units' verdicts (F-14, writer idempotency; F-17, hold shape) and are carried there.
- The revision answered some prior-round CUT and Sec ids (see cutover-architect's "What the revision resolved" and the security-miner preamble). They are not raised again.

### Changes Applied
1. None by this report. The main loop applies the in-scope CRITICAL/MAJOR prose fixes in SKILL.md Step 5c.

### Follow-on dispositions
The completeness-reviewer's Follow-on Census lists 6 candidates plus one "other".

| # | Candidate | Class | Evidence | Disposition | Tracker | Trigger |
|---|---|---|---|---|---|---|
| 1 | launchd host for `sweep`/`drain` with keychain access | 1 | spec:297-299 | OUT: already in ship 1 | - | - |
| 2 | close-check and source-scan failures write their cause | 2 | spec:246,583 | OUT: already covered | - | - |
| 3 | lane exit-trap cluster that records TERM as exit 0 (the tracker ticket `5a0d92d`, the tracker ticket `c2adb02`) | 3 | owed probe 2, spec:792-795 | IN (ship 1 already names it) | - | - |
| 4 | published artifact / backup coverage | 4 | spec:546 | OUT: N/A; no artifact is published, and harness backups are covered | - | - |
| 5 | half-applied `source add` / `source remove`, with no atomic order or re-run rule | 5 | spec:566,607-610 (COMP-12) | IN | - | - |
| 6 | the ship 2 proof needs a real `sources: required` program, sized against the 3 KB cap (0 of 85 manifests have one) | 6 | Unverified 6, spec:810 | PROBE (U-1) | - | - |
| 7 | erasure audit across every copy of source text | other | COMP-5 / unit F-5 | PROBE (U-1) | - | - |

### Unknowns
| U-ID | Claim | Why unproven | Probe | Time-box | Blocks ship |
|---|---|---|---|---|---|
| U-1 | Source packs fit the 3 KB knowledge cap. `source remove` erases every copy: decision quotes, outfiles, commit records, shadow and drill files, transcripts. The Codex lane sandbox cannot read `programs/sources/`. | No program carries `sources: required` (0 of 85, probed 2026-12-01). The copy list was never enumerated. The Codex sandbox read was never probed. | Size one real source-dependent program's material against the cap. Drive one private source through ingest, judgment, ask and `source remove`, then `grep -rl` its distinctive phrase under `~/.claude/orchestrator` (expect 0). Have a Codex lane `cat` a body path (expect refused). | 4h | ship 2 |
| U-2 | `claude -p` resolves and authenticates from the installed LaunchAgent. A per-process `CLAUDE_CODE_OAUTH_TOKEN` overrides the stored login. A real cap envelope carries a parseable reset time. Failover completes the claim once on the second label. `--max-budget-usd` is enforced under a subscription. | The LE-1 precedent's PATH resolves NOT-FOUND. Owed probe 1 needs a minted token, which is a human step. No cap envelope has been captured. Peak context is unproven (LE-6). | From the installed agent, run `claude --version`, then one tick on the terminal login. Send one request per keychain label and record the redacted request ids. Capture one real limit response and its classification. Run controls for auth failure, tool denial, and turn and dollar exhaustion. | 1 day | ship 1 (launchd leg); ship 2 (token and failover legs) |
| U-3 | `dontAsk` behaviour outside the empty cwd: whether listed artifact reads (`git -C`, `gh --repo`) run; whether an unlisted read outside the cwd (`cat ~/.claude/...`, credential paths) is auto-run; whether a path-scoped `Read` deny holds; whether the CLI scrubs auth vars from tool subprocesses. | Probe 3 ran only inside the empty cwd (`git log` exited 128). Owed probe 5 has not run. | Extend probe 3: artifact reads against a real worktree, `cat` of a file under `~/.claude`, `echo $CLAUDE_CODE_OAUTH_TOKEN`, `export -p`, and a path-scoped `Read` deny. Expect the deny set to hold, and record the CLI version. | 2h | ship 1 |

### Founder decisions owed
| D-ID | Decision | Recommended answer | Blocks |
|---|---|---|---|
| D-1 | Who executes the merge after the founder answers a parked merge ask (F-8)? | The Overseer session runs the repo's merge verb after `decide.py answer` and records the founder's quote on the row. Ticks and the pump never merge. | ship 1 finish line; spec merge |
| D-2 | Do lanes receive the injected `setup-token` (F-25, Sec-3)? | No. Only ticks get the injected token, and lanes keep the terminal login. Correct the Decision 4 sentence to match Decision 1. | ship 2 |
| D-3 | Which file owns account order: `tick-accounts.json` or the live `preferred-claude-account` (F-44)? | `tick-accounts.json` absorbs the preference, with the preferred label first. Delete the separate preflight and the file in ship 2, so one owner remains. | ship 2 |
| D-4 | Must the pilot repo have required CI checks (F-43)? | Yes. The pilot filter requires a repo with required checks, and the finish line names at least one successful check run on the PR head. | ship 1 pilot selection |
| D-5 | Accept the same-uid residual on founder and decider authority once the mitigations are in (F-13)? | Yes, with the mitigations: the verbs refuse under lane env, lanes launch with `--disallowedTools` for the founder and decider verbs, and Overseer verdicts are pump-applied effects from pump-created claims. The spec states the residual. | ship 1 |
| D-6 | Is the interactive `/program` tick's tool boundary advisory, with `close` as the enforced boundary (F-30)? | Yes. `/program` writes the same claim file that `tick_context()` reads, `close` is the enforced boundary, and the spec says so. | ship 1 |
| D-7 | Does fleet adoption gate on receipts beyond the calendar (F-6, codex-frontier)? | Yes. The fleet deletion waits on three receipts. First, a recovery drill: adopt, release and re-adopt with a pending ask, a decided admission and an in-flight lane. Second, one source-dependent program measured. Third, cost paired with outcomes against thresholds fixed before reading. | ship 3 |

### Carried obligations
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
