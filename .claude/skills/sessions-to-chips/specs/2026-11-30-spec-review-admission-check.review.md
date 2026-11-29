## Spec Review — Final Report

### Spec: 2026-11-30-spec-review-admission-check.md
### Profile: light (tier light) — runtime path: none — dropped lanes: 21 lanes, each SKIPPED (gate: reason as listed in the Lane manifest below)
### Lane plan: tier light (profile light) — planned 3 lanes (2 Codex), ran 3 (2 Codex); advisory budget: max 4 lanes / 2 Codex, token ceiling 2000000, falsifier scope off. Manifest files: .claude/skills/spec-review/lanes.json.
- spend: 5568083 tokens (Claude 5071088, Codex 496995) = 2.784x the 2000000 ceiling; CEILING REACHED; STOP LAUNCHING NEW LANES (>= 1.5x): not launched: nothing pending
- codebase-verifier: tier light default set
- edge-case-miner: tier light default set
- codex-frontier: tier light default set

### Lane manifest
| Lane | Status | Agent / model |
|---|---|---|
| codebase-verifier | run | codex-dispatch / gpt-6-sol |
| edge-case-miner | run | general-purpose / opus |
| codex-frontier | run | codex-dispatch / gpt-6-astra |
| completeness-reviewer | SKIPPED (gate: not in tier light (profile light)) | - |
| architecture-auditor | SKIPPED (gate: not in tier light (profile light)) | - |
| adr-auditor | SKIPPED (gate: adrTouched not fired (No ADR or invariant is added or changed.)) | - |
| legal-auditor | SKIPPED (gate: cynap-only lane, repo keel is not a cynap repo) | - |
| cutover-architect | SKIPPED (gate: cutover not fired (Additive gate; the one deletion is a CLI flag replaced in the same commit, with no backfill, dual-run or flag flip.)) | - |
| runtime-wiring | SKIPPED (gate: runtimeWiring not fired (No deployed function. One optional local env var for tests, read by a local script.)) | - |
| provider-fit-auditor | SKIPPED (gate: not in tier light (profile light)) | - |
| security-miner | SKIPPED (gate: security not fired (No credential or table. The requester-session check is a mistake guard on a local file, stated as not a forgery defense.)) | - |
| observability-auditor | SKIPPED (gate: not in tier light (profile light)) | - |
| live-evidence-auditor | SKIPPED (gate: liveSurface/externalShape not fired (Harness tooling only: local skill scripts; no handler, queue, webhook, billing or auth surface.; All shapes are local files and a local subprocess the tests instantiate.)) | - |
| performance-architect | SKIPPED (gate: liveSurface not fired (Harness tooling only: local skill scripts; no handler, queue, webhook, billing or auth surface.)) | - |
| operator-plane-architect | SKIPPED (gate: cynap-only lane, repo keel is not a cynap repo) | - |
| dependency-currency | SKIPPED (gate: dependencyChange not fired (Standard library only.)) | - |
| system1-elevation | SKIPPED (gate: decisionSurface not fired (The gate only reads a verdict an LLM session (the Overseer) already made; the fast path is left out.)) | - |
| spec-drift-scout | SKIPPED (gate: not in tier light (profile light)) | - |
| critic-hotfix | SKIPPED (gate: not in tier light (profile light)) | - |
| codex-standard | SKIPPED (gate: not in tier light (profile light)) | - |
| codex-adversarial | SKIPPED (gate: not in tier light (profile light)) | - |
| codex-research | SKIPPED (gate: not in tier light (profile light)) | - |
| fable-frontier-judge | SKIPPED (gate: not in tier light (profile light)) | - |
| critic-adversarial | SKIPPED (gate: codex-adversarial produced its artifact) | - |
| critic-frontier | SKIPPED (gate: codex-frontier produced its artifact) | - |

Investigation Workflow: SKIPPED (gate: no investigation Workflow ran at tier light).

### Falsifier wave: 0 dispatched over 0 CRITICAL/MAJOR — 0 REFUTED, 0 SURVIVES.
Falsifier scope at tier light is off, so no finding was falsified. Every CRITICAL/MAJOR id below carries SURVIVES with a "not falsified at tier light" note. F-9 stays CRITICAL (no REFUTED verdict, so no downgrade).

