## Spec Review — Final Report

### Spec: 2026-11-30-manager-ticks.md
### Profile: standard (tier standard) — runtime path: none (keel harness tooling: local tick pump, launchd sweep and CLI scripts; no deployed function) — dropped lanes: architecture-auditor SKIPPED (gate: not in tier standard (profile standard)); adr-auditor SKIPPED (gate: adrTouched not fired (no docs/adr file or Accepted ADR changed)); legal-auditor SKIPPED (gate: cynap-only lane, repo keel is not a cynap repo); runtime-wiring SKIPPED (gate: runtimeWiring not fired (no deployed function; the token read is a local CLI process)); provider-fit-auditor SKIPPED (gate: not in tier standard (profile standard)); observability-auditor SKIPPED (gate: not in tier standard (profile standard)); performance-architect SKIPPED (gate: liveSurface not fired (harness tooling only; no live system named)); operator-plane-architect SKIPPED (gate: cynap-only lane, repo keel is not a cynap repo); dependency-currency SKIPPED (gate: dependencyChange not fired (no package or version change)); system1-elevation SKIPPED (gate: decisionSurface not fired (the tick is itself the model decision; the pump's rules are mechanical by design)); spec-drift-scout, critic-hotfix, codex-standard, codex-adversarial, codex-research, fable-frontier-judge SKIPPED (gate: not in tier standard (profile standard)); critic-adversarial SKIPPED (gate: codex-adversarial produced its artifact); critic-frontier SKIPPED (gate: codex-frontier produced its artifact)
### Lane plan: tier standard (profile standard) — planned 7 lanes (2 Codex), ran 7 (2 Codex); advisory budget: max 11 lanes / 2 Codex, token ceiling 22000000, falsifier scope critical. Manifest files: .claude/skills/spec-review/lanes.json.
- spend: 15449677 tokens (Claude 14847630, Codex 602047) = 0.702x the 22000000 ceiling
- completeness-reviewer: tier standard default set
- codebase-verifier: tier standard default set
- cutover-architect: gate cutover fired: replaces manager sessions and states a switch-over: specs/2026-11-30-manager-ticks.md `## Decision 8 — migration and rollback` and Ships row 3 `Delete the legacy list in decision 8`
- edge-case-miner: tier standard default set
- security-miner: gate security fired: adds a credential path: specs/2026-11-30-manager-ticks.md:209-213 maps labels to macOS keychain items in tick-accounts.json and injects each account's long-lived `claude setup-token` token into the tick environment
- live-evidence-auditor: gate externalShape fired: asserts CLI shapes no unit test can instantiate: specs/2026-11-30-manager-ticks.md `**Unverified:**` lists whether `claude -p` honours `CLAUDE_CODE_OAUTH_TOKEN` and whether the `-p` JSON envelope carries a parseable cap reset time
- codex-frontier: tier standard default set

### Lane manifest
| Lane | Status | Agent / model |
|---|---|---|
| completeness-reviewer | run | general-purpose / opus |
| codebase-verifier | run | codex-dispatch / gpt-6-sol |
| cutover-architect | run | cutover-architect |
| edge-case-miner | run | general-purpose / opus |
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

Investigation Workflow: SKIPPED (gate: no investigation Workflow ran for this review; investigation brief: none)

### Falsifier wave: 20 dispatched over 20 CRITICAL/MAJOR — 0 REFUTED, 20 SURVIVES.
(The 20 are the 20 CRITICAL lane ids, falsified as 12 merged units: F-1, F-3, F-6, F-8, F-17, F-19, F-23, F-24, F-31, F-32, F-38, F-39. Every MAJOR outside those units was not falsified at tier standard, whose falsifier scope is CRITICAL only.)
### Codex Standard Verdict: SKIPPED (gate: not in tier standard (profile standard))
### Codex Adversarial Verdict: SKIPPED (gate: not in tier standard (profile standard))
### Codex Research Verdict: SKIPPED (gate: not in tier standard (profile standard))
### Codex Frontier (Astra) Verdict: redesign (redesign the commit and cutover protocol; keep the stateless tick)
### Investigation Verdict: skipped (no investigation Workflow ran)
### Spec Drift Verdict: SKIPPED (gate: not in tier standard (profile standard))

Other lane verdicts: completeness-reviewer REVISE; cutover-architect COEXISTS; edge-case-miner revise; security-miner BLOCK; live-evidence-auditor REVISE (bake feasibility THEATRE for ship 1); codebase-verifier no verdict word (15 findings).

### Consensus Issues (2+ reviewers)
1. [F-6] [CRITICAL] Replay is not idempotent: a pump death after close, or after partial effects, reruns claimed operations; the brief's snapshot consumes one-shot waiter notices before close; nothing commits state, dispositions and intents atomically — members COMP-7, CB-7, CUT-8, EC-14, AST-1, AST-5, EC-15 — Verdict: SURVIVES (falsifier: spec:187-193 covers only death before close; `work_state.py` run_snapshot calls `st.claim_notices` pre-close)
   Flagged by: codebase-verifier, codex-frontier, completeness-reviewer, cutover-architect, edge-case-miner | File: spec:139-152, spec:187-193, scripts/work_state.py:649-666
   Recommendation: make one durable record the commit point (prior rev + driver generation, new state, every input id + disposition, every intended effect with a stable operation id). Before commit, recovery reruns the model; after commit, recovery finishes effects without a model call. Recovery reads `tick.json.handled`, not ticks.jsonl `end` rows. Make the brief observational (move the waiter-notice claim out of the pre-close snapshot). Kill-the-pump fixture at each boundary; acceptance = one request, one waiter delivery, one lane writer.
2. [F-8] [CRITICAL] `--allowedTools` is auto-approve, not deny; the copied launcher runs `bypassPermissions`; the tick tool boundary is unenforced — members COMP-8, Sec-3, LE-3, CB-15 — Verdict: SURVIVES (falsifier: spawn-lane.sh:84 `MODE` defaults bypassPermissions, :488 passes `--permission-mode "$MODE"`, :495 `--permission-prompts none` only stops prompts)
   Flagged by: codebase-verifier, completeness-reviewer, live-evidence-auditor, security-miner | File: spec:93-95, scripts/spawn-lane.sh:84, :488-507
   Recommendation: tick launch passes `--permission-mode dontAsk` (or default) plus `--allowedTools` from one constant plus `--disallowedTools` for merge/push/send/founder verbs. Ship 1 proof adds a negative probe: a tick attempts a disallowed tool and the denial is captured. Correct the "as lanes do" precedent.
3. [F-3] [CRITICAL] Admission delivery, requester identity and review destinations fan out beyond the `admit.py` gate; the ship 1 pilot gets no admission-decided wake — members COMP-3, CUT-3, CB-8, AST-6 — Verdict: SURVIVES (falsifier: ship table puts transport and `gate --program` in ship 2; admit.py:267-268 raises `no_identity` without a session; stage.py:546-577 passes a fresh per-tick CLAUDE_SESSION_ID; sweep emits no admission-decided)
   Flagged by: codebase-verifier, codex-frontier, completeness-reviewer, cutover-architect | File: scripts/admit.py:295-341, ../spec-review/scripts/stage.py:546-577, spec:275-281
   Recommendation: `_deliver` owns explicit destination kinds per requester class (ticks → inbox; legacy manager → payload until ship 3; session-only spec-review requester → payload/ledger permanently). Keep the doorbell until the overseer program is adopted. Carry requester program + originating session through `why-gate` and `prepare --prior`. Pull `gate --program` and the admission-decided enqueue into ship 1, or restate the ship 1 pilot as one that needs no admission.
