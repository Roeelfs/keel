## Spec Review — Final Report

### Spec: 2026-11-29-overseer-admission.md
### Profile: standard (tier standard) — runtime path: harness tooling only (keel `sessions-to-chips` scripts, the manager role load, the local `index.state.html` page) — dropped lanes: architecture-auditor, provider-fit-auditor, observability-auditor, spec-drift-scout, critic-hotfix, codex-standard, codex-adversarial, codex-research, fable-frontier-judge each SKIPPED (gate: not in tier standard (profile standard)); adr-auditor SKIPPED (gate: adrTouched not fired); legal-auditor and operator-plane-architect SKIPPED (gate: cynap-only lane, repo keel is not a cynap repo); cutover-architect SKIPPED (gate: cutover not fired); runtime-wiring SKIPPED (gate: runtimeWiring not fired); security-miner SKIPPED (gate: security not fired); live-evidence-auditor SKIPPED (gate: liveSurface/externalShape not fired); performance-architect SKIPPED (gate: liveSurface not fired); dependency-currency SKIPPED (gate: dependencyChange not fired); system1-elevation SKIPPED (gate: decisionSurface not fired); critic-adversarial SKIPPED (gate: codex-adversarial produced its artifact); critic-frontier SKIPPED (gate: codex-frontier produced its artifact)
### Lane plan: tier standard (profile standard) — planned 4 lanes (2 Codex), ran 4 (2 Codex); advisory budget: max 11 lanes / 2 Codex, token ceiling 22000000, falsifier scope critical. Manifest files: .claude/skills/spec-review/lanes.json.
- spend: 5764491 tokens (Claude 5361627, Codex 402864) = 0.262x the 22000000 ceiling
- completeness-reviewer: tier standard default set
- codebase-verifier: tier standard default set
- edge-case-miner: tier standard default set
- codex-frontier: tier standard default set

