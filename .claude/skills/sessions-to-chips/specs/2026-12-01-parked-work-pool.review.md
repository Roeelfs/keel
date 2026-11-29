## Spec Review — Final Report

### Spec: 2026-12-01-parked-work-pool.md
### Profile: light (tier light) — runtime path: none — dropped lanes: completeness-reviewer SKIPPED (gate: not in tier light), architecture-auditor SKIPPED (gate: not in tier light), adr-auditor SKIPPED (gate: adrTouched not fired), legal-auditor SKIPPED (gate: cynap-only lane), cutover-architect SKIPPED (gate: cutover not fired), runtime-wiring SKIPPED (gate: runtimeWiring not fired), provider-fit-auditor SKIPPED (gate: not in tier light), security-miner SKIPPED (gate: security not fired), observability-auditor SKIPPED (gate: not in tier light), live-evidence-auditor SKIPPED (gate: liveSurface/externalShape not fired), performance-architect SKIPPED (gate: liveSurface not fired), operator-plane-architect SKIPPED (gate: cynap-only lane), dependency-currency SKIPPED (gate: dependencyChange not fired), system1-elevation SKIPPED (gate: decisionSurface not fired), spec-drift-scout SKIPPED (gate: not in tier light), critic-hotfix SKIPPED (gate: not in tier light), codex-standard SKIPPED (gate: not in tier light), codex-adversarial SKIPPED (gate: not in tier light), codex-research SKIPPED (gate: not in tier light), fable-frontier-judge SKIPPED (gate: not in tier light), critic-adversarial SKIPPED (gate: codex-adversarial produced its artifact), critic-frontier SKIPPED (gate: codex-frontier produced its artifact)
### Lane plan: tier light (profile light) — planned 3 lanes (2 Codex), ran 3 (2 Codex); advisory budget: max 4 lanes / 2 Codex, token ceiling 2000000, falsifier scope off. Manifest files: .claude/skills/spec-review/lanes.json.
- spend: 2815783 tokens (Claude 2370264, Codex 445519) = 1.408x the 2000000 ceiling; CEILING REACHED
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
| adr-auditor | SKIPPED (gate: adrTouched not fired (No ADR or invariant added or changed.)) | - |
| legal-auditor | SKIPPED (gate: cynap-only lane, repo keel is not a cynap repo) | - |
| cutover-architect | SKIPPED (gate: cutover not fired (Read-only views move between two files in one change; no store or contract owner replaced.)) | - |
| runtime-wiring | SKIPPED (gate: runtimeWiring not fired (No runtime-read env var, secret, flag or deployed function.)) | - |
| provider-fit-auditor | SKIPPED (gate: not in tier light (profile light)) | - |
| security-miner | SKIPPED (gate: security not fired (No credential, table or authz surface added.)) | - |
| observability-auditor | SKIPPED (gate: not in tier light (profile light)) | - |
| live-evidence-auditor | SKIPPED (gate: liveSurface/externalShape not fired (Harness tooling only: a local admissions ledger and its views; no live system.; No vendor payload or external shape asserted.)) | - |
| performance-architect | SKIPPED (gate: liveSurface not fired (Harness tooling only: a local admissions ledger and its views; no live system.)) | - |
| operator-plane-architect | SKIPPED (gate: cynap-only lane, repo keel is not a cynap repo) | - |
| dependency-currency | SKIPPED (gate: dependencyChange not fired (Stdlib only; no package or version change.)) | - |
| system1-elevation | SKIPPED (gate: decisionSurface not fired (The threshold is left to the Overseer's judgment; no decision is hard-coded.)) | - |
| spec-drift-scout | SKIPPED (gate: not in tier light (profile light)) | - |
| critic-hotfix | SKIPPED (gate: not in tier light (profile light)) | - |
| codex-standard | SKIPPED (gate: not in tier light (profile light)) | - |
| codex-adversarial | SKIPPED (gate: not in tier light (profile light)) | - |
| codex-research | SKIPPED (gate: not in tier light (profile light)) | - |
| fable-frontier-judge | SKIPPED (gate: not in tier light (profile light)) | - |
| critic-adversarial | SKIPPED (gate: codex-adversarial produced its artifact) | - |
| critic-frontier | SKIPPED (gate: codex-frontier produced its artifact) | - |

Investigation Workflow: SKIPPED (gate: no investigation Workflow ran at tier light; no brief).

Falsifier scope at this tier is off (none). Every CRITICAL/MAJOR id below carries SURVIVES with the note "(not falsified at tier light: ...)". The token ceiling was also reached (1.408x).

### Falsifier wave: 0 dispatched over 0 CRITICAL/MAJOR — 0 REFUTED, 0 SURVIVES.
### Codex Standard Verdict: skipped (not in tier light)
### Codex Adversarial Verdict: skipped (not in tier light)
### Codex Research Verdict: skipped (not in tier light)
### Codex Frontier (Astra) Verdict: approve-with-changes
### Investigation Verdict: skipped (no investigation Workflow at tier light)
### Spec Drift Verdict: skipped (not in tier light)

Lane verdicts: codebase-verifier — 16 VALID / 0 PHANTOM references, 4 broken reuse claims, 6 under-scoped seams (1 CRITICAL, 12 MAJOR, 5 MINOR). edge-case-miner — revise (7 MAJOR, 5 MINOR). codex-frontier — approve-with-changes (14 MAJOR). Headline: the pool is the right thing to build (28 live founder-parked census items; filing finds history only on the same ticket), but the spec needs a staged schema rollout, founder-authority preservation, an actionable fused-start handoff and a corrected membership predicate before build.

### Consensus Issues (2+ reviewers)
1. [F-7] [CRITICAL] Shared-ledger schema rollout/rollback: the current validator rejects a `join` row and each new key (`customer`, `fused`, `skip_pool`); an old `gate` refuses the whole ledger, blocking unrelated tickets; `SPEC_REVIEW_ADMIT_PY` can select another checkout, so one commit does not upgrade every reader — flagged by: codebase-verifier (CB-10, CRITICAL), codex-frontier (AST-2, AST-6) — CB-10 SURVIVES, AST-2 SURVIVES, AST-6 SURVIVES (not falsified at tier light: corroborated by lane codex-frontier)
   Codex confidence: 0.9 (read-only validator probes) | File: scripts/admit_schema.py:125-131, scripts/admit_schema.py:166-194, scripts/admit.py:239-252, scripts/stage.py:426-434
   Recommendation: Two-step rollout. Ship a compatibility release that reads every new row shape with pool writes disabled; enumerate installed paths, `SPEC_REVIEW_ADMIT_PY` overrides and active worktrees that reach the shared ledger and upgrade or isolate them; rehearse on a copied ledger (append each new shape, run an unrelated review and a joined review at both checkpoints, disable writes, repeat). After the first live append the rollback floor is the compatible release; keep the malformed-row fail-closed refusal.
2. [F-2] [MAJOR] Displaying a founder `ruling: join` as `joined` drops the founder-authority writer guard: `decide` refuses only `state == "ruled"`, so the Overseer could `--supersede` a founder join; `label` cannot say who joined — flagged by: codebase-verifier (CB-15), edge-case-miner (EC-7), codex-frontier (AST-7) — CB-15 SURVIVES, EC-7 SURVIVES, AST-7 SURVIVES (not falsified at tier light: corroborated by lanes codebase-verifier, edge-case-miner, codex-frontier)
   Codex confidence: 0.85 | File: scripts/admit_schema.py:209-229, scripts/admit.py:312-348
   Recommendation: Authorize from the controlling decision row under the lock: every Overseer mutation (join, rejoin, admit, amend, park, kill, with or without `--supersede`) refuses when the last decision's `verb == "ruling"`, independent of display state. `label` prints `joined -> P (by overseer|ruled)`. Test that a refused attempt leaves the ledger byte-identical and a later founder ruling still works.
3. [F-1] [MAJOR] An appealed join keeps `last_decision() = join` (probe: `state=appealed`, `effective=join`), so the §3 membership predicate still counts the source in reasons, tracks, customers and `_fused`; the §5 claim that appeal removes the join is false; `appeal()` today accepts only amended/parked/killed — flagged by: codebase-verifier (CB-14), edge-case-miner (EC-1) — CB-14 SURVIVES, EC-1 SURVIVES (not falsified at tier light: corroborated by lanes codebase-verifier, edge-case-miner)
   Codex confidence: 0.9 (probe) | File: scripts/admit_schema.py:209-218, scripts/admit.py:358-378
   Recommendation: Membership requires current state `joined` AND a controlling decision that is a join into the target; `appealed`/`withdrawn` are excluded; `_fused` uses the same predicate. Fix §5's appeal sentence; name `appeal`/`withdraw` accepting `joined` in §2. Assert removal from all four counts.
4. [F-3] [MAJOR] The evidence counter is under-specified: `evidence(led, aid)` is called pure but `_same_requester` needs a `World` manifest snapshot; grouping loses cross-id order for same-second joins; a joined id with several `request` rows has undefined track/customer/requester/recipient contribution; whether the item's own requesters hold reason 1 is unstated; ranking can reward reporting patterns — flagged by: codebase-verifier (CB-16), edge-case-miner (EC-2, EC-3, EC-4), codex-frontier (AST-4) — CB-16 SURVIVES, EC-2 SURVIVES, EC-3 SURVIVES, EC-4 SURVIVES, AST-4 SURVIVES (not falsified at tier light: corroborated by lanes codebase-verifier, edge-case-miner, codex-frontier)
   Codex confidence: 0.85 | File: scripts/admit.py:85-115, scripts/admit.py:143-168, scripts/admit_schema.py:197-198
   Recommendation: Signature `evidence(led, world, aid)` with one manifest snapshot per calculation and a ledger sequence input (or freeze the requester key on the join row). For a joined id: tracks and customers from every request row, requesters = `requesters(rows)`, at most one reason per joined id. The item's own requesters (empty for a census ruling) hold reason 1; a join from one of them adds none. Show missing customer coverage as unknown. The pilot measures avoided cuts, lanes, spend and wait time, not joins alone.
5. [F-5] [MAJOR] Fused outcome state: target state alone cannot describe a fused request's outcome. A target appeal, supersede-to-join, founder join or repark strands its joins; a re-parked started item re-counts old joins and re-messages fused requesters; the frozen `fused` snapshot vs later changes to a fused request is undefined — flagged by: codebase-verifier (CB-7), codex-frontier (AST-8), edge-case-miner (EC-5, EC-6) — CB-7 SURVIVES, AST-8 SURVIVES, EC-5 SURVIVES, EC-6 SURVIVES (not falsified at tier light: corroborated by lanes codebase-verifier, codex-frontier, edge-case-miner)
   Codex confidence: 0.8 | File: scripts/admit.py:339-401, scripts/stage.py:495-511
   Recommendation: Track two facts: what a start covered (immutable `fused`, historical) and the target's current disposition. Before a start, count R only while it is active-joined into P. After a start, R stays stopped while its own join controls; print the covering start, P's current disposition and the responsible owner or founder action; never follow P's new join transitively. `_fused`/`evidence` exclude ids already listed in an earlier `fused` on the item. Either refuse joining a target that has joins, or keep an appealed pool item listed. Test repark, rejoin and a second start.
6. [F-6] [MAJOR] A fused start has no review admission for the target ticket: the gate resolves `(ticket, review)`; a start on a `spec`/`build` id produces no review answer (probe). Same-ticket case: a review R joined to build P on one ticket is re-selected by the gate after P starts, so the requester returns to the same stop — flagged by: codebase-verifier (CB-6), codex-frontier (AST-1) — CB-6 SURVIVES, AST-1 SURVIVES (not falsified at tier light: corroborated by lane codex-frontier)
   Codex confidence: 0.85 (probe) | File: scripts/admit.py:194-204, scripts/stage.py:514-515, scripts/stage.py:573-583
   Recommendation: Every fused start names the responsible program, the accepted cut and the cut ticket. The owner runs `stage.py why-gate --run RUN --spec FUSED_SPEC --root ROOT --ticket CUT_TICKET --track TRACK`; the Overseer decides the filed review id; the owner reruns. Honor a qualifying existing review or census ruling. Refuse a join that would redirect a review to its own gate key. Test at `why-gate` and `prepare --prior`.
7. [F-8] [MAJOR] `skip_pool` workflow incomplete: the weekly report duty lacks the two skip classes; emergency classification must precede matching; timed-out, appealed or founder-controlled ids need a founder path; `why-gate --admission-override` drops the class; the review still needs an admitting decision — flagged by: codebase-verifier (CB-11), codex-frontier (AST-11) — CB-11 SURVIVES, AST-11 SURVIVES (not falsified at tier light: corroborated by lane codex-frontier)
   Codex confidence: 0.8 | File: references/overseer.md:18-36, scripts/admit.py:312-343, scripts/stage.py:561-583
   Recommendation: Add both skip classes to the weekly tally over append-only decisions; classify urgency before matching; escalate founder-controlled ids at once for a quoted founder admit; a standing census park override opens a new `--kind review` ruling and preserves the park; carry `skip_pool` through the `--admission-override` ruling and receipt; rerun the original checkpoint.
8. [F-9] [MAJOR] The pool's matching view is bounded (80 lines) across three display paths (`role_brief`, `state_index`, `build_overview`); no complete-pool fallback for old kills or entries past 80; refusal reason not reachable from the compact line — flagged by: codebase-verifier (CB-12), codex-frontier (AST-9) — CB-12 SURVIVES, AST-9 SURVIVES (not falsified at tier light: corroborated by lane codex-frontier)
   Codex confidence: 0.8 | File: scripts/role_brief.py:362-371, scripts/admit.py:561-567, scripts/admit.py:683-692
   Recommendation: Ranked list for triage, `pool --all` for a no-match decision (read once per batched wake when the default omits anything); `show --id P` exposes the deciding actor, refusal reason, revisit condition and existing joins; the compact line gets a reason excerpt and drill-down command; keep the census fallback (all 28 opening rows lack `what`). Test a match past position 80.

### Codex-Only Findings (investigate — possible Claude blind spot)
Category: Implementation (codebase-verifier) / Risk (codex-frontier)
1. [F-4] [MAJOR] Delivery deduplicates requester pairs before recipient resolution, so folded programs and bare sessions converge on one destination and receive duplicates — CB-17 SURVIVES (not falsified at tier light: outside scope)
   File: scripts/admit.py:276-305, scripts/coordinate.py:149-154 | Confidence: 0.8
   Recommendation: Merge the census ticket-bound fallback with fused recipients, deduplicate after resolution, keep every covered request id in the one message.
2. [F-10] [MAJOR] A fused start can lack an identifiable owner: 10 of the 28 live census parks have no ticket-bound program among 84 manifests (example `adm-20261129-017`, a private ticket); `_deliver` falls back to `ledger-only` — AST-3 SURVIVES (not falsified at tier light: outside scope)
   File: scripts/admit.py:276-304 | Confidence: 0.75
   Recommendation: Resolve one terminal owner or settle ownership via the existing coordination flow, and name that owner in the start before announcing it. Delivery is not acceptance.
3. [F-11] [MAJOR] A missed fused start is not discoverable on the next role load across a week boundary (one-week `mine` window; the program role block calls `own_ids` with no session) — AST-10 SURVIVES (not falsified at tier light: outside scope)
   File: scripts/admit.py:521-558, scripts/admit.py:647-661 | Confidence: 0.75
   Recommendation: Reverse lookup from each start's `fused` ids to the original requesters, surfaced in `mine --all` and a persistent role-load group with count and drill-down; include session-only requesters and current fold families. Prove Friday start, dropped doorbell, fold, Monday role load.
4. [F-12] [MAJOR] Founder decisions and build/landing authorization are not recorded before build (tracker comments unverified: the tracker is unreachable from this repo; admissions `adm-20261129-57f6ee` spec and `adm-20261129-73ba50` review both reserve build for the founder) — AST-5 SURVIVES (not falsified at tier light: outside scope)
   File: specs/2026-12-01-parked-work-pool.md:293-299, scripts/admit.py:404-433 | Confidence: 0.7
   Recommendation: Record the founder's dated words and authorized scope on the pool ticket as a quoted `ruling` on a build admission, plus answers on customer keys and census-start authority (see Founder decisions owed).
5. [F-13] [MAJOR] Disclosure boundary for customer keys undefined across outputs (`show`, `show --json`, `pool --json`, page JSON/HTML, receipts, messages, weekly reports); free-text fields cannot be protected by a key regex — AST-13 SURVIVES (not falsified at tier light: outside scope)
   File: scripts/admit.py:561-567, scripts/admit.py:821-824 | Confidence: 0.7
   Recommendation: Opaque keys only in the ledger and documented raw `show`; `pool --json` an allowlisted count summary; count-only everywhere else; the goal-page parser returns only valid keys and never names in errors. Test with a distinctive synthetic name across every output, including failed commands.
6. [F-14] [MAJOR] Benchmarks must cover the paths each consumer pays for: `state_index.build_index` runs under the writer lock and from `build_overview`, which consumes only `rows`/`quiet` — AST-12 SURVIVES (not falsified at tier light: outside scope)
   File: scripts/state_index.py:183-197, scripts/build_overview.py:68-72, scripts/role_brief.py:362-371 | Confidence: 0.7
   Recommendation: Build evidence and reverse-join indexes once per snapshot; measure cold/warm `role_brief.admissions_lines` (manager and Overseer) against the inherited 250 ms / 4 KiB targets on a >80-item fixture with an overflowing queue; report `build_index`, index render under lock and `build_overview.read_rows` separately against base.
7. [F-15] [MAJOR] The installed acceptance run stops after joining a census park, short of a founder-authorized fused start, delivery and index refresh; the pool ticket's own gate run (light 3 -> 3, zero lanes dropped) proves enforcement, not reduced spend — AST-14 SURVIVES (not falsified at tier light: outside scope)
   File: specs/2026-12-01-parked-work-pool.md:251-257 | Confidence: 0.75
   Recommendation: Extend the drive through a real founder-authorized start; until one exists, record start proof as outstanding.
8. [F-16] [MAJOR] `join` fans out beyond schema and CLI: `_doorbell_overseer`, `_view.ruling_cmd`, `_item.command`, Overseer batch instructions, role-load standing-ruling projections, review adapter, standing counts; existing `filed: "joined"` receipts already mean "additional requester" and must stay distinct from `state: "joined"` — CB-9 SURVIVES (not falsified at tier light: outside scope)
   File: scripts/admit_schema.py:27-32, scripts/admit.py:118-124, scripts/admit.py:759-804, references/overseer.md:18-25 | Confidence: 0.8
   Recommendation: Add the full inventory to the spec's Files list; decide whether founder `ruling: join` enters `rulings` and standing counts; document the `filed` receipt value.
9. [F-17] [MAJOR] Test coverage gaps: `test_admit.py:401,506,586` assert the deleted `parked` key; `:554` patches the moved `page_model`; `:528-541` would miss a pool `+N more` regression; discovery isolation must prove no live-ledger append (two the phase 2 ticket test writes, live `admissions.jsonl:79-80`) — CB-8 SURVIVES (not falsified at tier light: outside scope)
   File: test_admit.py:401, test_admit.py:506, test_admit.py:528-541, test_admit.py:554 | Confidence: 0.85
   Recommendation: Update those assertions (require `pool`, assert old key absent, patch `admit_views.page_model`), add a populated pool-overflow fixture, run each discovery suite in its own process with the store layout set before imports and the live programs directory write-denied; assert a disposable fallback ledger stays byte-identical at both joined-stop checkpoints.
10. [F-18] [MAJOR] `template.html` hotspot (13 changes in two months; fixes `464cc45`, `65009dc`, `e88df61`, `6c5cc9a`): re-audit the shared payload and reload path before adding the pool list — CB-2 SURVIVES (not falsified at tier light: outside scope)
    File: template.html:872-920 | Confidence: 0.6
    Recommendation: Name the payload key and reload behavior the pool list uses; add the embedded-payload assertion from F-17.
11. [F-19] [MAJOR] `stage.py` hotspot (10 changes; a private ticket `b7617c7`, `ad6fbf0`, the phase 2 ticket `534e063`): re-audit stop and re-entry at both checkpoints — CB-4 SURVIVES (not falsified at tier light: outside scope)
    File: stage.py:388, stage.py:518-617 | Confidence: 0.6
    Recommendation: Joined-stop tests at `why-gate` and `prepare --prior` (shared with F-6).

Minor codex findings (not merged, not falsified): CB-1 `CAP_PAGE` has no Python consumer (the viewer has its own 30-decision cap); CB-3 `manager-contract.md` hotspot (65 changes): preserve owner resolution and degraded-load recovery; CB-5 the new `spec-review/reference.md` state-table row needs an actionable next step at both checkpoints; CB-13 resolve §2's fallback-only join key vs §3's override rule and whether `pool --json` is structured or wrapped `{ok, output}`; CB-18 current-state correction: parks require `revisit_when`, kill rows reject it.

### Edge Cases (from Edge-Case Miner — semantic boundary enumeration)
| EC-ID | Entity / Operation | Boundary | Spec Coverage | Recommended Resolution | Severity |
|---|---|---|---|---|---|
| EC-1 | evidence membership vs appeal on a joined request | appealed keeps D=join and is still counted (merged F-1) — SURVIVES (not falsified at tier light: corroborated by lane codebase-verifier) | MISSING (contradicted) | Exclude `appealed`/`withdrawn` from the set and from `_fused`; fix §5; let appeal/withdraw accept `joined` | MAJOR |
| EC-2 | `evidence(led, aid)` purity vs fold-family requester rule | needs World; counts drift after a fold and across surfaces (merged F-3) — SURVIVES (not falsified at tier light: corroborated by lanes codebase-verifier, codex-frontier) | MISSING | `evidence(led, world, aid)` against the caller's manifests, or freeze the requester key on the join row | MAJOR |
| EC-3 | joined request with several request rows | which track/customer/requester/recipients count (merged F-3) — SURVIVES (not falsified at tier light: corroborated by lanes codebase-verifier, codex-frontier) | MISSING | All request rows contribute tracks and customers; at most one reason; delivery to every requester | MAJOR |
| EC-4 | item's own requesters in the reason count | does the item's requester hold reason 1 (merged F-3) — SURVIVES (not falsified at tier light: corroborated by lanes codebase-verifier, codex-frontier) | IMPLICIT | Item's own requesters hold reason 1; a same-requester join adds none; census items have none | MAJOR |
| EC-5 | target leaves the pool after joins land | joins stranded; no transitive rule (merged F-5) — SURVIVES (not falsified at tier light: corroborated by lanes codebase-verifier, codex-frontier) | MISSING | Refuse joining a target with joins, or keep an appealed pool item listed and joinable | MAJOR |
| EC-6 | started item re-parked | old joins re-count; requesters re-messaged (merged F-5) — SURVIVES (not falsified at tier light: corroborated by lanes codebase-verifier, codex-frontier) | MISSING | Exclude ids in an earlier `fused`; a re-parked item restarts at its own reason plus later joins | MAJOR |
| EC-7 | `joined` state vs founder-authority enum | decide guard keys on `ruled` (merged F-2) — SURVIVES (not falsified at tier light: corroborated by lanes codebase-verifier, codex-frontier) | MISSING | `decide` refuses any id whose D is a ruling; label shows who joined | MAJOR |
| EC-8 | frozen fused snapshot vs later withdraw/appeal of a fused request | which governs views and gate | MISSING | `fused` is the record of who was told; views show current state beside it; no re-message after withdraw | MINOR |
| EC-9 | join racing a start | membership check outside the lock | IMPLICIT | Check target pool membership on the ledger read inside `admissions.jsonl.lock`, same critical section as the append | MINOR |
| EC-10 | customer keys vs goal page lifecycle | `c7` vs `c07`; removed keys; no `## Customers` section (today's live state) | MISSING | Canonical keys without leading zeros; views count every ledger key; no page/section refuses `--customer` with a named message | MINOR |
| EC-11 | default pool bound when parks exceed 80 | contradictory cap; empty form | IMPLICIT | Cap applies after pool order; the overflow line counts hidden items by class; empty pool prints `Pool (0)` | MINOR |
| EC-12 | `skip_pool` on a superseding start of a pool item | miscounted as a skip | MISSING | Refuse `skip_pool` on an id that was ever a pool item | MINOR |

### Claude-Only Findings
1. [MINOR] edge-case-miner — EC-8 through EC-12 above are Claude-only (no codex lane raised them); all MINOR, reported, not auto-applied.

### Both Codex Reviews Agree (high confidence — different prompts, same conclusion)
The two codex lanes at this tier were codebase-verifier (sol) and codex-frontier (astra), not standard/adversarial. They independently agree on F-2 (CB-15 + AST-7), F-3 (CB-16 + AST-4), F-5 (CB-7 + AST-8), F-6 (CB-6 + AST-1), F-7 (CB-10 + AST-2/AST-6), F-8 (CB-11 + AST-11) and F-9 (CB-12 + AST-9).

### Resolved (non-issues after cross-checking)
- No finding was REFUTED (no falsifier ran). Cross-checks that held: all 16 spec references VALID, 0 PHANTOM; the existing gate stop and founder override mechanics hold for a joined review id once the adapter returns it (`admits()` rejects `joined`, the filing branch leaves it alone); the census description fallback and Overseer-only duty re-versioning hold (`admit.py:251-260,683-692`, `stage.py:514-515,561-572`, `role_brief.py:68-75`). codex-frontier endorses all three non-goals (manual matching, judgment threshold, advisory spec/build intake) and the single ledger with its JSON subprocess boundary.

### Changes Applied
1. All 19 merged findings applied to the spec prose in one commit: a two-ship rollout (compatible readers and a read-only pool view first, join writes second), founder authority on every Overseer mutation, one membership predicate shared by evidence and the fused list, the fused-start handoff through the review gate, count-only disclosure, and the corrected tests and inventories.
2. The minor edge cases were applied where one sentence settled them.
3. The five founder decisions are written on their recommended answers and marked as assumed in the spec.

### Follow-on dispositions
| # | Candidate | Class | Evidence | Disposition | Tracker | Trigger |
|---|---|---|---|---|---|---|

no candidates: completeness-reviewer SKIPPED at tier light, so no Follow-on Census was produced; classes not checked by that lane. The sequencing codex-frontier raised (read-only pool view over the 28 parks first, writes after the compatibility rehearsal) is carried as F-7 and D-4, not a separate mission.

### Unknowns
| U-ID | Claim | Why unproven | Probe | Time-box | Blocks ship |
|---|---|---|---|---|---|
| U-1 | Every process that reads the shared admissions ledger can be upgraded or isolated before the first new-format append (F-7) | `SPEC_REVIEW_ADMIT_PY` overrides, stale installed skill links and active keel worktrees were not enumerated | Read-only: `git worktree list --porcelain` for keel, resolve installed `sessions-to-chips`/`spec-review` symlinks to SHAs, search shell env and session configs for `SPEC_REVIEW_ADMIT_PY`; expected: every reader at or above the compatibility release | 2h | pool write enablement |
| U-2 | A fused start on a census park resolves to one terminal owner (F-10) | 10 of 28 census parks had no ticket-bound program in the frontier's snapshot of 84 manifests; ownership via coordination not exercised | Read-only: for each effective census park, resolve ticket to terminal fold owner via `work_state_store.read_all`; expected: count of unowned parks and the coordination route for each | 2h | first fused start |
| U-3 | Pool evidence fits the 250 ms / 4 KiB role-load targets and does not regress `state_index.build_index` under the writer lock or `build_overview` (F-14) | Only phase 1 baselines exist (14.3 ms cold, 4.7 ms warm, 2,288 bytes); no pool fixture measured | Base vs candidate on a >80-item fixture with multi-requester ids and an overflowing queue: monotonic timings and UTF-8 bytes for `role_brief.admissions_lines`, `build_index`, index render, `build_overview.read_rows` | 2h | build merge |

### Founder decisions owed
| D-ID | Decision | Recommended answer | Blocks |
|---|---|---|---|
| D-1 | Customer keys: opt-in opaque keys on the machine-local goal page, names never leaving it? | Yes: opt-in opaque keys, count-only outside the ledger and raw `show` | spec merge |
| D-2 | Who may start a founder-ruled census park? | Founder only; the Overseer may join to it but not start it | spec merge |
| D-3 | Build and landing go-ahead for the pool ticket: recorded as a quoted `ruling` on a build admission linked from the ticket? | Yes; record the dated words and authorized scope before any build lane | build start |
| D-4 | Rollout: compatible readers first with pool writes disabled; writes enabled only after the copied-ledger rehearsal and U-1? | Yes; leave live writes disabled if any old reader cannot be isolated | pool write enablement |
| D-5 | A join that would redirect a review to its own gate key (same ticket): refuse it and decide that review through the existing gate? | Yes: refuse the redirect | spec merge |

### Carried obligations
| ID | Obligation | Proof | Owner | Close-by |
|---|---|---|---|---|
| F-7, CB-10, AST-2, AST-6 | (SURVIVES) Compatibility release reads all new row shapes with writes disabled; rollback floor is the compatible release; fail-closed malformed-row refusal kept | drive: copied-ledger rehearsal appending each new shape, then an unrelated review and a joined review at why-gate and prepare, writes disabled, repeat; plus probe U-1 | the pool ticket build owner | 2026-12-08 |
| F-2, CB-15, EC-7, AST-7 | (SURVIVES) Overseer mutations refuse when the controlling decision is a ruling, under the lock, whatever the display state | test: refused join/rejoin/admit/amend/park/kill on a founder join leaves ledger bytes unchanged; a subsequent founder ruling succeeds | - | - |
| F-1, CB-14, EC-1 | (SURVIVES) Appealed or withdrawn join drops out of reasons, tracks, customers and `_fused` | test: join then appeal, assert removal from all four; appeal/withdraw accept `joined` | - | - |
| F-3, CB-16, EC-2, EC-3, EC-4, AST-4 | (SURVIVES) Evidence counter takes one manifest snapshot and a ledger sequence; multi-row and own-requester rules as specified | test: multi-requester id with two tracks, post-join fold, same-second joins, census item with no requester; identical counts across CLI, page, role load and `_fused` | - | - |
| F-5, CB-7, AST-8, EC-5, EC-6 | (SURVIVES) Covered-by-start and current target disposition both shown; no transitive follow; earlier `fused` ids excluded | test: target appeal, supersede-to-join, repark and second start; gate, `show`, `mine` and role-load output | - | - |
| F-6, CB-6, AST-1, F-19, CB-4 | (SURVIVES) Fused start names owner, cut and cut ticket; review admitted through the gate; same-ticket redirect refused | test: joined review on a spec/build target and the same-ticket case at `why-gate` and `prepare --prior` | - | - |
| F-8, CB-11, AST-11 | (SURVIVES) skip_pool classified before matching, founder path for founder-controlled ids, class carried through `--admission-override`, weekly tally | test: skip_pool money and customer-broken on pending, timed-out and census-parked review ids; receipt carries the class | - | - |
| F-9, CB-12, AST-9 | (SURVIVES) `pool --all` and `show --id` refusal detail; a match past position 80 is found | test: matching park, old kill and joined item beyond position 80 | - | - |
| F-4, CB-17 | (SURVIVES) Recipients deduplicated after resolution | test: two folded requesters resolving to one destination receive one message listing every covered id | - | - |
| F-10, AST-3 | (SURVIVES) Start names one resolved owner or routes through coordination | probe: U-2; test: a start on an unbound census park refuses or routes to coordination | the pool ticket build owner | 2026-12-08 |
| F-11, AST-10 | (SURVIVES) Reverse lookup from `fused` ids surfaces missed starts across a week boundary | test: Friday start, dropped doorbell, fold, Monday role load shows the start with drill-down | - | - |
| F-12, AST-5 | (SURVIVES) Founder decisions D-1..D-5 and build/landing scope recorded before build | probe: the pool ticket carries the quoted build ruling id and the decision answers | the pool ticket coordinator | 2026-12-03 |
| F-13, AST-13 | (SURVIVES) Count-only disclosure outside the ledger and raw `show` | test: distinctive synthetic customer name and key across every serialized output, including failed commands | - | - |
| F-14, AST-12 | (SURVIVES) Role-load and index paths within targets | probe: U-3 benchmark, base vs candidate | the pool ticket build owner | 2026-12-08 |
| F-15, AST-14 | (SURVIVES) Installed drive through a founder-authorized fused start | drive: installed paths and SHAs, join and start receipts, `fused` membership, owner, delivery or ledger-only recovery, requester reload, page before and after | the pool ticket build owner | 2026-12-15 |
| F-16, CB-9 | (SURVIVES) Full `join` inventory updated; `filed: "joined"` kept distinct from `state: "joined"` | test: command inventories and standing counts include join; receipt value assertion | - | - |
| F-17, CB-8 | (SURVIVES) Updated `parked` assertions, moved patch target, pool-overflow fixture, isolated discovery suites | test: both `unittest discover` suites in separate processes with the live programs dir write-denied; fallback ledger byte-identical at both joined-stop checkpoints | - | - |
| F-18, CB-2 | (SURVIVES) Pool list payload and reload path re-audited | test: embedded page payload asserts the `pool` key and evidence order, no `parked` key | - | - |
| UX-1 | Viewer page shows the pool list with evidence counts in place of the collapsed parked list | drive: installed page read via `tooling/chrome.sh content` before and after a join | the pool ticket build owner | 2026-12-15 |