4. [F-38] [CRITICAL] Founder/Overseer identity is a self-asserted caller flag; founder verbs are not denied to ticks; per-program scoping is caller-asserted; a delivery-address change changes who looks authorized — members Sec-1, Sec-2, Sec-7, AST-3 — Verdict: SURVIVES (falsifier: admit.py:364-365 gates decide on caller `--program overseer`; :465-499 ruling has no identity check; :442-450 withdraw uses caller program)
   Flagged by: codex-frontier, security-miner | File: scripts/admit.py:364-376, :465-499, :442-450
   Recommendation: bind every tick verb to `TICK_PROGRAM` set by the pump (refuse a mismatched `--program`); give the Overseer a distinct non-empty execution identity; deny `admit.py ruling` and `decide.py answer` to every tick via `--disallowedTools`; persist question id, exact action/object, revision and designated executor on each ask.
5. [F-17] [CRITICAL] AT-WAKE facts (Holds R23, completion Mode, GRILLING, Role, Next/Blocked by/Research/Run report fields) have no `tick/1` field — members CB-4, CUT-1, CUT-14, EC-23 — Verdict: SURVIVES (falsifier: work_state.py:291-293 completion-mode hold needs AT-WAKE Mode; work_state.py:649-666 and manager_arm_guard.py parse Hold:/Mode:; strict tick/1 at spec:126-128 has neither)
   Flagged by: codebase-verifier, cutover-architect, edge-case-miner | File: ~/.claude/scripts/manager_arm_guard.py:238-246, scripts/work_state.py:291-302, spec:126-128
   Recommendation: tick/1 gains `holds[]` and `mode` in ship 1; `work_state.py` reads them from tick.json for ticked programs; `adopt` maps every AT-WAKE field or refuses.
6. [F-19] [CRITICAL] Program driver/ownership has 4-5 representations; desktop ownership still governs takeover; a WAITING tick program meets `coordinate.abandoned` — members CB-6, CUT-4, AST-9 — Verdict: SURVIVES (falsifier: coordinate.py:169-175 abandoned() = stale manifest + empty manager_session + no live carrier; spec never defines tick-driver liveness)
   Flagged by: codebase-verifier, codex-frontier, cutover-architect | File: scripts/coordinate.py:156-183, scripts/role_brief.py:450-499, spec:179, spec:245-246
   Recommendation: one `program_driver(slug)` owner in `program_family.py` with a durable driver generation; one lock file `{holder, kind, expires}` shared by pump and `/program`; liveness counts the lock, the lease and a future wake; `coordinate.abandoned/peers` and `program_scope` call it; fence stale desktop/interactive writers on adopt, release and fold.