### Codex Standard Verdict: SKIPPED (gate: not in tier light)
### Codex Adversarial Verdict: SKIPPED (gate: not in tier light)
### Codex Research Verdict: SKIPPED (gate: not in tier light)
### Codex Frontier (Astra) Verdict: approve-with-changes
### Investigation Verdict: skipped (no investigation Workflow ran at tier light)
### Spec Drift Verdict: SKIPPED (gate: not in tier light)

Lane verdicts: codebase-verifier 17 VALID / 0 PHANTOM references, 4 BROKEN reuse claims, 6 under-scoped seams; edge-case-miner REVISE; codex-frontier approve-with-changes.

### Consensus Issues (2+ reviewers)
1. [F-9] [CRITICAL] SURVIVES (not falsified at tier light: corroborated by lane codex-frontier) — Later stages do not require a successful prepare. `load_state` defaults to `{}`, `finish-prepare` falls back to all planned labels, and stale dispatch artifacts (Why Workflow prompt path, Codex `extract.tsv`/`plan.tsv`) stay reusable. Astra ran `finish-prepare` with no `state.json`: exit 0, 2 Claude + 2 Codex lanes. — flagged by: codebase-verifier (CB-5), codex-frontier (AST-6)
   File: spec-review/scripts/stage.py:53-55, 361-403, 436-450; run_dir.py:629-652; run-codex-lanes.sh:70-82
   Recommendation: Persist a stop that supersedes earlier passes, invalidate prompt and launch artifacts on stop, require a matching successful `prepare` before `finish-prepare`, reject stale `why-gate --check`. Test a previously runnable dir stopped at each checkpoint. Scope the guarantee to the supported skill flow.
2. [F-4] [MAJOR] SURVIVES (not falsified at tier light: corroborated by lanes codebase-verifier, codex-frontier, edge-case-miner) — Verdict lookup and request filing are not atomic, and a second requester (or the same review under a new session id) seeing `pending` is never enrolled: no delivery, no appeal, and outside the self-admit guard. A verdict landing between `gate` and `request` opens a fresh pending id. — flagged by: codebase-verifier (CB-8), codex-frontier (AST-7), edge-case-miner (EC-4)
   File: sessions-to-chips/scripts/admit.py:137-169, 185-213, 258-262
   Recommendation: Resolve the verdict and conditionally file-or-join under the existing ledger lock. Always call `request` in `pending`/`timed-out`; receipt records `joined`. Test both orderings.
3. [F-1] [MAJOR] SURVIVES (not falsified at tier light: corroborated by lanes codebase-verifier, edge-case-miner) — A standing census `ruled: park/kill` prints `admit.py appeal --id`, which always refuses (census rows have no requester; `ruled` is not an appealable state). 28 live census parks are exposed; §10 coverage count is also wrong (36 admits, 28 parks, 1 excluded `burn`). — flagged by: codebase-verifier (CB-9), edge-case-miner (EC-1)
   File: sessions-to-chips/scripts/admit.py:258-277; admit_schema.py:218
   Recommendation: For a standing park/kill print the founder-override line plus `revisit_when`; print `appeal` only for an Overseer parked/killed/amended id the caller requested. Correct §10 counts.
4. [F-2] [MAJOR] SURVIVES (not falsified at tier light: corroborated by lanes codex-frontier, edge-case-miner) — Override via `ruling --id` on a census id flips the whole item's verdict. Astra applied the row in memory to `adm-20261129-064`: a parked census ticket moved from `census / park / PARKED` to `census / admit`, losing rank and revisit condition. — flagged by: edge-case-miner (EC-2), codex-frontier (AST-1)
   File: sessions-to-chips/scripts/admit.py:311-340, 487-505
   Recommendation: Write to an existing id only when it is a non-withdrawn `review` id; otherwise `ruling --new --kind review` citing the census id. Prove the review proceeds and the census item stays in `rulings --rank PARKED`.
5. [F-5] [MAJOR] SURVIVES (not falsified at tier light: corroborated by lanes codex-frontier, edge-case-miner) — One review admit per ticket authorizes every later review forever; `ceiling.expires` is unread. Two independent run dirs can spend the same one-review authorization (one live admit covers one critical review). — flagged by: edge-case-miner (EC-5), codex-frontier (AST-2)
   File: sessions-to-chips/scripts/admit_schema.py:80-89
   Recommendation: State the scope (one review per spec path, or all reviews until superseded); honor `ceiling.expires`; name the executing run in the receipt and route other requesters to its result.