### Lane manifest
| Lane | Status | Agent / model |
|---|---|---|
| completeness-reviewer | run | general-purpose / opus |
| codebase-verifier | run | codex-dispatch / gpt-6-sol |
| edge-case-miner | run | general-purpose / opus |
| codex-frontier | run | codex-dispatch / gpt-6-astra |
| architecture-auditor | SKIPPED (gate: not in tier standard (profile standard)) | - |
| adr-auditor | SKIPPED (gate: adrTouched not fired (No ADR or invariant is added or changed.)) | - |
| legal-auditor | SKIPPED (gate: cynap-only lane, repo keel is not a cynap repo) | - |
| cutover-architect | SKIPPED (gate: cutover not fired (Additive. The only rewrite is a one-time schema migration of 65 hand-written rows with a byte backup; no capability or contract owner is replaced.)) | - |
| runtime-wiring | SKIPPED (gate: runtimeWiring not fired (No deployed function and no new runtime-read env var, secret or URL.)) | - |
| provider-fit-auditor | SKIPPED (gate: not in tier standard (profile standard)) | - |
| security-miner | SKIPPED (gate: security not fired (No credential, table or authz surface; two local files under the user's own home directory.)) | - |
| observability-auditor | SKIPPED (gate: not in tier standard (profile standard)) | - |
| live-evidence-auditor | SKIPPED (gate: liveSurface/externalShape not fired (Harness tooling only: local scripts and a local HTML page; no handler, queue, webhook, billing or auth surface.; No vendor payload or managed-runtime shape is asserted; all shapes are local files the tests instantiate.)) | - |
| performance-architect | SKIPPED (gate: liveSurface not fired (Harness tooling only: local scripts and a local HTML page; no handler, queue, webhook, billing or auth surface.)) | - |
| operator-plane-architect | SKIPPED (gate: cynap-only lane, repo keel is not a cynap repo) | - |
| dependency-currency | SKIPPED (gate: dependencyChange not fired (Standard library only; no package, SDK or runtime version changes.)) | - |
| system1-elevation | SKIPPED (gate: decisionSurface not fired (The fast path is a deliberately deterministic rule; every miss already goes to an LLM session (the Overseer) by design.)) | - |
| spec-drift-scout | SKIPPED (gate: not in tier standard (profile standard)) | - |
| critic-hotfix | SKIPPED (gate: not in tier standard (profile standard)) | - |
| codex-standard | SKIPPED (gate: not in tier standard (profile standard)) | - |
| codex-adversarial | SKIPPED (gate: not in tier standard (profile standard)) | - |
| codex-research | SKIPPED (gate: not in tier standard (profile standard)) | - |
| fable-frontier-judge | SKIPPED (gate: not in tier standard (profile standard)) | - |
| critic-adversarial | SKIPPED (gate: codex-adversarial produced its artifact) | - |
| critic-frontier | SKIPPED (gate: codex-frontier produced its artifact) | - |

Investigation Workflow: SKIPPED (gate: no investigation Workflow ran; no brief).

### Falsifier wave: 0 dispatched over 0 CRITICAL/MAJOR — 0 REFUTED, 0 SURVIVES.
### Codex Standard Verdict: SKIPPED (gate: not in tier standard)
### Codex Adversarial Verdict: SKIPPED (gate: not in tier standard)
### Codex Research Verdict: SKIPPED (gate: not in tier standard)
### Codex Frontier (Astra) Verdict: approve-with-changes
### Investigation Verdict: skipped (no investigation Workflow ran)
### Spec Drift Verdict: SKIPPED (gate: not in tier standard)

Raw counts across the four envelopes: 0 CRITICAL, 35 MAJOR, 26 MINOR. Falsifier scope at tier standard is CRITICAL only and there were no CRITICALs, so the wave dispatched nothing. Every MAJOR below carries SURVIVES with the "not falsified at tier standard" note. All 35 MAJOR ids merge into 19 units F-1 to F-19.

### Consensus Issues (2+ reviewers)
1. [F-1] [MAJOR] `_CoordLock` has five call sites, not two; the extraction must keep reentrant nested appends and graph-before-coordination lock order — flagged by: completeness-reviewer (COMP-7), codebase-verifier (CB-1). Verdict: SURVIVES (not falsified at tier standard: corroborated by lane codebase-verifier)
   Codex confidence: high (AST census plus mocked lock-order probe) | File: `scripts/coordinate.py:101,561,618,636,697`; nested re-entry via `_row -> append_row` at `coordinate.py:544-549`
   Recommendation: §1 names all five acquisitions (`append_row`, `own`, `ask`, `answer`, `takeover`), requires one re-entrancy registry keyed by lock path, and preserves the order graph acquire -> coordination acquire -> transfer -> append -> coordination release -> graph release. Add a lock-order assertion test beside `test_19_resolve_returns_one_session_or_why`.
   - COMP-7 [MAJOR] SURVIVES (not falsified at tier standard: corroborated by lane codebase-verifier)
   - CB-1 [MAJOR] SURVIVES (not falsified at tier standard: corroborated by lane completeness-reviewer)
2. [F-2] [MAJOR] The claim that the manifest is later edited only via `work_state.py`/`coordinate.py` is false: role load (`claim_owner`) rewrites manifest identity, and the proposed `map.issue` lacks snapshot and armed-wake setup — flagged by: completeness-reviewer (COMP-8), codebase-verifier (CB-7). Verdict: SURVIVES (not falsified at tier standard: corroborated by lane codebase-verifier)
   Codex confidence: high | File: `scripts/role_brief.py:450-485`; `scripts/work_state_sources.py:81-100`; `references/manager-contract.md:207-228`
   Recommendation: §7 names `role_brief.claim_owner` (rewrites `manager_session`, `updated_at`) and contract-permitted hand edits as manifest writers. Supply `snapshot_cmd` (and `snapshot_cwd`) for the map, or drop retained wake step 8's snapshot dependency.
   - COMP-8 [MAJOR] SURVIVES (not falsified at tier standard: corroborated by lane codebase-verifier)
   - CB-7 [MAJOR] SURVIVES (not falsified at tier standard: corroborated by lane completeness-reviewer)
3. [F-4] [MAJOR] The 4 KiB role-block budget contradicts the uncut Overseer queue and uncapped one-line strings; Overseer wake output and ack versioning are unspecified — flagged by: edge-case-miner (EC-9), codex-frontier (AST-11), codebase-verifier (CB-8). Verdict: SURVIVES (not falsified at tier standard: corroborated by lanes codex-frontier, codebase-verifier)
   Codex confidence: high | File: `scripts/role_brief.py:52,67-71,363-425`
   Recommendation: make 4 KiB a normal-load target with an explicit overflow rule: every actionable id prints as one fixed-width line (`id kind ticket track age`, `what` cut to 80 chars) and an overrun is reported, not cut. Cap one-line strings at validation (about 200 chars). Add `overseer.md` to `role_sources()` so its duties change the ack version, and say how the Overseer's substituted wake steps print. Time `admissions_lines` alone with a monotonic clock (first call and warm) on the migrated ledger and on an overflow backlog; report whole-role time separately (it includes the 300 ms pipe settle).
   - EC-9 [MAJOR] SURVIVES (not falsified at tier standard: corroborated by lanes codex-frontier, codebase-verifier)
   - AST-11 [MAJOR] SURVIVES (not falsified at tier standard: corroborated by lanes edge-case-miner, codebase-verifier)
   - CB-8 [MAJOR] SURVIVES (not falsified at tier standard: corroborated by lanes edge-case-miner, codex-frontier)
4. [F-5] [MAJOR] `timed-out` has no trigger: the browser reloads a static payload, so an overdue request never moves to Needs you unless something renders; `build_overview` is a second `build_index` caller — flagged by: completeness-reviewer (COMP-9), codex-frontier (AST-10), codebase-verifier (CB-2, CB-9). Verdict: SURVIVES (not falsified at tier standard: corroborated by lanes codex-frontier, codebase-verifier)
   Codex confidence: high | File: `scripts/render_state.py:860-865`; `references/state-viewer/template.html:970-975,1005-1036`; `scripts/build_overview.py:68-83`
   Recommendation: put each unanswered request's absolute deadline in the payload; the viewer places overdue requests in Needs you on load and on its existing clock (respecting busy/pause, catching up on resume). CLI and page agree at the boundary. Test by advancing the clock across a deadline with zero writes. Name `build_overview` as a `build_index` consumer and keep it inside the 250 ms budget. The template is a hotspot (11 commits in two months; fixes `464cc45`, `65009dc`, `e88df61`), so re-audit the reload premise.
   - COMP-9 [MAJOR] SURVIVES (not falsified at tier standard: corroborated by lanes codex-frontier, codebase-verifier)
   - AST-10 [MAJOR] SURVIVES (not falsified at tier standard: corroborated by lanes completeness-reviewer, codebase-verifier)
   - CB-2 [MAJOR] SURVIVES (not falsified at tier standard: corroborated by lanes completeness-reviewer, codex-frontier)
   - CB-9 [MAJOR] SURVIVES (not falsified at tier standard: corroborated by lanes completeness-reviewer, codex-frontier, edge-case-miner)
5. [F-7] [MAJOR] The shared coordination reader hides file I/O errors (a mocked permission error returned `([], 0)`); there is no source-error result and writes are not blocked on incomplete reads — flagged by: codebase-verifier (CB-5), codex-frontier (AST-6). Verdict: SURVIVES (not falsified at tier standard: corroborated by lane codex-frontier)
   Codex confidence: high (mocked probe) | File: `scripts/coordinate.py:107-123,152-163`
   Recommendation: the extracted reader returns rows, skipped count and a source-error. Zero-length read = empty; ENOENT = empty; any other open/read failure (including mid-read) = unknown, shown on the page and marking the role load degraded. State-dependent ledger writes refuse on an incomplete read. `coordinate.read_rows` stays a wrapper returning today's `(rows, bad)`. Test empty, malformed, missing and failed-mid-read.
   - CB-5 [MAJOR] SURVIVES (not falsified at tier standard: corroborated by lane codex-frontier)
   - AST-6 [MAJOR] SURVIVES (not falsified at tier standard: corroborated by lane codebase-verifier)
6. [F-8] [MAJOR] Verdict routing and requester dedup: a second requester is dropped (no row, no doorbell, no appeal), folded terminal managers are missed, and the origin is not preserved — flagged by: codebase-verifier (CB-6), edge-case-miner (EC-4), codex-frontier (AST-9). Verdict: SURVIVES (not falsified at tier standard: corroborated by lanes codebase-verifier, codex-frontier)
   Codex confidence: high | File: `scripts/coordinate.py:188-198,226-243,608-632`; `specs/2026-11-17-folded-mission-survives.md:63-80`
   Recommendation: preserve the origin on the row and resolve `World.owner(origin)` before `contact`; project `mine` and appeal eligibility across `World.members(terminal)`. A missing or cyclic owner gives a visible routing problem and ledger-only delivery. Dedup per (ticket, kind, requester): another requester appends a row naming itself on the open id, and delivery and appeal fan out to every requester. The dedup reply re-prints the Overseer doorbell payload, as `coordinate.ask` does. Test a request from A, an A -> B -> C fold, and delivery to C.
   - CB-6 [MAJOR] SURVIVES (not falsified at tier standard: corroborated by lanes edge-case-miner, codex-frontier)
   - EC-4 [MAJOR] SURVIVES (not falsified at tier standard: corroborated by lanes codebase-verifier, codex-frontier)
   - AST-9 [MAJOR] SURVIVES (not falsified at tier standard: corroborated by lanes codebase-verifier, edge-case-miner)
7. [F-9] [MAJOR] Ruling authority is undefined: `ruling` has no actor rule (any session can write `decided_by: founder`), the Overseer may re-decide answered or timed-out ids, and timeout/appeal ownership is unclear — flagged by: completeness-reviewer (COMP-4), edge-case-miner (EC-7), codex-frontier (AST-3). Verdict: SURVIVES (not falsified at tier standard: corroborated by lanes edge-case-miner, codex-frontier)
   Codex confidence: high | File: Spec §2 writer rules (lines 88-92, 69), §9 line 267
   Recommendation: one decision owner per state under the ledger lock: the Overseer decides `pending`; the founder owns `appealed` and `timed-out`. Each request carries an absolute deadline so a later week edit cannot move authority. `ruling` requires `--quote` and records the relay session plus a durable pointer to the founder's turn. An Overseer verdict on an already-answered id refuses unless `--supersede "why"` is given. Privileged verbs check the runtime session against the founder-approved Overseer designation (see F-3), refusing with `not the Overseer session`.
   - COMP-4 [MAJOR] SURVIVES (not falsified at tier standard: corroborated by lanes edge-case-miner, codex-frontier)
   - EC-7 [MAJOR] SURVIVES (not falsified at tier standard: corroborated by lanes completeness-reviewer, codex-frontier)
   - AST-3 [MAJOR] SURVIVES (not falsified at tier standard: corroborated by lanes completeness-reviewer, edge-case-miner)
8. [F-11] [MAJOR] At the W48 -> W49 rollover (2026-11-30) every census ruling leaves the "this week" views; no standing-rulings view and no count proof reconciles the 65 seeded decisions — flagged by: edge-case-miner (EC-1), codex-frontier (AST-4). Verdict: SURVIVES (not falsified at tier standard: corroborated by lane codex-frontier)
   Codex confidence: high | File: `~/.claude/orchestrator/programs/admissions.jsonl:1-65` (all `ts` = 2026-11-29 = ISO 2026-W48 day 7)
   Recommendation: add a standing-rulings view grouped by `rank`, not week (`admit.py rulings [--rank ...]` and a page section). Rehearse the migration on a byte copy, reconcile every id, ticket, rank, verdict and revisit condition, and test both W48 and W49. Acceptance: after `--apply`, counts by rank read 36 NOW / 12 NEXT / 16 PARKED / 1 BURN, total 65, from both page and CLI.
   - EC-1 [MAJOR] SURVIVES (not falsified at tier standard: corroborated by lane codex-frontier)
   - AST-4 [MAJOR] SURVIVES (not falsified at tier standard: corroborated by lane edge-case-miner)

### Codex-Only Findings (investigate — possible Claude blind spot)
Category: Risk (from codex-frontier; codex-standard and codex-adversarial did not run at this tier)
1. [F-3] [MAJOR] A standing Overseer's lifecycle, designation and idle wake are not supplied by ordinary manager registration. Verdict: SURVIVES (not falsified at tier standard: outside scope)
   Body: after a successful batch the queue is empty and no decision is pending; the manager contract requires an armed or tracked wake for `WORKING` and the Stop guard checks it. A future doorbell is conditional: `contact` screens for presence, and an ended manager turn ages out of the holder window after three hours. The two-session acceptance keeps both managers warm and never exercises the quiet period. Loading the owner's own slug can re-point its manifest, so a manifest check after load is circular for actor identity.
   File: `scripts/program_family.py:32-33,175-183`; `scripts/coordinate.py:195-198,225-243`; `scripts/role_brief.py:52-53,428-447,450-485`; `references/manager-contract.md:207-234,289-295` | Confidence: high
   Recommendation: define a narrow message-driven idle state for this standing role, recognized by the Stop guard only when the queue read succeeded and no Overseer work remains (an explicit contract and guard change; no heartbeat, no fabricated DONE). Establish the designated Overseer session at a founder-approved bootstrap or handoff, independent of role load. Prove idle -> later request -> decision, including a request that went ledger-only after presence expired and is recovered on the next wake, and prove an unrelated role load cannot gain verdict authority.
   - AST-1 [MAJOR] SURVIVES (not falsified at tier standard: outside scope)
   - AST-7 [MAJOR] SURVIVES (not falsified at tier standard: outside scope)
   - AST-8 [MAJOR] SURVIVES (not falsified at tier standard: outside scope)
2. [F-17] [MAJOR] No measurement shows the advisory trial changes work or saves manager attention. Verdict: SURVIVES (not falsified at tier standard: outside scope)
   Body: every spec, review and build prompts a request (census admits included) and every manager reloads the weekly list. A delivered exchange proves transport, not that ranking changed work.
   File: Spec lines 115-123, 230-248, 324-326, 363-365 | Confidence: medium
   Recommendation: at the first founder-triggered weekly review, report from existing rows: request count, time to first verdict, amend/park/kill counts and timeouts; sample the requester's next action after a changed verdict. No token accounting.
   - AST-2 [MAJOR] SURVIVES (not falsified at tier standard: outside scope)
3. [F-18] [MAJOR] The phase plan and the the phase 1 ticket ticket body are not reconciled with the founder's later decision to cut the fast path. Verdict: SURVIVES (not falsified at tier standard: outside scope)
   Body: the plan still places the fast path in phase 1 and the role-load print in phase 3; the Linear body still includes the fast path.
   File: Plan §11, Plan lines 79, 148-158 | Confidence: high
   Recommendation: amend the plan (phase 2 gets rule admission, exemptions, lane accounting and the spec-review gate; drop the role-load print from phase 3) and comment on the phase 1 ticket. Docs-only; see Follow-on row 7.
   - AST-5 [MAJOR] SURVIVES (not falsified at tier standard: outside scope)
4. [F-19] [MAJOR] No installed-path receipt covers role ack, persisted rows, delivery and the live index view. Verdict: SURVIVES (not falsified at tier standard: outside scope)
   Body: role skill roots resolve to the canonical keel checkout, not the feature worktree; the role-version hash covers role sources only, not `admit.py` or the template. The predecessor's 0.10 s / 1,823 B measurement (an earlier) measured `peers`, not this block, and ran from the worktree.
   File: `scripts/role_brief.py:67-89,107-113,580-585`; `docs/cross-runtime-skills.md:3-5,28` | Confidence: high
   Recommendation: one receipt on the phase 1 ticket, run through the canonical installed symlink after merge and pull: full session ids, resolved skill dir, clean commit SHA, successful role ack, one admission id correlated with both persisted rows, both message receipts (sender and recipient), the requester's next verdict-bearing role load, and the same index tab before and after. Any worktree run is labelled rehearsal.
   - AST-12 [MAJOR] SURVIVES (not falsified at tier standard: outside scope)

### Edge Cases (from Edge-Case Miner — semantic boundary enumeration)

| EC-ID | Entity / Operation | Boundary | Spec Coverage | Recommended Resolution | Severity |
|---|---|---|---|---|---|
| EC-1 | Census rulings across W48 -> W49 | all 65 drop out of "this week"; no rank view | MISSING | standing-rulings view by rank; 36/12/16/1 = 65 acceptance (F-11) | MAJOR — SURVIVES (not falsified at tier standard: corroborated by lane codex-frontier) |
| EC-2 | `rank` on surfaces | NEXT and PARKED parks render identically; Overseer parks cannot carry rank | MISSING | carry `rank` in `page_model.parked`, `decided_week`, `mine`; sort NEXT first; state whether Overseer parks may set rank (F-15) | MAJOR — SURVIVES (not falsified at tier standard: outside scope) |
| EC-3 | Seed migration vs early writer | one `request` before `--apply` -> migrate-seed refuses forever, 65 rows skipped | MISSING | writer verbs refuse while verb-less rows exist, or migrate only verb-less rows (F-12) | MAJOR — SURVIVES (not falsified at tier standard: outside scope) |
| EC-4 | Duplicate request from a second program | second requester gets no row, doorbell or appeal | MISSING | dedup per requester; fan-out; re-print payload (F-8) | MAJOR — SURVIVES (not falsified at tier standard: corroborated by lanes codebase-verifier, codex-frontier) |
| EC-5 | Dedup key vs other open states | `appealed`/`admitted` re-request opens new id; track ignored | IMPLICIT | state full key; print `track differs` | MINOR |
| EC-6 | Stale render overwrites newer | out-of-order `write_index` shows Pending after a verdict | MISSING | ledger generation stamp; skip older writes or write under the lock (F-6) | MAJOR — SURVIVES (not falsified at tier standard: corroborated by lane codebase-verifier) |
| EC-7 | Overseer re-decides / two Overseers | last verdict wins; split brain after account switch | MISSING | `--supersede`; session check against designation (F-9) | MAJOR — SURVIVES (not falsified at tier standard: corroborated by lanes completeness-reviewer, codex-frontier) |
| EC-8 | Needs-you and parked accumulation | no withdraw; timed-out ids pile up | MISSING | `admit.py withdraw --id` (requester only) or Overseer closes queue each wake (F-10) | MAJOR — SURVIVES (not falsified at tier standard: outside scope) |
| EC-9 | Uncut queue vs 4 KiB | about 25 open ids exceed 4 KiB; uncapped strings | MISSING | fixed-width lines, overflow rule, string cap (F-4) | MAJOR — SURVIVES (not falsified at tier standard: corroborated by lanes codex-frontier, codebase-verifier) |
| EC-10 | Doorbell for a census id | ruling pings the drafting session | MISSING | deliver to programs whose bindings hold the ticket, else ledger-only | MINOR |
| EC-11 | One ticket, many ids | no per-ticket effective verdict | IMPLICIT | group by ticket, newest answered is current | MINOR |
| EC-12 | Ticket/track identity | case/whitespace variants; unknown track accepted | MISSING | normalize ticket; state track check vs week file | MINOR |
| EC-13 | One-line strings and quote | empty, whitespace, CR/LF pass | MISSING | `validate_row` refuses them and over-cap values | MINOR |
| EC-14 | Empty requester identity | `session: ""` with no program matches anyone | MISSING | refuse `no requester identity` | MINOR |
| EC-15 | `--program` slug on request | unchecked slug -> permanent ledger-only | MISSING | refuse `no program` as `coordinate.ask` does | MINOR |
| EC-16 | Overseer-verb permission | literal `--program overseer` is the only gate | IMPLICIT | session check (same as EC-7) | MINOR |
| EC-17 | Answer window and week boundary | window edits flip states retroactively; UTC week | IMPLICIT | state retroactivity; show stale week; name UTC | MINOR |
| EC-18 | Random id collision | no uniqueness check; clock unstated | MISSING | generate under lock, retry on hit, UTC date | MINOR |
| EC-19 | Replayed verdict | duplicate decision rows | MISSING | identical verdict writes nothing, re-prints payload | MINOR |
| EC-20 | Migration half-applied | validate after replace | IMPLICIT | validate in memory before `os.replace`; guard stale `.pre-migrate` | MINOR |
| EC-21 | Contradictory week file | duplicate tickets, NOW+burn overlap, out-of-range week | MISSING | refuse duplicates and non-current/next week; record approval quote | MINOR |
| EC-22 | Absent ledger or week file | neither unknown nor empty | IMPLICIT | absent ledger = empty; only non-ENOENT `OSError` = unknown | MINOR |
| EC-23 | Claims and leases | none in phase 1 | N/A | none | MINOR |

### Claude-Only Findings
1. [F-6] [MAJOR] edge-case-miner (EC-6) — an out-of-order `write_index` lets a stale Pending page overwrite a newer snapshot; `generated_at` is the stale writer's own clock, so the page cannot reveal it (`render_state.py:672-685,860-865`, `state_index.py:183`). Fix: stamp the payload with a ledger generation read under the lock, show `ledger @ row N`, and skip a write whose generation is lower than the on-disk page's, or build and write under `admissions.jsonl.lock`. codebase-verifier CB-9 independently names the same overwrite. Verdict: SURVIVES (not falsified at tier standard: corroborated by lane codebase-verifier)
   - EC-6 [MAJOR] SURVIVES (not falsified at tier standard: corroborated by lane codebase-verifier)
2. [F-10] [MAJOR] edge-case-miner (EC-8) — no withdraw verb, so timed-out and parked ids from finished or folded programs accumulate in Needs you and the uncut queue. Fix: `admit.py withdraw --id` (requester only, a decision-free terminal row, state `withdrawn`), or require the Overseer to close the queue every wake with Needs you age-sorted and counted. Verdict: SURVIVES (not falsified at tier standard: outside scope)
   - EC-8 [MAJOR] SURVIVES (not falsified at tier standard: outside scope)
3. [F-12] [MAJOR] edge-case-miner (EC-3) — one `request` before `migrate-seed --apply` makes the migration refuse forever ("any row has `verb`") while the 65 verb-less rows fail `validate_row` and are skipped. Fix: every writer verb refuses `ledger not migrated: run admit.py migrate-seed --apply` while a verb-less row exists, or migration treats "already migrated" as zero verb-less rows. codebase-verifier CB-10 (MINOR) asks for the same activation order. Verdict: SURVIVES (not falsified at tier standard: outside scope)
   - EC-3 [MAJOR] SURVIVES (not falsified at tier standard: outside scope)
4. [F-13] [MAJOR] completeness-reviewer (COMP-1, COMP-12) — the week file requires `current_step` on every line and a core `finish_line`, but no ruled source exists (`overseer.goal.md:22-24,47-50` lists steps as "Open, not yet ruled"; census `track_step` is null on all 65 rows). The spec both requires founder approval of shares before `week --set` and treats the Open Q4 default as taken, while the goal page says shares are not approved (`overseer.goal.md:5,49`). Fix: the first `week --set` waits for explicit founder approval of the drafted shares, steps and core finish line, recorded as a goal-page `Revised:` line and a `quote`; or make `current_step` optional / literal "not yet ruled" until then. See D-1. Verdict: SURVIVES (not falsified at tier standard: outside scope)
   - COMP-1 [MAJOR] SURVIVES (not falsified at tier standard: outside scope)
   - COMP-12 [MAJOR] SURVIVES (not falsified at tier standard: outside scope)
5. [F-14] [MAJOR] completeness-reviewer (COMP-2) — the open concern that `blocks` was classified from titles only is not acknowledged; migration keeps `blocks` verbatim and 10 of 25 core rows carry `blocks: []`, so core ranking (`overseer.goal.md:29`) inherits an unreviewed classification. Fix: the first weekly plan re-checks `blocks` on core NOW rows (a `ruling` amends it), or the spec states it is accepted as-is. See D-5. Verdict: SURVIVES (not falsified at tier standard: outside scope)
   - COMP-2 [MAJOR] SURVIVES (not falsified at tier standard: outside scope)
6. [F-15] [MAJOR] edge-case-miner (EC-2) — `rank` appears on no surface; 12 NEXT and 16 PARKED parks render identically and the Overseer's `park` cannot carry rank. Fix: carry `rank` in `page_model.parked`, `decided_week` and `mine`, sort NEXT before PARKED, and either allow optional `rank` on `admit`/`park` or state that rank is founder-only. Verdict: SURVIVES (not falsified at tier standard: outside scope)
   - EC-2 [MAJOR] SURVIVES (not falsified at tier standard: outside scope)
7. [F-16] [MAJOR] completeness-reviewer (COMP-13) — the plan's same-turn `rulings-ledger.md` line (Plan line 39) is silently dropped. Dropping it is likely right (`rulings-ledger.md` is hashed into every manager's role version, `role_brief.py:67-71`), but it must be a stated decision with the plan amended. The Overseer's block replaces "decisions this week" with budgets, so the Overseer never sees a founder ruling on an id it handled. Fix: state the drop and the exception (standing policy such as shares goes to a goal-page `Revised:` line), and show recent founder rulings in the Overseer block. codex-frontier argued the opposite (write both, keyed by admission id); see Cross-Examined Disagreements and D-3. Verdict: SURVIVES (not falsified at tier standard: outside scope)
   - COMP-13 [MAJOR] SURVIVES (not falsified at tier standard: outside scope)

MINOR, reported not auto-applied: COMP-3 (goal page promises admit-by-rule for customer-broken or money work; `overseer.md` should say the Overseer applies it by hand), COMP-5 (stale week file behavior undefined; fires day one), COMP-6 (`set_at`, `session`, `note` lack required/optional marking), COMP-10 (acceptance expects `queue` to print `ruled: admit` though `queue` excludes rulings; "five keys null" is four), COMP-11 (Open Q3 says Fable 5.2; plan records Opus 5.5), COMP-14 (share approval and track steps have no persisted home beyond chat), COMP-15 (`build_overview` also runs `page_model`), COMP-16 (acceptance must run from the installed path), CB-3 and CB-4 (role and manager-contract hotspots; re-audit which wake duties apply to the Overseer), CB-10 (state migration-before-first-writer order; `show` finds the migrated ruling, `queue` excludes it).

### Cross-Examined Disagreements
1. [MAJOR] Founder rulings in `rulings-ledger.md` (F-16)
   Claude position (completeness-reviewer): drop the plan's same-turn rulings-ledger line, because that file holds standing harness rulings and is part of every manager's role hash; per-ticket lines would re-version every role and add noise. Standing policy goes to the goal page `Revised:` line.
   Codex position (codex-frontier Q12/risk 2): record a founder answer in both the admission ledger and the rulings ledger in the same turn, keyed by admission id so an interrupted second write can be repaired.
   Resolution: user decision (D-3). Recommended: Claude position; the admission ledger stays the only per-ticket record.

### Changes Applied
None by this stage. The main loop applies the surviving MAJOR fixes to the spec prose in Step 5c.

### Follow-on dispositions

| # | Candidate | Class | Evidence | Disposition | Tracker | Trigger |
|---|---|---|---|---|---|---|
| 1 | Role load and page run from the installed canonical checkout, not the worktree | 1 | dossier installed-skill `readlink`; an earlier bake ran worktree-only | IN | - | - |
| 2 | `build_overview` runs `page_model` | 1 | `build_overview.py:71` | IN | - | - |
| 3 | Refusal and no-op lines (`refused:`, `ledger-only:`, `index: not written:`) | 2 | Spec §11; only gap is F-5 (timeout never prints) | OUT: covered by §11 and F-5 | - | - |
| 4 | Coordination reader suppresses `OSError`, so unreadable reads as empty | 3 | `coordinate.py:107-123`; Spec line 269 | PROBE | - | - |
| 5 | Release = merge to keel master plus canonical checkout pull; no CI; who pulls before the bake | 4 | Spec line 400; keel has no CI workflow | PROBE | - | - |
| 6 | Half-applied migration | 5 | backup and rollback defined, Spec §10 lines 288-289 | OUT: covered (EC-20 MINOR tightens order) | - | - |
| 7 | Phase proof needs a live `[Manager] Overseer` session; starting one needs explicit authorization | 6 | Spec §7 line 207; Acceptance line 365 | PROBE | - | - |
| 8 | Plan doc and the phase 1 ticket body drift from the spec (fast path, role-load phase, rulings-ledger rule) | other | Plan §11; dossier prior-session decisions | PARALLEL-TICKET | filed as a comment on the phase 1 ticket | - |
| 9 | Goal page needs founder `Revised:` lines for shares and track steps before the first `week --set` | other | `overseer.goal.md:5,47-50` | IN | - | - |

### Unknowns

| U-ID | Claim | Why unproven | Probe | Time-box | Blocks ship |
|---|---|---|---|---|---|
| U-1 | The extracted reader can tell absent, empty, malformed and unreadable apart while `coordinate.read_rows` keeps returning `(rows, bad)` (F-7, follow-on 4) | only a mocked permission error was probed; it returned `([], 0)` | read-only Python probe on a byte copy: chmod 000, truncated mid-line, absent, 0-byte; expect error, empty, skipped=1, empty respectively | 1h | the phase 1 ticket build merge |
| U-2 | The installed canonical checkout runs the new `admit.py` and template after merge, and the admissions block meets 4 KiB / 250 ms there (F-4, F-19, follow-on 1 and 5) | release is a manual pull; the only prior timing (0.10 s, 1,823 B) measured `peers` from a worktree | `readlink` the installed skill root, `git -C` that checkout `rev-parse HEAD` vs merge SHA, then time `admissions_lines` monotonic (first and 5 warm) and count UTF-8 bytes for one manager and the Overseer | 1h | the phase 1 ticket phase proof |
| U-3 | A `[Manager] Overseer` session can be started, designated and stay reachable through a quiet period (F-3, follow-on 7) | no Overseer session or `overseer.json` exists (`ls ~/.claude/orchestrator/programs` shows only `overseer.goal.md`); presence ages out after 3 h | after founder authorization, start the session on the named account, let it idle past the holder window, file one request from a second manager, confirm recovery on the next wake | 4h | the phase 1 ticket phase proof |

### Founder decisions owed

| D-ID | Decision | Recommended answer | Blocks |
|---|---|---|---|
| D-1 | Are first-week shares (A 12, B 2, C 9, D 1, core 12), the ordered `current_step` per track and a core `finish_line` approved now, or does the first `week --set` wait? | The first `week --set` waits for one founder approval of the drafted file (shares, steps, core finish line), recorded as a goal-page `Revised:` line and a `quote`; until then `current_step` accepts "not yet ruled" | first `week --set`; spec merge |
| D-2 | Who decides which state? | Overseer decides `pending` only; founder owns `appealed` and `timed-out`; `ruling` needs `--quote`, records the relay session and a pointer to the founder turn; re-deciding needs `--supersede` | spec merge |
| D-3 | Do founder per-ticket rulings also go into `rulings-ledger.md`? | No. The admission ledger is the only per-ticket record; standing policy (shares, a not-now class) goes to a goal-page `Revised:` line; the plan is amended to match | spec merge |
| D-4 | How does the standing Overseer idle between requests? | A narrow message-driven idle state the Stop guard recognizes only after a successful queue read with no Overseer work left; no heartbeat, no fabricated DONE; designation set at a founder-approved bootstrap or handoff | spec merge |
| D-5 | Is the title-only `blocks` classification accepted, or re-checked? | The first weekly plan re-checks `blocks` on the core NOW rows (10 of 25 are empty) and amends by `ruling` | first weekly plan |
| D-6 | Who starts the `[Manager] Overseer` session, and on which account? | Founder authorizes one start on the account with the most headroom after merge and pull; the session runs on Opus 5.5 | the phase 1 ticket phase proof |

### Carried obligations

| ID | Obligation | Proof | Owner | Close-by |
|---|---|---|---|---|
| F-1, COMP-7, CB-1 | All five `_CoordLock` sites move to the shared lock with re-entrancy and graph-before-coordination order intact | test: existing `test_coordinate.py` suite unchanged plus a new lock-order assertion on `takeover` | - | - |
| F-2, COMP-8, CB-7 | §7 names `claim_owner` and hand edits as manifest writers; Overseer manifest carries a working snapshot source | test: `test_role_brief.py` case that a role load re-points `manager_session`; probe: `work_state.py` snapshot run on the Overseer manifest | - | - |
| F-3, AST-1, AST-7, AST-8 | Overseer idle state and designation defined; an unrelated role load gains no verdict authority | drive: idle past holder window -> request -> decision on the installed path (U-3) | the phase 1 ticket build session | 2026-12-06 |
| F-4, EC-9, AST-11, CB-8 | Fixed-width queue lines with overflow rule, string cap, `overseer.md` in `role_sources()`, block timed alone | test: `test_13_admissions_block_caps_own_by_program_or_bound_ticket_and_overseer_queue_uncut` extended with an overflow backlog; probe: monotonic timing and byte count (U-2) | - | - |
| F-5, COMP-9, AST-10, CB-2, CB-9 | Overdue requests move to Needs you with zero writes; `build_overview` named and in budget | test: viewer clock advanced across a deadline with no render; drive: index tab before and after the deadline via `chrome.sh content` | the phase 1 ticket build session | 2026-12-06 |
| F-6, EC-6 | A stale render cannot overwrite a newer one | test: two-process build where the older payload writes last; page keeps the higher generation | - | - |
| F-7, CB-5, AST-6 | Reader returns a source-error; writes refuse on incomplete reads; `read_rows` wrapper unchanged | test: empty, malformed, missing, failed-mid-read cases in `test_admit.py`; probe: U-1 | - | - |
| F-8, CB-6, EC-4, AST-9 | Origin preserved, terminal owner resolved at delivery and read, every requester gets the verdict | test: request from A, fold A -> B -> C, verdict delivered to C and shown on C's next load; second-requester dedup fan-out | - | - |
| F-9, COMP-4, EC-7, AST-3 | One decision owner per state; `ruling` needs `--quote`; `--supersede` for re-decide; session check | test: Overseer verdict on `timed-out` and `appealed` refuses; `ruling` without `--quote` refuses; mismatched session refuses | - | - |
| F-10, EC-8 | Withdraw path or wake-time queue closure so Needs you does not grow without bound | test: `withdraw` by requester succeeds, by others refuses, id leaves Needs you | - | - |
| F-11, EC-1, AST-4 | Standing-rulings view by rank; 65 seeds reconciled across W48 and W49 | test: migrated fixture under a W49 clock shows 36/12/16/1 = 65 on page model and CLI; probe: byte-copy rehearsal of `migrate-seed --apply` | - | - |
| F-12, EC-3 | Writers refuse until the seed is migrated | test: `request` before `--apply` refuses with `ledger not migrated` | - | - |
| F-13, COMP-1, COMP-12 | First `week --set` only after founder approval of shares, steps and core finish line | drive: founder approval recorded as goal-page `Revised:` line before `admit.py week --set` (D-1) | Founder | 2026-12-06 |
| F-14, COMP-2 | Core `blocks` re-checked or explicitly accepted | drive: first weekly plan lists each core NOW row's `blocks` decision (D-5) | Overseer session | 2026-12-06 |
| F-15, EC-2 | `rank` shown and sorted on page, `mine` and `decided_week` | test: `test_12_page_model_sections_and_unknown_on_broken_week` asserts NEXT before PARKED with rank labels | - | - |
| F-16, COMP-13 | Rulings-ledger decision stated in the spec, plan amended, Overseer block shows recent founder rulings | test: `test_role_brief.py` case that the Overseer block lists a founder ruling on an id it handled | - | - |
| F-17, AST-2 | Trial effect measured at the first weekly review | probe: counts of requests, time to first verdict, amend/park/kill, timeouts from `admissions.jsonl` with jq, posted on the phase 1 ticket | Overseer session | 2026-12-13 |
| F-18, AST-5 | Plan and the phase 1 ticket body match the spec's phase boundary | probe: docs-only plan diff merged and ticket comment posted (Follow-on row 8) | the phase 1 ticket build session | 2026-12-06 |
| F-19, AST-12 | One installed-path receipt on the phase 1 ticket | drive: phase proof run through the canonical installed symlink with session ids, commit SHA, both rows, both message receipts, requester's next load, index before and after | the phase 1 ticket build session | 2026-12-06 |
| UX-1 | After a render, the index tab shows Plan, Admissions and Needs you above Live programs | drive: render, then read the tab with `chrome.sh content` and confirm section order | the phase 1 ticket build session | 2026-12-06 |
| UX-2 | The index shows the phase-proof row moving from Pending to this week's decisions | drive: same tab captured before and after the Overseer verdict, timestamps on the phase 1 ticket | the phase 1 ticket build session | 2026-12-06 |
| PRE-MERGE DRIVE | `admit.py` verbs, role-load block and index page on a byte copy of the live ledger | drive: `migrate-seed` dry run and `--apply` on a copy, `/manager-role` for one program, index render read via `chrome.sh content`, from the feature worktree (labelled rehearsal) | the phase 1 ticket build session | 2026-12-03 |