7. [F-1] [CRITICAL] Ship 1 pilot has no founder channel (`decide.py` and `decisions.jsonl` ship in ship 2); `render_state` is never repointed — members COMP-1, CUT-2 — Verdict: SURVIVES (falsifier: close check 5 at spec:146 needs decisions.jsonl; ship 1 row at spec:329 omits it; render_state.py:119-127 still reads grills)
   Flagged by: completeness-reviewer, cutover-architect | File: spec:146-147, spec:330, scripts/render_state.py:119-127
   Recommendation: pull `decide.py ask/answer/round` and `decisions.jsonl` into ship 1 (or drop close check 5 until ship 2 and name the pilot's ask path); repoint `render_state.needs_you` to decisions.jsonl; delete or close-check the VIEW `needs_you` key.
8. [F-32] [CRITICAL] The 40k tick budget is refuted; the cost gate rewards doing less and lacks comparable baselines — members LE-1, AST-4, AST-8 — Verdict: SURVIVES (falsifier: cold first request ≥61,950 tokens in 298/298 headless lanes; spec names no stripping flags or tick cwd)
   Flagged by: codex-frontier, live-evidence-auditor | File: spec:75, spec:329
   Recommendation: set the budget from a printed probe of one stripped `claude -p` tick from its real cwd (cold floor + brief + growth), or name the stripping flags and cwd and fail ship 1 early on that probe (note `--bare` skips `CLAUDE_CODE_OAUTH_TOKEN`). Re-derive the 25%/50% targets; compare the same program families on comparable workdays, count completed work and every attempt, and use the 0.05x cache-read weight.
9. [F-24] [CRITICAL] Program lifecycle: done/live has two representations; the status enum lacks failed-twice/all-capped; events for DONE programs are unhandled — members CUT-7, EC-24, EC-11 — Verdict: SURVIVES (falsifier: spec:126 enum is WORKING|WAITING|DONE|PARKED; state_index.py:44-45 reads manifest status separately)
   Flagged by: cutover-architect, edge-case-miner | File: scripts/state_index.py:44-45, spec:126, spec:192
   Recommendation: tick.json `status` is the owner and `state_index.live_program` derives from it; add a blocked/failed state the sweep skips; events for DONE/PARKED programs are refused or dead-lettered, never reopen silently.
10. [F-9] [MAJOR] Edit-only-own-VIEW is unenforceable and close does not verify bytes outside VIEW — members EC-30, Sec-5 — Verdict: SURVIVES (not falsified at tier standard: corroborated by lanes edge-case-miner and security-miner)
    Recommendation: tick writes VIEW through a `tick.py view` verb (no raw Edit), or close diffs the program dir and ledgers against the claim snapshot and exits 5 on any byte outside VIEW.
11. [F-10] [MAJOR] Ship 3 deletions leave unnamed consumers (org-uuid-check.py, manager_role_hook.py, build_overview, state_brief, mine_workflow, tests); the straggler probe is too narrow — members COMP-9, CUT-9, CUT-11, CB-11, CB-3 — Verdict: SURVIVES (not falsified at tier standard: corroborated by lanes codebase-verifier, completeness-reviewer, cutover-architect)
    Recommendation: name every consumer in the ship 3 expected files; repoint `org-uuid-check.py` and `manager_role_hook.py` before deleting the guard; run the straggler probe over the skill dir and `~/.claude/scripts ~/.claude/hooks`.
12. [F-11] [MAJOR] Mode-2 deletion strands `handoff_sweep` and the daily sweep's inputs/routing; `child_ledger` and `coverage_audit` consume `mine_all` — members CUT-10, CB-5 — Verdict: SURVIVES (not falsified at tier standard: corroborated by lanes codebase-verifier, cutover-architect)
    Recommendation: give handoff_sweep, child_ledger and coverage_audit a roots/window source and a routing target before deleting mine_all/mine_report.
13. [F-12] [MAJOR] No launchd pump/sweep install path in ship 1 files — members COMP-10, CB-12 — Verdict: SURVIVES (not falsified at tier standard: corroborated by lanes codebase-verifier, completeness-reviewer)
    Recommendation: ship 1 expected files add the plist, installer, PATH/env and keychain-from-launchd definition.
14. [F-13] [MAJOR] Interactive-tick lease vs drain flock: two writers to tick.json, no rev CAS — members COMP-11, EC-18 — Verdict: SURVIVES (not falsified at tier standard: corroborated by lanes completeness-reviewer, edge-case-miner)
    Recommendation: one lock file for both, and close does a compare-and-swap on `rev`.
15. [F-16] [MAJOR] Ship 1 proof needs a merged lane with no human message, but no actor may merge — members COMP-16, LE-4 — Verdict: SURVIVES (not falsified at tier standard: corroborated by lanes completeness-reviewer, live-evidence-auditor)
    Recommendation: restate the finish line as "PR opened, CI green, graded, parked on a recorded merge ask", or pick a docs-only pilot and name the merge actor and its receipt (`gh pr view --json mergedAt` cited in a grade row). See D-1.
16. [F-20] [MAJOR] Detached lane attribution and completion ingress: no TICK_PROGRAM for pre-adopt lanes, SIGKILLed wrapper, an outliving EXIT trap unverified — members CB-9, EC-2, EC-3, LE-10 — Verdict: SURVIVES (not falsified at tier standard: corroborated by lanes codebase-verifier, edge-case-miner, live-evidence-auditor)
    Recommendation: preallocated attempt id and a durable start receipt; sweep liveness fallback for a dead wrapper; adopt attributes in-flight lanes; first ship 1 proof row is the detached-lane EXIT-trap probe (U-2).
17. [F-21] [MAJOR] Wake polling needs a transition reader: no last-seen fingerprint; an error or empty body reads as a transition — members CB-13, EC-6, EC-7 — Verdict: SURVIVES (not falsified at tier standard: corroborated by lanes codebase-verifier, edge-case-miner)
    Recommendation: persist a per-source last-seen fingerprint; an API error or empty body is never a transition and a persistent error surfaces after N sweeps.
18. [F-22] [MAJOR] Account selection is advisory; any non-zero exit marks capped; the token override and cap envelope are unverified — members CB-14, EC-21, LE-9, LE-11, AST-7 — Verdict: SURVIVES (not falsified at tier standard: corroborated by lanes codebase-verifier, codex-frontier, edge-case-miner, live-evidence-auditor)
    Recommendation: explicit ordered list of configured, uncapped Claude labels independent of Codex/statusline data; classify cap vs auth vs tool-denial vs budget vs close exit 5 distinctly, and only a cap sets `capped_until`; prove both identities and one real cap recovery on installed requests (U-1).
19. [F-25] [MAJOR] Close check 4 accepts a stalled, past or far wake_at and can certify a stalled program — members CUT-13, EC-12, AST-2 — Verdict: SURVIVES (not falsified at tier standard: corroborated by lanes codex-frontier, cutover-architect, edge-case-miner)
    Recommendation: check 4 inherits the guard's semantics: wake_at in the future within a bound, a wake_on with a live producer, a named next action.

### Codex-Only Findings (investigate — possible Claude blind spot)
Category: Implementation (codebase-verifier) / Risk (codex-frontier)
1. [F-18] [MAJOR] Ten hotspot files by commit count exceed the two-month threshold (spawn-lane.sh, work_state.py, ...) — member CB-2 — Verdict: SURVIVES (not falsified at tier standard: outside scope)
   File: scripts/spawn-lane.sh, scripts/work_state.py | Recommendation: run the module-shape pass on the hotspots the spec edits before build; keep edits behind the named owners.
2. [F-37] [MAJOR] State and decisions display has a mixed-mode read path (render, overview, index sidecars, context cap) — member CB-10 — Verdict: SURVIVES (not falsified at tier standard: outside scope)
   File: scripts/state_brief.py:213-215, :255-267 | Recommendation: name the readers that switch on `driver=ticks` and the order they flip.
3. [F-44] [MAJOR] Advance ordering, ownership and launch rechecks must live in deterministic pump code — member AST-10 — Verdict: SURVIVES (not falsified at tier standard: outside scope)
   Recommendation: port the advance order and the advance tick ordering tests (`test_advance_tick.py`) into the pump; recheck stop, driver generation, frontier, ownership, admission terms and budget immediately before each launch; require PID and start time for liveness.
4. [MINOR] CB-1 — two current-state citations need correction.

### Edge Cases (from Edge-Case Miner — semantic boundary enumeration)
| EC-ID | Entity / Operation | Boundary | Spec Coverage | Recommended Resolution | Severity |
|---|---|---|---|---|---|
| EC-1 | claim set | over 200 events | MISSING | close keeps the full claim receipt until reconciled; `handled` is not a 200-row window | MAJOR — SURVIVES (not falsified at tier standard: outside scope; unit F-33) |
| EC-2 | lane launched before adopt | no TICK_PROGRAM | MISSING | adopt attributes in-flight lanes to the program inbox | MAJOR — SURVIVES (not falsified at tier standard: corroborated by lane live-evidence-auditor; unit F-20) |
| EC-3 | wrapper SIGKILL | EXIT trap never fires | MISSING | sweep liveness fallback emits lane-finished for a dead wrapper | MAJOR — SURVIVES (not falsified at tier standard: corroborated by lane codebase-verifier; unit F-20) |
| EC-4 | EXIT-trap enqueue | write fails | MISSING | dead-letter file the sweep reads | MINOR |
| EC-5 | event identity | duplicate events | MISSING | define event id (producer + subject + transition) and dedupe on it | MAJOR — SURVIVES (not falsified at tier standard: outside scope; unit F-7) |
| EC-6 | sweep | "changed" vs TTL cache | MISSING | persisted last-seen fingerprint per source | MAJOR — SURVIVES (not falsified at tier standard: corroborated by lane codebase-verifier; unit F-21) |
| EC-7 | tracker read | API error / empty body | MISSING | error is never a transition; surface persistent errors | MAJOR — SURVIVES (not falsified at tier standard: corroborated by lane codebase-verifier; unit F-21) |
| EC-8 | rate-limit reset | per-slug vs per-workspace | IMPLICIT | key reset per workspace; name its tick consumer | MINOR |
| EC-9 | cache write | contention skip | IMPLICIT | accept or serialize; state which | MINOR |
| EC-10 | drain | empty claim set | MISSING | drain never starts a zero-event tick | MINOR |
| EC-11 | events for DONE/PARKED | reopen or growth | MISSING | refuse or dead-letter with a bound | MAJOR — SURVIVES (falsifier F-24) |
| EC-12 | wake_at | past or far future | MISSING | check 4 requires future within a bound | MAJOR — SURVIVES (not falsified at tier standard: corroborated by lanes cutover-architect, codex-frontier; unit F-25) |
| EC-13 | drain cap | 3 per drain, sweep every 10 min | MISSING | add a per-day cap or budget | MAJOR — SURVIVES (not falsified at tier standard: outside scope; unit F-34) |
| EC-14 | pump death | after close, before end row | MISSING | single commit point; recovery reads handled | CRITICAL — SURVIVES (falsifier F-6) |
| EC-15 | intent launch | partial or refused | MISSING | record the launch result and feed it to the next tick | MAJOR — SURVIVES (falsifier F-6) |
| EC-16 | decide.py ask | dedupe key, re-ask after answer | MISSING | key = program + subject; re-ask only on a new revision | MAJOR — SURVIVES (not falsified at tier standard: outside scope; unit F-35) |
| EC-17 | decide.py answer | withdrawn id / missing owner | MISSING | refuse with a named exit | MINOR |
| EC-18 | lease vs flock | two writers | MISSING | one lock + rev CAS | MAJOR — SURVIVES (not falsified at tier standard: corroborated by lane completeness-reviewer; unit F-13) |
| EC-19 | enqueue | unknown or folded slug | MISSING | refuse unknown; route folded to terminal owner | MINOR |
| EC-20 | tick/1 | length, tz, dedupe limits | IMPLICIT | state limits in the schema owner | MINOR |
| EC-21 | non-zero exit | auth death read as cap | MISSING | classify exits; only a cap sets capped_until | MAJOR — SURVIVES (not falsified at tier standard: corroborated by lanes live-evidence-auditor, codex-frontier; unit F-22) |
| EC-22 | cap failover replay | counts toward two-failure stop | IMPLICIT | cap replays do not count | MINOR |
| EC-23 | adopt | Hold:/Mode: | MISSING | tick/1 holds[] + mode | MAJOR — SURVIVES (falsifier F-17) |
| EC-24 | status enum | failed-twice / all-capped | MISSING | add a blocked status the sweep skips | MAJOR — SURVIVES (falsifier F-24) |
| EC-25 | brief | 24 KB cap vs batched payloads | MISSING | per-section budget and truncation rule with a pointer to the full slice | MAJOR — SURVIVES (not falsified at tier standard: outside scope; unit F-36) |
| EC-26 | interactive lease | expiry mid-conversation; 80k stop | IMPLICIT | renew on verb; enforce the stop | MINOR |
| EC-27 | ticks.jsonl / decisions.jsonl | unbounded growth | MISSING | rotation or an index | MINOR |
| EC-28 | retry after failed-twice answer | claim set and counter | MISSING | answer resets the counter, keeps the claim | MINOR |
| EC-29 | launchd sweeps | overlap, post-sleep storm | MISSING | sweep flock; coalesce timers | MINOR |
| EC-30 | Edit scope | outside VIEW | MISSING | view verb or close-time diff | MAJOR — SURVIVES (not falsified at tier standard: corroborated by lane security-miner; unit F-9) |

### Security Findings (from Security Miner — project-policy audit)
| Sec-ID | Category | Spec Section | Violation | Severity | Recommended Resolution |
|---|---|---|---|---|---|
| Sec-1 | authz | spec:273-274; admit.py:364-376 | Overseer decider identity is a self-asserted `--program overseer`; any tick can admit its own request | CRITICAL — SURVIVES (falsifier F-38) | pump-set identity; refuse a mismatched `--program` |
| Sec-2 | authz | admit.py:465-499; spec:87-90, 238-239 | founder verbs (`admit.py ruling`, `decide.py answer`) have no caller identity and are not denied to ticks | CRITICAL — SURVIVES (falsifier F-38) | `--disallowedTools` for founder verbs; identity check in the verb |
| Sec-3 | permission boundary | spec:93-95; spawn-lane.sh:84, :488 | `--allowedTools` is auto-approve; launcher defaults to bypassPermissions | CRITICAL — SURVIVES (falsifier F-8) | non-bypass mode + allow + deny lists; negative probe |
| Sec-4 | credentials | spec:209-215, 358-360 | long-lived account token in Bash-holding tick and lane env; keychain item readable by any same-user process | CRITICAL — SURVIVES (falsifier F-39) | keychain ACL to the pump binary; deny `env`/`printenv`/`security` to ticks; transcript leak-check; rotation step; see D-6 |
| Sec-5 | integrity | spec:89-90, 137-148 | Edit-only-VIEW unenforceable; close never checks bytes outside VIEW | MAJOR — SURVIVES (not falsified at tier standard: corroborated by lane edge-case-miner; unit F-9) | view verb or close-time diff |
| Sec-6 | prompt injection | spec:131-135, 87-90 | untrusted lane/PR/ticket/peer text reaches an unattended model holding admit/decide/dispatch verbs | MAJOR — SURVIVES (not falsified at tier standard: outside scope; unit F-40) | fence untrusted text in the brief; verbs re-validate against ledger state, never against brief text |
| Sec-7 | authz scoping | admit.py:442-450 | tick A can withdraw/bind/retire/ask for program B | MAJOR — SURVIVES (falsifier F-38) | bind verbs to TICK_PROGRAM |
| Sec-8 | integrity | spec:165-177 | inbox events are unauthenticated files | MAJOR — SURVIVES (not falsified at tier standard: outside scope; unit F-41) | events are wake-hints only; the tick re-reads the ledger of record |
| Sec-9 | path traversal | spec:179-188 | slug, tick id, event id become path components with no character rule | MAJOR — SURVIVES (not falsified at tier standard: outside scope; unit F-42) | `^[a-z0-9][a-z0-9-]{0,63}$` validated in the schema owner |
| Sec-10 | forensics | spec:120; admit.py:380-381 | denied calls unrecorded; verdict rows lack tick id and account | MAJOR — SURVIVES (not falsified at tier standard: outside scope; unit F-43) | record denials; add tick id + account label to every verdict row |
| Sec-11 | authz | spec:278-281 | `gate --program` widens requester match to a caller-chosen family | MINOR | match on pump-set identity |
| Sec-12 | lease | spec:244-247 | interactive lease forgeable/stale; permission set unstated | MINOR | state the interactive permission set |
| Sec-13 | data boundary | spec:209-210 | keychain item names should be generic, never an email | MINOR | generic labels |
| Sec-14 | disclosure | spec:192-193 | failure rows expose transcript paths | MINOR | covered by the Sec-4 leak-check |

### Live-Evidence Premise Audit (from the Live-Evidence Auditor)
Checks ran read-only on 2026-11-30 against `claude 2.1.330`; script `<run-dir>/le-auditor-x7/lane_ctx.py`, output `<run-dir>/le-auditor-x7/lane_ctx.out`.

| LE-ID | Premise (spec §) | Check run | Result | Verdict | Severity |
|---|---|---|---|---|---|
| LE-1 | tick peak ≤40k; ship 1 fails if p95 >40k (spec:75-85, :329) | `python3 -I lane_ctx.py 300` over lane-parents.jsonl + transcripts, deduped by (message.id, requestId) | cold first request min 61,950, p50 ~88k; 0/298 ≤40k; peak p50 158,426 / p95 216,386 | REFUTED | CRITICAL — SURVIVES (falsifier F-32) |
| LE-2 | 134k/141k peaks representative (spec:84) | same | real but below fleet median | HOLDS (unrepresentative) | MINOR |
| LE-3 | `--allowedTools` + `--permission-prompts none` denies disallowed tools (spec:93-95) | `claude --help`; grep spawn-lane.sh | prompts-none denies only would-prompt calls; MODE=bypassPermissions; no `--allowedTools` | REFUTED | MAJOR — SURVIVES (falsifier F-8) |
| LE-4 | ship 1 merged lane with no human message (spec:329) | read manager-contract.md:1066-1080, 1312-1316; grep merge | no actor may merge | REFUTED | MAJOR — SURVIVES (not falsified at tier standard: corroborated by lane completeness-reviewer; unit F-16) |
| LE-5 | `--max-turns 40`, `$1.00` already passed (spec:79) | grep spawn-lane.sh | both default empty; numbers untraced | HOLDS (mechanism) | MINOR |
| LE-6 | headroom snapshots absent (spec:61-62) | `ls -d ~/.claude/run/claude-usage` | absent | HOLDS | - |
| LE-7 | setup-token, --session-id, --max-budget-usd, --disallowedTools exist | `claude --help` | all present | HOLDS | - |
| LE-8 | live program-dir counts (spec:157, 389-391) | `ls` counts | 30 / 21 / one enforce switch | HOLDS | - |
| LE-9 | `CLAUDE_CODE_OAUTH_TOKEN` overrides stored login under `claude -p` (spec:209-213, :396) | needs a minted token | not run (human step) | UNVERIFIABLE | MAJOR — SURVIVES (not falsified at tier standard: corroborated by lane codex-frontier; unit F-22) |
| LE-10 | detached lane outlives pump and fires EXIT-trap enqueue (spec:171, :400) | needs the pump | not run | UNVERIFIABLE | MAJOR — SURVIVES (not falsified at tier standard: corroborated by lane edge-case-miner; unit F-20) |
| LE-11 | `-p` envelope carries a parseable cap reset (spec:217-219, :398) | needs a captured envelope | not run | UNVERIFIABLE | MAJOR — SURVIVES (not falsified at tier standard: corroborated by lane edge-case-miner; unit F-22) |
| LE-12 | cache-read weight 0.1x (spec:335) | `grep -n '0\.05x' ~/.claude/CLAUDE.md` | harness pricing says 0.05x | REFUTED | MINOR |

Bake feasibility: THEATRE as written for ship 1 (two of three proof legs cannot pass: LE-1 and LE-4, both SURVIVES). Ship 2 proofs are runnable once LE-9 is settled by the human token step.

### Claude-Only Findings
1. [CRITICAL] cutover-architect — [F-23] tick/1 schema and event vocabulary have no named owner; event kinds and wake_on kinds use two spellings; the bash producer crosses a runtime boundary — member CUT-6 — Verdict: SURVIVES (falsifier: spec:127 vs spec:171-177 differ with no map; spawn-lane.sh:126-135 bash trap writes into python enqueue). Fix: a `tick_schema.py` owner (precedent `admit_schema.py`) with `EVENT_KINDS` and one kind→wake map; spawn-lane.sh shells to `tick_pump.py enqueue`.
2. [CRITICAL] cutover-architect — [F-31] the tick tool boundary is kept in 3 hand copies (pump literal, references/tick.md, /program prose) with no parity check — member CUT-5 — Verdict: SURVIVES (falsifier: no TICK_TOOLS constant or parity check named; interactive /program cannot take --allowedTools). Fix: `TICK_TOOLS` constant, rendered doc, parity check invoked from `.githooks/pre-commit`.
3. [CRITICAL] security-miner — [F-39] long-lived account token in tick/lane env, keychain readable — member Sec-4 — Verdict: SURVIVES (falsifier: no keychain ACL, no env/printenv/security denial, no transcript leak-check, no rotation; founder approved injection, not exposure; token arrives in ship 2).
4. [MAJOR] completeness-reviewer — [F-2] learned-state close check is presence-only ("ignored with a reason" accepts any string; artifact refs unresolved) — member COMP-2 — Verdict: SURVIVES (not falsified at tier standard: outside scope). Fix: enumerated ignore reasons; lane-finished never ignorable; close resolves each grade's artifact.
5. [MAJOR] completeness-reviewer — [F-4] reactive cap failover ship placement contradicts itself (decision 4 vs ship table) — member COMP-4 — Verdict: SURVIVES (not falsified at tier standard: outside scope).
6. [MAJOR] completeness-reviewer — [F-5] "atomic" cutover undefined: no pump gate on `driver: ticks`, no legacy refusal after adopt, no commit point — member COMP-6 — Verdict: SURVIVES (not falsified at tier standard: outside scope).
7. [MAJOR] edge-case-miner — [F-7] event id undefined; duplicate events double-grade — member EC-5 — Verdict: SURVIVES (not falsified at tier standard: outside scope).
8. [MAJOR] completeness-reviewer — [F-14] tick/1 lacks defaults and failure paths for missing/corrupt tick.json, ticks.jsonl, inbox — member COMP-12 — Verdict: SURVIVES (not falsified at tier standard: outside scope). Precedent: admit.py:262-266 refuses on `ledger_unreadable`.
9. [MAJOR] completeness-reviewer — [F-15] rollback incomplete: no inverse for decisions asks, private-harness deletions not restored by a keel revert, no release path — member COMP-14 — Verdict: SURVIVES (not falsified at tier standard: outside scope).
10. [MAJOR] cutover-architect — [F-26] coexistence has no time box before ship 3 — member CUT-12 — Verdict: SURVIVES (not falsified at tier standard: outside scope).
11. [MAJOR] cutover-architect — [F-27] the Overseer Stop check lives in the private guard that ship 3 deletes — member CUT-15 — Verdict: SURVIVES (not falsified at tier standard: outside scope).
12. [MAJOR] cutover-architect — [F-28] two admission deciders during coexistence — member CUT-16 — Verdict: SURVIVES (not falsified at tier standard: outside scope).
13. [MAJOR] cutover-architect — [F-29] role card/rulings copy vs import unstated; `role_brief.py --check-staged` fate unnamed — member CUT-17 — Verdict: SURVIVES (not falsified at tier standard: outside scope).
14. [MAJOR] cutover-architect — [F-30] the mandatory gate runs no tests, so no parity instrument counts; the suite is red (7 failures, 4 errors) — member CUT-18 — Verdict: SURVIVES (not falsified at tier standard: outside scope).
15. [MAJOR] edge-case-miner — [F-33] claim set over 200 events breaks close check 1 or dedupe — member EC-1 — Verdict: SURVIVES (not falsified at tier standard: outside scope).
16. [MAJOR] edge-case-miner — [F-34] 3-per-drain cap bounds a burst, not a day — member EC-13 — Verdict: SURVIVES (not falsified at tier standard: outside scope).
17. [MAJOR] edge-case-miner — [F-35] `decide.py ask` dedupe key undefined — member EC-16 — Verdict: SURVIVES (not falsified at tier standard: outside scope).
18. [MAJOR] edge-case-miner — [F-36] brief 24 KB cap vs batched events has no budget/truncation rule — member EC-25 — Verdict: SURVIVES (not falsified at tier standard: outside scope).
19. [MAJOR] security-miner — [F-40] untrusted text reaches an unattended model holding admit/decide/dispatch verbs — member Sec-6 — Verdict: SURVIVES (not falsified at tier standard: outside scope).
20. [MAJOR] security-miner — [F-41] inbox events unauthenticated; must be wake-hints only — member Sec-8 — Verdict: SURVIVES (not falsified at tier standard: outside scope).
21. [MAJOR] security-miner — [F-42] slug, tick id, event id path components lack a character rule — member Sec-9 — Verdict: SURVIVES (not falsified at tier standard: outside scope).
22. [MAJOR] security-miner — [F-43] no forensics: denied calls unrecorded; verdict rows lack tick id/account — member Sec-10 — Verdict: SURVIVES (not falsified at tier standard: outside scope).
23. [MINOR] completeness-reviewer — COMP-5 stale text: header tier "critical" (admitted standard) and Decision 3 "open founder decision 1" (ruled).
24. [MINOR] completeness-reviewer — COMP-13 Overseer tick brief omits pool duties (`pool --all`, urgent first).
25. [MINOR] completeness-reviewer — COMP-15 close exit 5 and lock-held exits record no matchable cause.
26. [MINOR] cutover-architect — CUT-19 tick_report weights table has no Fable weight; CUT-20 lane_pool has no Claude-only pick function.

### Cross-Examined Disagreements
1. [MAJOR] Rollout order
   Claude position: the cutover and completeness lanes accept a terminal-login pilot that adopts one program in ship 1, provided the owners land first.
   Codex position: codex-frontier wants compatible readers and a read-only shadow pilot first (proposed action compared with the existing manager on the same events), then one adopt with a release drill.
   Resolution: user decision (D-4).
2. [MAJOR] Severity of the delivery-address authorization risk
   Claude position: security-miner rates self-asserted identity CRITICAL (Sec-1, Sec-2).
   Codex position: codex-frontier rates the related AST-3 MAJOR.
   Resolution: converged — merged as F-38 at CRITICAL; the falsifier confirmed it on admit.py:364-376 (SURVIVES).

### Both Codex Reviews Agree (high confidence — different prompts, same conclusion)
(codex-standard and codex-adversarial did not run at this tier; the two Codex lanes that ran agree on these.)
1. [CRITICAL] CB-7 + AST-1 — pre-close one-shot notice consumption and partial-effect rerun (F-6, SURVIVES).
2. [CRITICAL] CB-6 + AST-9 — durable ownership must be separate from the running driver (F-19, SURVIVES).
3. [CRITICAL] CB-8 + AST-6 — requester identity and destination routing across review checkpoints (F-3, SURVIVES).
4. [MAJOR] CB-14 + AST-7 — account selection and cap classification need installed proof (F-22, SURVIVES (not falsified at tier standard: corroborated by four lanes)).

### Coexistence / Contract-Copy Findings (from Cutover Architect)
- Verdict: COEXISTS. Gate read: `.githooks/pre-commit:9-10` runs only `role_brief.py --check-staged` and `tooling/leak-check.py --staged`; no test or parity check runs in the mandatory gate, so no representation qualifies as INSTRUMENT yet.
- Contract × Representation matrix (HRC before → after coexist / post-ship-3): C1 run-state 1 data form + 3 parsers → 4 / 1 (AST-WAKE readers in render_state, build_overview, state_brief, work_state_sources not repointed); C2 Holds + Mode 1 → 1 / **0, rule lost** (CUT-1, SURVIVES); C3 armed wake 2 → 3 / 1 with weaker semantics (CUT-13, SURVIVES); C4 founder questions 3 → 4 / 3 (CUT-2, SURVIVES); C5 admission delivery 1 → 2 / 2 (CUT-3, SURVIVES); C6 requester identity 1 → 1; C7 driver/ownership 2 → 5 / 4 (CUT-4, SURVIVES); C8 tool boundary 0 → 3 / 3 (CUT-5, SURVIVES); C9 schema + vocabulary 0 → ≥3, no owner (CUT-6, SURVIVES); C10 done/live 2 → 3 / 2 (CUT-7, SURVIVES); C11 event handled 0 → 4 (CUT-8, SURVIVES); C12 card + rulings 1 → 2 if copied (CUT-17, SURVIVES); C13 Overseer Stop check 0 → 1 / 0, deleted with its host (CUT-15, SURVIVES); C14 admission decider 1 → 2 / 1 (CUT-16, SURVIVES); C15 weights 1 (no Fable weight, CUT-19 MINOR).
- MIGRATE ledger: AT-WAKE → tick/1 including GRILLING, Role, Hold, Mode and report lines (adopt maps or refuses); R23 validators `work_state.py:265-302` read tick.json; guard wake semantics → close check 4; waiter-notice claim out of the pre-close snapshot; doorbell → overseer inbox enqueue only at overseer adoption; `role_brief` rulings/card imported by `tick_brief.py` (ships 1-2), moved at ship 3 with `.githooks/pre-commit:9` repointed in the same commit; mine_all roots source for handoff_sweep, child_ledger and coverage_audit before delete.
- Sequenced plan: owners first in ship 1 (`tick_schema.py`, `TICK_TOOLS`, `program_driver()` with one lock file, `handled` commit point) → derive (ship 1) → migrate (ship 1) → instrument (`tick_schema.py --check` in `.githooks/pre-commit`) → repoint (ship 2, time-boxed with a dated last-adopt deadline) → delete (ship 3, after repointing org-uuid-check.py and manager_role_hook.py) → straggler probe over the skill dir and `~/.claude/scripts ~/.claude/hooks`.
- Probes: the cutover lane's probe block (lanes/cutover-architect.md, "Probes") counts each contract's representations after the change; the spec's acceptance criteria should run it post-implementation, with the parity check landing in the mandatory gate in the same change.

### Resolved (non-issues after cross-checking)
- No finding was REFUTED (0 of 20 falsified). Premises confirmed as holding: LE-6 (headroom snapshots absent), LE-7 (setup-token and the cited CLI flags exist), LE-8 (program-dir counts; directory drifting, not design-bearing).

### Changes Applied
1. F-6, F-33: one commit record per tick in `tick.json` (prior rev, driver generation, state, input dispositions, effects with operation ids); recovery reruns the model before commit and finishes effects with no model call after; recovery reads `tick.json`; the brief observes only and waiter-notice claims became effects; `handled` keeps unreconciled ids.
2. F-8, F-31, F-38, F-40, F-43: non-bypass permission mode with `TICK_TOOLS`/`TICK_DENY` from one owner, parity check in pre-commit; founder verbs denied to ticks and bound to the recorded Overseer session; every tick verb bound to the pump-written claim; untrusted text fenced, verbs re-validate against ledgers; denials and verdict tick id + account recorded.
3. F-17, F-24, F-25, F-2, F-9, F-14, F-23, F-42: `tick/1` gains holds, mode, report fields, `BLOCKED` and limits; status owns done/live; close check 4 needs a bounded future wake or a live producer; enumerated ignore reasons and resolved artifacts; VIEW only through `tick.py view` plus a close-time diff; named refusals for missing or corrupt files; `tick_schema.py` owns schema, event kinds, wake map and the name rule.
4. F-19, F-13, F-5, F-37: `program_driver()` owns driver, generation and liveness; one driver lock for pump and `/program` with a rev compare-and-swap; drain, sweep and legacy verbs refuse the other driver; adopt has one commit write; five readers flip on the driver.
5. F-1, F-3, F-12, F-16, F-4: ship 1 now carries the founder channel, admission destinations per requester class, `gate --program`, the admission-decided wake and the launchd install; finish line per D-1; cap failover placed in ship 2 only.
6. F-7, F-20, F-21, F-34, F-35, F-36, F-41, F-44: event id and dedupe; lane start receipts, dead-wrapper fallback and adopt attribution; sweep fingerprints, errors never transitions; daily tick cap; ask dedupe key and revision; brief section budgets with slice pointers; events are wake hints; advance order and pre-launch rechecks in the pump.
7. F-22, F-39: ordered account labels with a Claude-only reorder; exit classification where only a cap marks capped; token scoped per D-6.
8. F-26, F-28, F-27, F-15, F-10, F-11, F-29: D-7 deadline; D-5 single decider; Overseer Stop check in its own hook; release inverts asks and restores private-harness backups; every ship 3 consumer named; `handoff_sweep` and `child_ledger` fed by sweep, `coverage_audit` deleted with `mine_all` (its only job is auditing that sweep); card and rulings imported, moved at ship 3 with the pre-commit line repointed.
9. F-32, F-18, F-30: budget from the stripped-tick probe; cost target re-derived on matched program days with 0.05x cache reads, every attempt and output counted; module-shape pass before build; green suite and parity check in the gate.
10. Spec additions from the review process: ship 0 ports spec-review's Claude stages to headless lanes; review admission filed once after the plan with the lane count. U-1 to U-3 are owed probes in the spec's Unverified list, blocking ships 2, 1 and 1. Ships table re-cut to the `ship_plan.py` format.

### Follow-on dispositions
| # | Candidate | Class | Evidence | Disposition | Tracker | Trigger |
|---|---|---|---|---|---|---|
| 1 | launchd sweep agent: plist, installer, PATH/env, keychain from launchd | 1 | spec:166, 181, 329 (COMP-10, SURVIVES) | IN | - | - |
| 2 | CLI tracker adapter for headless ticks (no interactive MCP); eligibility asserted, not proven | 1 | spec:105-106, 355-356; a prior stale-adapter exit 2 | PROBE | - | - |
| 3 | cause line for close exit 5 and drain lock-held exits | 2 | spec:150, 179-180 (COMP-15) | IN | - | - |
| 4 | lane exit-hook ingress, the repeat-failure seam (a prior exit-hook fix and two follow-up fixes); replay the prior exit-hook fix fixture through enqueue | 3 | spec:400 Unverified list | PROBE | - | - |
| 5 | commit and release path for private-harness files changed in ships 2-3 | 4 | spec:305-307, 330 (COMP-14, SURVIVES) | IN | - | - |
| 6 | recovery after a half-applied adopt or release | 5 | spec:290-294, 317 (COMP-6, SURVIVES) | IN | - | - |
| 7 | ship 1 proof merge actor | 6 | spec:92, 329; manager-contract.md:1066-1080, 1312-1316 (COMP-16, SURVIVES) | IN | - | - |
| 8 | per-process token honoured by `claude -p` | 6 | spec:396-397 | PROBE | - | - |

### Unknowns
| U-ID | Claim | Why unproven | Probe | Time-box | Blocks ship |
|---|---|---|---|---|---|
| U-1 | Per-account `CLAUDE_CODE_OAUTH_TOKEN` overrides the stored login under `claude -p` from the installed LaunchAgent, and a real cap returns a parseable reset that is distinguishable from auth failure (LE-9, LE-11, AST-7; F-22 SURVIVES) | no token minted; no cap envelope captured | mint one setup-token per account (human step), then `CLAUDE_CODE_OAUTH_TOKEN=<tok> claude auth status` and a 1-turn `claude -p` under launchd per account, retaining a redacted request id and attributable account evidence; capture one real cap envelope and check for a reset field; expected: two distinct accounts, a reset timestamp present | 4h | ship 2 |
| U-2 | A lane detached by the pump outlives it and fires its EXIT-trap enqueue; headless ticks can read the tracker through a CLI adapter (LE-10; F-20 SURVIVES; follow-on rows 2, 4, 8) | no pump or TICK_PROGRAM producer exists; no headless adapter run | launch one lane via `nohup`/`setsid` from a parent that exits first and confirm the inbox file appears; replay the prior exit-hook fix fixture through enqueue; run the tracker adapter from a bare `claude -p` with no MCP; expected: one lane-finished event, adapter exit 0 | 3h | ship 1 |
| U-3 | A stripped tick launch from its real cwd has a known cold floor and denies a disallowed tool (LE-1, LE-3; F-32, F-8 SURVIVES) | the 40k number traces to nothing; measured floor ≥61,950 is unstripped | one `claude -p` tick with the named stripping flags, cwd, `--permission-mode dontAsk`, `--allowedTools` and `--disallowedTools`; print first-request input + cache tokens and attempt one disallowed tool; expected: printed floor and a captured denial | 2h | ship 1 |

### Founder decisions (ruled 2026-11-30 by the coordinating session, each the recommended answer)
| D-ID | Decision | Ruling | Blocks |
|---|---|---|---|
| D-1 | What is ship 1's finish line, given no actor may merge (F-16)? | Ruled: PR opened, CI green, graded, parked on a recorded merge ask in decisions.jsonl. No unattended merge. | spec merge |
| D-2 | Does the 40k tick budget stand (F-32)? | Ruled: no. The budget is set from the U-3 stripped-tick probe, and the 25% target and 50% hard fail are re-derived on matched program days. | spec merge |
| D-3 | Does the founder channel move into ship 1 (F-1)? | Ruled: yes. `decide.py ask/answer/round` and `decisions.jsonl` ship in ship 1 with the pilot. | ship 1 |
| D-4 | Read-only shadow pilot before the first adopt (Astra rollout)? | Ruled: yes. One short read-only shadow run before the first adopt, then adopt one program with a release drill. | ship 1 |
| D-5 | Who is the single admission decider during coexistence (F-28)? | Ruled: the standing Overseer session is the only admission decider until the overseer program is adopted. | ship 2 |
| D-6 | Is the token's exposure to tick/lane Bash acceptable as approved (F-39)? | Ruled: injection stays, scoped: keychain access limited to the pump, env-printing and keychain-reading commands denied to ticks, leak-check over tick transcripts, a rotation step. | ship 2 |
| D-7 | What dated deadline bounds coexistence before ship 3 (F-26)? | Ruled: last adopt within 14 days of ship 2 landing; ship 3 within 7 days of the last adopt. | ship 3 |
### Carried obligations
| ID | Obligation | Proof | Owner | Close-by |
|---|---|---|---|---|
| F-6, COMP-7, CB-7, CUT-8, EC-14, AST-1, AST-5, EC-15 | SURVIVES: one durable commit point; post-commit recovery finishes effects without a model call; observational brief; launch results recorded | test: kill-the-pump fixture at every boundary asserts one request, one waiter delivery, one lane writer | manager-ticks build | 2026-12-12 |
| F-8, COMP-8, Sec-3, LE-3, CB-15 | SURVIVES: tick launch uses a non-bypass mode with allow and deny lists | probe: U-3 negative tool probe captures a denial | manager-ticks build | 2026-12-12 |
| F-3, COMP-3, CUT-3, CB-8, AST-6 | SURVIVES: `_deliver` destination kinds per requester class; identity carried through both review checkpoints | test: copied-ledger rehearsal across mixed drivers delivers once per destination | manager-ticks build | 2026-12-19 |
| F-38, Sec-1, Sec-2, Sec-7, AST-3 | SURVIVES: verbs bound to pump-set TICK_PROGRAM; founder verbs denied to ticks | test: a tick calling `admit.py ruling` or another program's withdraw is refused | manager-ticks build | 2026-12-12 |
| F-17, CB-4, CUT-1, CUT-14, EC-23 | SURVIVES: tick/1 carries holds, mode and the report fields; adopt maps or refuses | test: adopt fixture with Hold:/Mode:/GRILLING round-trips into tick.json and R23 validators fire | manager-ticks build | 2026-12-12 |
| F-19, CB-6, CUT-4, AST-9 | SURVIVES: one `program_driver()` owner; a WAITING tick program is never abandoned | test: waiting owner past 24h with a folded mission and an open thread gets no takeover offer | manager-ticks build | 2026-12-12 |
| F-1, COMP-1, CUT-2 | SURVIVES: ship 1 has a founder channel; render_state reads decisions.jsonl | test: pilot tick that asks passes close check 5 and the round prints the ask | manager-ticks build | 2026-12-12 |
| F-32, LE-1, AST-4, AST-8 | SURVIVES: budget set from a printed stripped-tick floor; cost compared on matched program days with completed work | probe: U-3 cold-floor print; tick_report on frozen cohort windows | manager-ticks build | 2026-12-12 |
| F-24, CUT-7, EC-24, EC-11 | SURVIVES: tick.json status owns done/live; a blocked state the sweep skips; DONE-program events refused | test: state_index reads tick status; sweep skips a blocked program | manager-ticks build | 2026-12-12 |
| F-23, CUT-6 | SURVIVES: `tick_schema.py` owns tick/1, EVENT_KINDS and the kind→wake map | test: enqueue with an unknown kind fails loud; `tick_schema.py --check` in pre-commit | manager-ticks build | 2026-12-12 |
| F-31, CUT-5 | SURVIVES: TICK_TOOLS constant with a parity check in the mandatory gate | test: pre-commit parity check fails when /program names a verb outside TICK_TOOLS | manager-ticks build | 2026-12-12 |
| F-39, Sec-4 | SURVIVES: token exposure scoped per D-6 | probe: tick attempts `printenv` and `security find-generic-password` and both are denied; leak-check over tick transcripts finds no token | manager-ticks build | 2026-12-19 |
| F-2, COMP-2 | SURVIVES: enumerated ignore reasons; artifact references resolve | test: lane-finished marked ignored, or a grade with a missing artifact, exits 5 | manager-ticks build | 2026-12-12 |
| F-4, COMP-4 | SURVIVES: one ship placement for reactive cap failover | test: ship table and decision 4 agree (spec text check at review) | spec author | 2026-12-05 |
| F-5, COMP-6 | SURVIVES: drain/sweep refuse non-ticks programs; legacy refuses after adopt; adopt has one commit point | test: crash between adopt steps leaves exactly one driver | manager-ticks build | 2026-12-12 |
| F-7, EC-5 | SURVIVES: event id defined and deduped | test: duplicate lane-finished grades once | manager-ticks build | 2026-12-12 |
| F-9, EC-30, Sec-5 | SURVIVES: VIEW-only write enforced | test: tick edit outside VIEW makes close exit 5 | manager-ticks build | 2026-12-12 |
| F-10, COMP-9, CUT-9, CUT-11, CB-11, CB-3 | SURVIVES: every ship 3 consumer named and repointed | probe: straggler grep over skill dir and `~/.claude/scripts ~/.claude/hooks` prints 0 | manager-ticks build | 2026-12-31 |
| F-11, CUT-10, CB-5 | SURVIVES: handoff_sweep, child_ledger, coverage_audit have a roots source | test: handoff_sweep runs green after mine_all deletion | manager-ticks build | 2026-12-31 |
| F-12, COMP-10, CB-12 | SURVIVES: launchd pump/sweep install path in ship 1 | drive: install the LaunchAgent and see one sweep tick in its log | manager-ticks build | 2026-12-12 |
| F-13, COMP-11, EC-18 | SURVIVES: one lock + rev CAS | test: concurrent interactive and pump close; one wins, the other exits on rev mismatch | manager-ticks build | 2026-12-12 |
| F-14, COMP-12 | SURVIVES: defaults and refusal paths for missing/corrupt files | test: corrupt tick.json, ticks.jsonl and inbox JSON each refuse with a named exit | manager-ticks build | 2026-12-12 |
| F-15, COMP-14 | SURVIVES: rollback inverse for asks and a release path for private-harness changes | drive: release drill on the pilot restores AT-WAKE and the Stop guard | manager-ticks build | 2026-12-19 |
| F-16, COMP-16, LE-4 | SURVIVES: ship 1 finish line per D-1 | drive: pilot reaches the D-1 finish line with three closed ticks.jsonl rows | manager-ticks build | 2026-12-12 |
| F-18, CB-2 | SURVIVES: hotspot edits stay behind named owners | test: module-shape review of the edited hotspots before build | manager-ticks build | 2026-12-08 |
| F-20, CB-9, EC-2, EC-3, LE-10 | SURVIVES: durable start receipt, sweep liveness fallback, in-flight lanes attributed at adopt | probe: U-2 detached-lane EXIT-trap probe | manager-ticks build | 2026-12-12 |
| F-21, CB-13, EC-6, EC-7 | SURVIVES: last-seen fingerprint; errors never read as transitions | test: error and empty tracker bodies produce no event | manager-ticks build | 2026-12-12 |
| F-22, CB-14, EC-21, LE-9, LE-11, AST-7 | SURVIVES: ordered account list; exit classification; installed identity and cap proof | probe: U-1 two-account and real-cap probe | founder (token mint) + manager-ticks build | 2026-12-19 |
| F-25, CUT-13, EC-12, AST-2 | SURVIVES: check 4 requires a future bounded wake or a live producer and a next action | test: past wake_at and producerless wake_on exit 5 | manager-ticks build | 2026-12-12 |
| F-26, CUT-12 | SURVIVES: dated coexistence deadline per D-7 | test: spec carries the date (review check) | spec author | 2026-12-05 |
| F-27, CUT-15 | SURVIVES: Overseer Stop check hosted in a surviving file | test: Stop check fires after guard deletion | manager-ticks build | 2026-12-19 |
| F-28, CUT-16 | SURVIVES: one admission decider per D-5 | test: standing session refused on admit verbs once Overseer ticks run | manager-ticks build | 2026-12-19 |
| F-29, CUT-17 | SURVIVES: tick_brief imports role_brief; pre-commit line repointed at ship 3 | test: pre-commit runs green after ship 3 | manager-ticks build | 2026-12-31 |
| F-30, CUT-18 | SURVIVES: parity check in the mandatory gate; red suite fixed or quarantined | test: `.githooks/pre-commit` runs the parity check; unit suite green | manager-ticks build | 2026-12-12 |
| F-33, EC-1 | SURVIVES: full claim receipt kept until reconciled | test: 250-event claim closes and dedupes | manager-ticks build | 2026-12-12 |
| F-34, EC-13 | SURVIVES: per-day tick cap | test: a day of bursts stops at the daily cap | manager-ticks build | 2026-12-12 |
| F-35, EC-16 | SURVIVES: ask dedupe key | test: repeat ask on the same subject yields one row | manager-ticks build | 2026-12-12 |
| F-36, EC-25 | SURVIVES: brief section budget and truncation rule | test: oversized batch truncates with a slice pointer under 24 KB | manager-ticks build | 2026-12-12 |
| F-37, CB-10 | SURVIVES: named mixed-mode readers flip on driver=ticks | test: render and overview show a ticked program correctly | manager-ticks build | 2026-12-12 |
| F-40, Sec-6 | SURVIVES: untrusted text fenced; verbs re-validate against ledgers | test: injected instruction in a lane outfile causes no verb call | manager-ticks build | 2026-12-12 |
| F-41, Sec-8 | SURVIVES: inbox events are wake-hints only | test: forged founder-answered event changes no ledger state | manager-ticks build | 2026-12-12 |
| F-42, Sec-9 | SURVIVES: path-component character rule | test: slug with `../` is refused | manager-ticks build | 2026-12-12 |
| F-43, Sec-10 | SURVIVES: denials recorded; verdict rows carry tick id and account | test: a denied call writes a forensics row | manager-ticks build | 2026-12-12 |
| F-44, AST-10 | SURVIVES: advance order and launch rechecks in pump code | test: the advance tick ordering tests ported to the pump pass | manager-ticks build | 2026-12-12 |
| UX-1 | The founder round (`decide.py round`) prints every open ask with its program and recommended answer within its line cap | drive: run a round with asks from two programs on two accounts and read the output | manager-ticks build | 2026-12-19 |
| UX-2 | The `/program` interactive tick takes the lease, shows the tick brief and releases on exit | drive: open `/program` on the pilot while the pump is idle, then while a pump tick holds the lock | manager-ticks build | 2026-12-12 |
| PRE-MERGE DRIVE | Ship 1 pump + close + inbox seam on the installed LaunchAgent | drive: one pilot event end to end (enqueue → drain → tick → close → intent launch → lane-finished) with the kill-the-pump fixture, on the terminal login | manager-ticks build | 2026-12-12 |