6. [F-6] [MAJOR] SURVIVES (not falsified at tier light: corroborated by lanes codebase-verifier, edge-case-miner) — Re-applying the ceiling at prepare overwrites `plan.pre-ceiling.json`, so lanes cannot be restored after an override or superseded amend; clamps compound; the in-memory plan passed to `build_delta` is not refreshed. — flagged by: edge-case-miner (EC-6), codebase-verifier (CB-7)
   File: spec-review/scripts/stage.py:238-279, 409-433; run_dir.py:540-543
   Recommendation: `apply_ceiling` always starts from `plan.pre-ceiling.json` and never overwrites it; a no-ceiling verdict restores it; prepare consumes the newly resolved plan; a stop at prepare is final for the run dir.
7. [F-8] [MAJOR] SURVIVES (not falsified at tier light: corroborated by lanes codebase-verifier, edge-case-miner) — The launcher supplies neither the Trigger (`inputs/context.md` is written in Step 2, after Why) nor requester identity/runtime at the first checkpoint. Empty `$CLAUDE_SESSION_ID` (Codex path) makes `request` refuse: `no requester identity: pass --program or --session`. Codex rollout ids are not routable for delivery. — flagged by: edge-case-miner (EC-8), codebase-verifier (CB-4)
   File: sessions-to-chips/scripts/admit.py:125-135, 201-213; spec-review/scripts/stage.py:389; spec-review/SKILL.md:21-32
   Recommendation: Write and validate the Trigger before either checkpoint; move the Workflow copy before first use; name the requester and return route per runtime; an empty identity is `refused: no requester identity`.
8. [F-10] [MAJOR] SURVIVES (not falsified at tier light: corroborated by lanes codebase-verifier, codex-frontier) — The printed override/retry loses the review inputs (ticket, track, root, spec, prior); `admission.json` is overwritten each call, destroying pending/override proofs; stopped runs are not archived (`report-check` archives only successes). — flagged by: codebase-verifier (CB-6), codex-frontier (AST-9, AST-10)
   File: spec-review/scripts/stage.py:389-403, 409-431, 793-829, 858-873; run_dir.py:540-543
   Recommendation: Append each check to a durable per-run history (checkpoint, decision-row identity, requester, spec/plan fingerprints, deadline, override source); save retry inputs on first stop; print one `stage.py admission-resume --run` command.
9. [F-13] [MAJOR] SURVIVES (not falsified at tier light: corroborated by lanes codebase-verifier, codex-frontier) — Fail-closed source classification is underspecified: the shared JSONL reader conflates missing and empty files; writer refusals arrive as `{"ok":false,"output":[...]}` on stdout with exit 1; malformed-row handling is undefined. — flagged by: codebase-verifier (CB-10), codex-frontier (AST-13)
   File: sessions-to-chips/scripts/jsonl_ledger.py:50-75; admit.py:712-715
   Recommendation: Explicit outcomes: `skipped` (no admit.py, or no manifest and no ledger), `refused/ledger_missing`, `none` (readable empty), `refused/ledger_unreadable`, `refused/not_migrated`, `refused/malformed_rows`. Parse stdout JSON on every exit. Test the response and the absence of a write per refusal.
10. [F-14] [MAJOR] SURVIVES (not falsified at tier light: corroborated by lanes codebase-verifier, codex-frontier) — Both SKILL.md files must name the subprocess exception but Files lists only spec-review's; the sessions-to-chips launcher has 11 bytes of headroom; the spec-review launcher is already 16,956 bytes against 16,900 (`test_skill_byte_ratchet` fails on baseline). Neither discovery suite is green (sessions-to-chips: 569 run, 8 failures, 3 errors; spec-review: 157 run, 1 failure). — flagged by: codebase-verifier (CB-11), codex-frontier (AST-14)
   File: sessions-to-chips/scripts/test_skill_size.py:2-16; spec-review/scripts/test_skill_consistency.py:316-318; test_role_brief.py:224-227
   Recommendation: Add sessions-to-chips/SKILL.md to Files; fit both launcher edits within their ratchets; state the green criterion explicitly (see D-1).

### Codex-Only Findings (investigate — possible Claude blind spot)
Category: Implementation (codebase-verifier) / Risk (codex-frontier)
1. [F-11] [MAJOR] SURVIVES (not falsified at tier light: outside scope) — CB-1: `role_brief.py:362` still prints the manual review admission request with `--kind spec|review|build|burn`.
   File: sessions-to-chips/scripts/role_brief.py:362; admit.py:570
   Recommendation: Remove `review` from the generated manual instruction; keep it in the CLI and row schema for the automatic request.
2. [F-12] [MAJOR] SURVIVES (not falsified at tier light: outside scope) — CB-3: seven change-list files are churn hotspots (manager-contract.md 64, spec-review SKILL.md 24, test_run_dir.py 23, role.md 21, run_dir.py 19, reference.md 19, test_stage.py 11) with a repeat-fix cluster (`1e3396f`, `eb2bd42`, `b7617c7`, `ad6fbf0`, `116ad94`, `0b431b9`, `718e939`).
   Recommendation: Re-audit the premise that two checkpoints govern every supported start and resume (spec-review/LEARNINGS.md:98-107 escape ledger).
3. [F-15] [MAJOR] SURVIVES (not falsified at tier light: outside scope) — CB-12: reusing `plan_lanes` in the cap pass loses the light-runtime completeness floor (`floor`/`keepFrom` stripped from returned records), mishandles a now-invalid lower-tier drop (`drop … is not in tier light's set`), and saved `plan.scope` omits `specPaths`, so `path_floor_errors` silently passes.
   File: spec-review/scripts/run_dir.py:1195-1219, 1234-1288, 1310-1318
   Recommendation: Use the resolved manifest and the planner's full protection rule; normalize inapplicable drops with a recorded reason; re-run `spec_paths` on the authoritative spec at prepare.
4. [F-16] [MAJOR] SURVIVES (not falsified at tier light: outside scope) — AST-4: a smaller plan can pass acceptance without proving spend savings (a prior light review spent 5.03M against a 2M ceiling).
   Recommendation: During the bake record requested vs executed lanes, the floor that won, actual `lane-spend.json`, and request-to-resume time.
5. [F-17] [MAJOR] SURVIVES (not falsified at tier light: outside scope) — AST-3: a pending request can outlive stalled work with no visible owner or recovery event once the Overseer has aged out (`contact` suppresses the doorbell; 24h default deadline).
   Recommendation: Name the owner and recovery event at the stop; test the handoff (see F-20).
6. [F-18] [MAJOR] SURVIVES (not falsified at tier light: outside scope) — AST-5: one live ticket's explicit review authorization (row 72, opening subject `spec`) would be discarded by §3 and re-filed.
   Recommendation: Before cutover the Overseer records a linked `review` decision carrying those terms and publishes old id, new id and terms to the owning manager.
7. [F-19] [MAJOR] SURVIVES (not falsified at tier light: outside scope) — AST-8: an override must be attributable to a direct founder instruction approving this review and scope; `ruling` records the relay session but no origin.
   Recommendation: Operator rule plus receipt: durable session/turn reference and reason; explicit words required to lift a ceiling; a relayed quote alone leaves the run stopped.
8. [F-20] [MAJOR] SURVIVES (not falsified at tier light: outside scope) — AST-11: the full-window installed proof of cold Overseer recovery (quiet over three hours, `ledger-only` delivery) and exact-run resumption is still owed.
   Recommendation: Run the cold-path drive in Carried obligations (U-2).
9. [F-21] [MAJOR] SURVIVES (not falsified at tier light: outside scope) — AST-12 (with MINOR CB-2): the approved subprocess exception is not recorded at `AGENTS.md:57-58`; the phase 1 §2 designation promise (`2026-11-29-overseer-admission.md:91-97`) is not marked superseded; two residual `legal_lane` instructions remain; `adrTouched: false` conflicts with an invariant exception.
   Recommendation: Qualify AGENTS.md:57-58, amend phase 1 §2 and Later phases with a superseded mark, remove the `legal_lane` residue, reconcile `adrTouched`.

### Edge Cases (from Edge-Case Miner — semantic boundary enumeration)
| EC-ID | Entity / Operation | Boundary | Spec Coverage | Recommended Resolution | Severity |
|---|---|---|---|---|---|
| EC-1 | §4 standing census park/kill stop | Printed `appeal` always refuses (no requester; `ruled` not appealable) | MISSING | Print founder-override line plus `revisit_when`; appeal only for Overseer ids the caller requested | MAJOR — SURVIVES (not falsified at tier light: corroborated by lane codebase-verifier), unit F-1 |
| EC-2 | §8 override on a census id | `ruling --id` flips the whole item's verdict | MISSING | `ruling --new --kind review` unless the id is a non-withdrawn review id | MAJOR — SURVIVES (not falsified at tier light: corroborated by lane codex-frontier), unit F-2 |
| EC-3 | §8 override on a withdrawn review id | `ruling --id` refuses: `is withdrawn` | MISSING | Use `--new` when absent or withdrawn; `gate_view` returns `id: null` for a withdrawn latest id | MAJOR — SURVIVES (not falsified at tier light: outside scope), unit F-3 |
| EC-4 | §4 pending/timed-out, caller not yet a requester | Never enrolled: no delivery, no appeal, outside self-admit guard | IMPLICIT | Always call `request` in pending/timed-out; receipt records `joined` | MAJOR — SURVIVES (not falsified at tier light: corroborated by lanes codebase-verifier, codex-frontier), unit F-4 |
| EC-5 | Admission cardinality | One admit covers every later review; `ceiling.expires` unread | MISSING | State the scope; honor `ceiling.expires` | MAJOR — SURVIVES (not falsified at tier light: corroborated by lane codex-frontier), unit F-5 |
| EC-6 | prepare re-applies the ceiling | Overwrites `plan.pre-ceiling.json`; no restore; compounding clamps | MISSING | Always start from, never overwrite `plan.pre-ceiling.json`; restore on no-ceiling | MAJOR — SURVIVES (not falsified at tier light: corroborated by lane codebase-verifier), unit F-6 |
| EC-7 | Amend `changes` vs spec snapshot | Nothing proves changes were applied or which verdict governed the lanes | MISSING | Receipt records `decision_ts` and spec sha per checkpoint; reprint changes when the decision row differs | MAJOR — SURVIVES (not falsified at tier light: outside scope), unit F-7 |
| EC-8 | Empty `$CLAUDE_SESSION_ID` | `request` refuses; gate refused closed | MISSING | Name the fallback requester per runtime; state the refusal reason | MAJOR — SURVIVES (not falsified at tier light: corroborated by lane codebase-verifier), unit F-8 |
| EC-9 | §4a `--why-now` from `Trigger:` | Missing or over-200-char Trigger refuses the request | MISSING | Cut to 200 chars; fall back to "spec review of" the spec path | MINOR |
| EC-10 | §3 `spec:` relative-path key | Length cap, unnormalized paths, rename orphaning | MISSING | Normalize; hash over the cap; a renamed spec is a new key | MINOR |
| EC-11 | Overseer reviewing its own spec | Always times out to the founder | MISSING | One line in §6 saying so | MINOR |
| EC-12 | §3 rule 1 and `lanes_max: 0` | Ambiguous withdrawn resolution; `lanes_max: 0` unstated | IMPLICIT | "Latest-opened non-withdrawn review id"; `lanes_max: 0` runs protected lanes only | MINOR |

### Claude-Only Findings
1. [F-3] [MAJOR] SURVIVES (not falsified at tier light: outside scope) — edge-case-miner EC-3 — Override on a withdrawn review id dead-ends because `ruling --id` refuses withdrawn (admit.py:330-331). Fix per the EC-3 row.
2. [F-7] [MAJOR] SURVIVES (not falsified at tier light: outside scope) — edge-case-miner EC-7 — Amend changes are never bound to the spec snapshot or the governing verdict across checkpoints (`spec.snapshot.md` is captured at `cmd_init`, run_dir.py:543, after Why ran). Fix per the EC-7 row.

### Per-lane id ledger (every CRITICAL/MAJOR id, with verdict)
- CB-5 [CRITICAL] SURVIVES (not falsified at tier light: corroborated by lane codex-frontier) — F-9
- AST-6 [MAJOR] SURVIVES (not falsified at tier light: corroborated by lane codebase-verifier) — F-9
- CB-8 [MAJOR] SURVIVES (not falsified at tier light: corroborated by lanes codex-frontier, edge-case-miner) — F-4
- AST-7 [MAJOR] SURVIVES (not falsified at tier light: corroborated by lanes codebase-verifier, edge-case-miner) — F-4
- EC-4 [MAJOR] SURVIVES (not falsified at tier light: corroborated by lanes codebase-verifier, codex-frontier) — F-4
- CB-9 [MAJOR] SURVIVES (not falsified at tier light: corroborated by lane edge-case-miner) — F-1
- EC-1 [MAJOR] SURVIVES (not falsified at tier light: corroborated by lane codebase-verifier) — F-1
- AST-1 [MAJOR] SURVIVES (not falsified at tier light: corroborated by lane edge-case-miner) — F-2
- EC-2 [MAJOR] SURVIVES (not falsified at tier light: corroborated by lane codex-frontier) — F-2
- EC-3 [MAJOR] SURVIVES (not falsified at tier light: outside scope) — F-3
- AST-2 [MAJOR] SURVIVES (not falsified at tier light: corroborated by lane edge-case-miner) — F-5
- EC-5 [MAJOR] SURVIVES (not falsified at tier light: corroborated by lane codex-frontier) — F-5
- CB-7 [MAJOR] SURVIVES (not falsified at tier light: corroborated by lane edge-case-miner) — F-6
- EC-6 [MAJOR] SURVIVES (not falsified at tier light: corroborated by lane codebase-verifier) — F-6
- EC-7 [MAJOR] SURVIVES (not falsified at tier light: outside scope) — F-7
- CB-4 [MAJOR] SURVIVES (not falsified at tier light: corroborated by lane edge-case-miner) — F-8
- EC-8 [MAJOR] SURVIVES (not falsified at tier light: corroborated by lane codebase-verifier) — F-8
- CB-6 [MAJOR] SURVIVES (not falsified at tier light: corroborated by lane codex-frontier) — F-10
- AST-9 [MAJOR] SURVIVES (not falsified at tier light: corroborated by lane codebase-verifier) — F-10
- AST-10 [MAJOR] SURVIVES (not falsified at tier light: corroborated by lane codebase-verifier) — F-10
- CB-1 [MAJOR] SURVIVES (not falsified at tier light: outside scope) — F-11
- CB-3 [MAJOR] SURVIVES (not falsified at tier light: outside scope) — F-12
- CB-10 [MAJOR] SURVIVES (not falsified at tier light: corroborated by lane codex-frontier) — F-13
- AST-13 [MAJOR] SURVIVES (not falsified at tier light: corroborated by lane codebase-verifier) — F-13
- CB-11 [MAJOR] SURVIVES (not falsified at tier light: corroborated by lane codex-frontier) — F-14
- AST-14 [MAJOR] SURVIVES (not falsified at tier light: corroborated by lane codebase-verifier) — F-14
- CB-12 [MAJOR] SURVIVES (not falsified at tier light: outside scope) — F-15
- AST-4 [MAJOR] SURVIVES (not falsified at tier light: outside scope) — F-16
- AST-3 [MAJOR] SURVIVES (not falsified at tier light: outside scope) — F-17
- AST-5 [MAJOR] SURVIVES (not falsified at tier light: outside scope) — F-18
- AST-8 [MAJOR] SURVIVES (not falsified at tier light: outside scope) — F-19
- AST-11 [MAJOR] SURVIVES (not falsified at tier light: outside scope) — F-20
- AST-12 [MAJOR] SURVIVES (not falsified at tier light: outside scope) — F-21
- MINOR, not falsified and not carried: CB-2 (folded into F-21's fix), EC-9, EC-10, EC-11, EC-12.

### Resolved (non-issues after cross-checking)
- No finding was REFUTED (falsifier scope off at tier light).
- Reference integrity — resolved: codebase-verifier found 17 VALID / 0 PHANTOM references; `gate_view`, `admission_gate`, `apply_ceiling` and `test_admission_gate.py` are explicitly proposed additions.
- Reuse of derived state, ceiling schema and writer entry point — HOLDS: existing state precedence (withdrawal, appeal, ruling, verdict, timeout, pending), tier/lane field validation, and the four Overseer verbs converging on `decide` (admit_schema.py:79-89, 197-241; admit.py:221-255).
- Astra lane proof: light with no runtime path plans codebase-verifier, edge-case-miner, codex-frontier; with a runtime path it plans four by default. The planner is the right owner of floors (subject to F-15).

### Follow-on dispositions
completeness-reviewer SKIPPED at tier light (profile light), so no Follow-on Census ran; lane findings were checked for missing missions and each is carried IN-spec.

| # | Candidate | Class | Evidence | Disposition | Tracker | Trigger |
|---|---|---|---|---|---|---|
| 1 | one live ticket existing review-authorization reconciliation | missing mission | F-18 (lane findings; D-3) | IN | - | - |
| 2 | Cold-Overseer recovery of a stopped review | missing mission | F-20, F-17 (lane findings; U-2) | IN | - | - |
| 3 | Phase 1 superseded promise / subprocess invariant exception | missing mission | F-21 (lane findings; D-6) | IN | - | - |

### Unknowns
| U-ID | Claim | Why unproven | Probe | Time-box | Blocks ship |
|---|---|---|---|---|---|
| U-1 | Both discovery suites can be judged green for this change (F-14) | Baseline already red: sessions-to-chips 569 run, 8 failures, 3 errors; spec-review 157 run, 1 failure (`test_skill_byte_ratchet`, 16,956 vs 16,900) on Python 3.9.6 | `python3 -m unittest discover` in `sessions-to-chips/scripts` and `spec-review/scripts` on exact base and candidate with the same interpreter; diff failing test IDs and reasons; expect identical baseline IDs and every new admission test passing | 1h | admission-check build merge |
| U-2 | A stopped review is recovered and its exact run resumed when the Overseer is cold (F-17, F-20) | Only warm direct delivery and phase 1 startup recovery have been shown; `contact` suppresses the doorbell after ageing out | Installed drive: Overseer quiet over 3h; a second manager files a review; capture `ledger-only`, the id, the 24h deadline and the durable stop; record who triggers the next `/manager-role overseer`, who decides, who resumes the same run dir, and the delay | 4h | enforcement enablement |
| U-3 | A Codex-launched or session-less review has a routable requester identity (F-8) | `request` refuses with no identity; delivery resolves only `local_` ids or a CLI UUID in the Claude session index | Read-only probe on a scratch ledger copy: run `admit.py request` with empty `CLAUDE_SESSION_ID`, and with a Codex rollout id via `--session`; check the refusal text and whether `_deliver` resolves a route | 1h | admission-check build merge |

### Founder decisions owed
| D-ID | Decision | Recommended answer | Blocks |
|---|---|---|---|
| D-1 | Green-suite acceptance criterion given the red baseline (F-14, U-1) | Baseline parity: identical failing test IDs and reasons on base and candidate, every new admission test passes, and the spec-review launcher ratchet is brought under 16,900 in this change | spec merge |
| D-2 | Scope of one review admit (F-5) | One review per spec path; the receipt names the executing run, other requesters are pointed to its result, and `ceiling.expires` past today reads as `none` | spec merge |
| D-3 | Carry forward existing explicit review authorizations such as one live ticket row 72 (F-18) | Yes: before cutover the Overseer records a linked `review` decision with the same terms and notifies the owning manager; ordinary spec/build verdicts stay ineligible | enforcement enablement |
| D-4 | Override provenance (F-19) | Operator rule with receipt: the applying session must hold the direct founder turn, records a durable session/turn reference and reason, and lifting a ceiling needs explicit words; a relayed quote leaves the run stopped | spec merge |
| D-5 | Malformed ledger rows during enforcement (F-13) | `refused/malformed_rows` with the skipped count; keep phase 1's tolerant display reader for show and queue | spec merge |
| D-6 | Record the subprocess exception as an invariant change (F-21) | Qualify `AGENTS.md:57-58` and name it in both SKILL.md files under the existing founder approval; set `adrTouched` to reflect the invariant exception | spec merge |

### Carried obligations
| ID | Obligation | Proof | Owner | Close-by |
|---|---|---|---|---|
| F-9, CB-5, AST-6 | A stop at either checkpoint is authoritative: stale prompts and TSVs are invalidated, `finish-prepare` requires a matching successful `prepare`, stale `why-gate --check` is rejected | test: `test_admission_gate.py` case for a previously runnable run dir stopped at Why and at prepare, asserting `finish-prepare` refuses with absent or stopped state | - | - |
| F-4, CB-8, AST-7, EC-4 | Verdict read and file-or-join happen under one ledger lock; a second requester joins; answer-first returns the answer with no new pending id | test: `test_admit.py` race cases for both orderings plus a second-requester-in-pending enrollment case | - | - |
| F-1, CB-9, EC-1 | A standing census park/kill prints a working founder action and `revisit_when`, never `appeal`; §10 counts corrected | test: `test_admission_gate.py` census-park fixture asserts the printed next action and that no `appeal` line appears | - | - |
| F-2, AST-1, EC-2 | Override on a census stop opens a new review ruling citing the census id; the census item stays PARKED with its revisit condition | test: fixture asserts the review proceeds and `rulings --rank PARKED` still lists the census item | - | - |
| F-3, EC-3 | Override on an absent or withdrawn review id uses `--new` | test: withdrawn-latest-review fixture through the override path | - | - |
| F-5, AST-2, EC-5 | One-review admit scope enforced; `ceiling.expires` honored; executing run named | test: two run dirs on one ticket, the second is routed to the first's result; expired-ceiling fixture reads `none` | - | - |
| F-6, CB-7, EC-6 | `apply_ceiling` starts from and never overwrites `plan.pre-ceiling.json`; a no-ceiling verdict restores it; prepare consumes the resolved plan | test: amend-then-override sequence restores dropped lanes; plan.json and build_delta inventories match | - | - |
| F-7, EC-7 | Each checkpoint records `decision_ts` and spec sha; prepare reprints changed amend text; `plan.json.ceiling.from_id` names the governing verdict | test: supersede-between-checkpoints fixture asserts the reprint and the recorded ids | - | - |
| F-8, CB-4, EC-8 | Trigger written before the first checkpoint; requester identity and return route defined per runtime; empty identity yields `refused: no requester identity` | probe: U-3; test: empty-identity case asserts the named refusal | - | - |
| F-10, CB-6, AST-9, AST-10 | Durable per-run admission history appended at each checkpoint; one resume command restores ticket, track, spec, root, prior | test: stop, delete scratch, resume via `stage.py admission-resume`; pending and override records still readable after prepare | - | - |
| F-11, CB-1 | `role_brief.py` no longer prints a manual review request | test: `test_role_brief.py` header and ordering assertions (224-227) updated and asserting `review` is absent from the manual instruction | - | - |
| F-12, CB-3 | Two-checkpoint premise re-audited against every supported start and resume path in the hotspot files | probe: enumerate entry points in spec-review SKILL.md and stage.py against LEARNINGS.md:98-107 escapes; record the list in the build PR | - | - |
| F-13, CB-10, AST-13 | Machine-readable source outcomes and no write on any refusal | test: one case per outcome (`skipped`, `ledger_missing`, `none`, `ledger_unreadable`, `not_migrated`, `malformed_rows`) asserting the response and an unchanged ledger | - | - |
| F-14, CB-11, AST-14 | Both SKILL.md files name the exception within their ratchets; green criterion per D-1 | test: `test_skill_size.py` and `test_skill_byte_ratchet` pass; probe: U-1 | - | - |
| F-15, CB-12 | Cap pass keeps the light-runtime floor, normalizes invalid drops, re-runs `spec_paths` on the authoritative spec | test: runtime-path light plan capped at 3 and at 2 keeps completeness-reviewer, codebase-verifier, codex-frontier; a standard-only drop at light is normalized with a reason | - | - |
| F-16, AST-4 | Bake records requested vs executed lanes, winning floor, actual `lane-spend.json`, request-to-resume time | bake: first 5 gated reviews after enablement, measurements in each run's admission history | the build owner | 2026-12-14 |
| F-17, F-20, AST-3, AST-11 | Cold-Overseer recovery and exact-run resumption proven on the installed skills | drive: U-2 cold-path scenario with resolved skill paths and SHAs, session ids, row timestamps, delivery receipts and resumed plan | the build owner | 2026-12-07 |
| F-18, AST-5 | one live ticket's authorization carried forward as a linked review decision before cutover | drive: the Overseer records the linked decision; `admit.py show` on the new id lists the carried terms; the owning manager is notified | Overseer | 2026-12-07 |
| F-19, AST-8 | Override receipt carries the founder session/turn reference and reason | test: an override without a direct-turn reference leaves the run stopped; with it, the receipt fields are present | - | - |
| F-21, AST-12 | Exception recorded at AGENTS.md:57-58 and both SKILL.md files; phase 1 §2 promise marked superseded; `legal_lane` residue removed | test: `test_skill_consistency.py` green plus a `grep -n` probe in the build PR showing the qualified AGENTS.md line and no `legal_lane` instructions | - | - |
