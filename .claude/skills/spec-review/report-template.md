# Spec-review report template

The synthesis agent writes `<run-dir>/review-report.md` to this shape. Section order is fixed; sections with
no content are omitted except the opening section, the header block, the lane manifest and the falsifier-wave line.
The pipeline checks mechanically (scripts/run_dir.py `check-report` + scripts/validate_review_report.py):
the one canonical `### Falsifier wave:` line with the real counts; every CRITICAL/MAJOR id from any lane
envelope present with a REFUTED/SURVIVES verdict on its line (SURVIVES with a "not falsified at tier" note when the tier's falsifier scope excludes it; when an admission's falsifiers_max 0 left a unit unjudged, its ids appear ONLY on its prescribed UNFALSIFIED status line and its own Carried obligations row with the prescribed Obligation cell if owed, both copied from the writer's brief, and the falsifier line then carries "(falsifiers_max 0)" before the dash; it carries "(0 owed)" there when every unit was corroborated or exempted by the ceiling stop); every lane in the manifest as run or
`SKIPPED (gate: <reason>)`; a round-1 frontier-judge result; no unfilled placeholders;
a `### Carried obligations` table with a non-empty Proof cell for every owed CRITICAL/MAJOR id (any lane),
and, at tier critical, a PRE-MERGE DRIVE and a POST-DEPLOY BAKE row with owner and close-by date;
at standard/critical (and light with a runtime path) a `### Follow-on dispositions` table where every row has
evidence and one disposition; a `### Unknowns`
row with probe, time-box and blocked ship for every PROBE; a recommended answer on every founder decision owed.
Every tier: `### What this spec is about` comes first, its three lines filled in plain language with no ids, paths or
code names (the reader has never seen the spec), and every Founder decisions owed row has an `In plain words` cell held
to the same rule. A HARD STOP banner goes right after that section.
Every tier: a `### Cut from this spec` section with at least one `- <item to cut> -> <tracker id | dropped>` line, and at most 5
distinct must-fix finding ids in Carried obligations (a 6th+ only with a `Founder override: <reason>` line; a legal `WORDS:` row is
owed but outside this cap). Where legal-auditor ran, every LEGAL id is under `### Legal items for the founder`. Completion rules (standard/critical): a `### Done scenario:` header line;
Carried obligations rows with Scope `NOW` and a Repro on every NOW finding row, and no deferral phrase (`at bake`,
`during bake`, `post-deploy will confirm`, `verify in prod`, `confirm live`) in a NOW row's Proof or Repro except
the POST-DEPLOY BAKE row. A re-review (`### Review round:` 2) carries the `### Spec delta:` line; growth over
twice the deletions with no NOW item added says `scope-growth` and is a founder decision owed. Where
primitive-reuse-auditor ran, a `### Primitive map` table.

Severity vocabulary: CRITICAL (security, data loss, compliance, rollback safety; block ship) / MAJOR
(correctness, availability, contract break; fix before release) / MINOR (performance, cosmetic, edge
case). Verdict words map critical->CRITICAL, high->MAJOR, medium->MAJOR if user-facing else MINOR, low->MINOR.
ELEVATE and CAUTION (research lane) are NOT on this scale; they live in Industry Insights only.

Consensus rules: 2+ lanes agree = high confidence (a severity boost, not just a dedup key); a finding only
one lane raised is a possible blind spot of the others; a split between lanes on a REPO FACT is settled by the falsifier
that read the seam, only genuine judgment splits stay under Cross-Examined Disagreements. An unrefuted
CRITICAL keeps its severity (downgrade guard). Never inject EC/Sec/Obs/DRIFT tables into the spec.

```markdown
## Spec Review — Final Report

### What this spec is about
- What it is: <one or two plain sentences: the thing being built or changed>
- Who it is for: <the people who use it or are affected>
- What changes when built: <what they can do, or what stops going wrong, that is not true today>

### Spec: <filename>
### Done scenario: <verbatim from the Why block: the command or test path, the environment/fixture, the expected terminal state>
### Review round: <n, from the writer's brief>
### Spec delta: +<A>/-<D> lines, <N> NOW items added<; " — scope-growth" when A > 2xD and N is 0> (re-reviews only)
### Profile: <full | standard | light | hotfix> (tier <critical | standard | light | hotfix>) — runtime path: <touched runtime or portal path | none> — dropped lanes: <none | list, each `SKIPPED (gate: <reason>)`>
### Lane plan: <the block the pipeline gave you, verbatim: tier, planned vs ran lane counts, advisory budget, manifest files, per-lane reasons>
### Lane manifest
(Reproduce the manifest table the pipeline gave you VERBATIM: every lane is `run`, `FAILED`, or `SKIPPED (gate: <reason>)`. Add the Investigation Workflow as `run (brief: <path>)` or `SKIPPED (gate: <reason>)`.)
### Falsifier wave: <N> dispatched over <M> CRITICAL/MAJOR — <R> REFUTED, <S> SURVIVES.
### Standard Verdict: <approve|needs-attention|timed-out>
### Adversarial Verdict: <approve|needs-attention|timed-out>
### Research Verdict: <N elevate suggestions / M cautions / timed-out>
### Frontier Verdict: <approve|approve-with-changes|redesign>
### Investigation Verdict: <N verified elevations / M cautions / brief path / skipped / timed-out>
### Spec Drift Verdict: <clean|N candidates|N investigators|timed-out>

### Consensus Issues (2+ reviewers)
(Here and in Single-Lane Findings, the first sentence says what goes wrong and for whom, before any mechanism.)
1. [F-1] [CRITICAL] <issue> — flagged by: <which reviewers>
   Confidence: <0.0-1.0> | File: <path>:<line>
   Recommendation: <specific fix>
...

### Single-Lane Findings (one lane raised it — possible blind spot of the others)
1. [F-2] [severity] <title> — flagged by: <lane>
   Body: <finding body>
   File: <path>:<line_start>-<line_end> | Confidence: <score>
   Recommendation: <recommendation>
...

Every Consensus/Single-Lane finding carries a stable `F-N` ID (assigned once, at merge time — never renumbered across report revisions), the same way EC-/Sec-/Obs-/LE- rows carry theirs. The falsifier wave (synthesize stage) and the validator (below) refer to findings by these IDs.

### Edge Cases (from Edge-Case Miner — semantic boundary enumeration)
Kept in its own section — boundary enumeration is structurally different from
defect-hunting. Output is the EC-N table from `prompts/edge-case-miner.md`,
filtered to omit any `Spec Coverage: EXPLICIT` rows (which shouldn't occur).

| EC-ID | Entity / Operation | Boundary | Spec Coverage | Recommended Resolution | Severity |
|---|---|---|---|---|---|
| EC-1 | … | … | MISSING / IMPLICIT | <one-line spec-text addition> | CRITICAL / MAJOR / MINOR |

CRITICAL/MAJOR rows with `Spec Coverage: MISSING` are auto-applied to the spec
in the SKILL.md Step 5c fix step (same path as other consensus issues). MINOR rows are reported but
not auto-applied. IMPLICIT rows trigger a one-line spec clarification — make
the implication explicit.

### Security Findings (from Security Miner — project-policy audit)
Kept in its own section — security policy violations are project-specific
and structurally different from generic defect-hunting. Output is the Sec-N
table from `prompts/security-miner.md`. Every row cites a source policy
(`docs/security-policy.md`, `CLAUDE.md`/`AGENTS.md`, or — if the project has
them — `docs/PRODUCT-RULES.md` / `docs/PLATFORM-INVARIANTS.md`).

| Sec-ID | Category | Spec Section | Violation | Severity | Recommended Resolution |
|---|---|---|---|---|---|
| Sec-1 | <1-8> | §X.Y | <policy-violation description> | CRITICAL / MAJOR / MINOR | <spec-text fix> |

CRITICAL/MAJOR Security rows are auto-applied to the spec in the SKILL.md Step 5c fix step (same
path as Edge Cases and other consensus issues). MINOR rows are reported but
not auto-applied. If a CRITICAL row touches a surface outside the spec's
scope (e.g. spec is about feature X but security finding is about platform
primitive Y), file a separate GitHub issue rather than expanding scope —
hand the rationale to the user as part of the Final Report.

### Observability & Traceability Findings (from Observability Auditor)
Kept in its own section — a spec's production telemetry plan is structurally
different from defect-hunting. Output is the Obs-N table from
`prompts/observability-auditor.md`. Each row names the checklist category (1-12)
or the project's own observability convention it maps to.

| Obs-ID | Category | Spec Section | Gap | Severity | Recommended Resolution |
|---|---|---|---|---|---|
| Obs-1 | <1-12> | §X.Y | <what the spec is silent on / gets wrong> | CRITICAL / MAJOR / MINOR | <one-line behavioral spec-text fix> |

CRITICAL/MAJOR Observability rows are auto-applied to the spec in the SKILL.md Step 5c fix step (same
path as Edge Cases and Security) — but as a **one-line behavioral statement in
prose** (e.g. "the run's terminal status is persisted to the run store, not
inferred from the dispatch ack"), NEVER as a pasted Obs-N table. MINOR rows are
reported, not auto-applied. A CRITICAL row that touches a surface outside the
spec's scope (e.g. the project has no correlation-id primitive at all) → file a
separate issue rather than expanding scope.

### Live-Evidence Premise Audit (from the Live-Evidence Auditor)
Kept in its own section — falsified live-state premises are structurally
different from prose defect-hunting. Output is the LE-N table from
`prompts/live-evidence-auditor.md`, plus the budget-traceability table and the
bake-feasibility verdict.

| LE-ID | Premise (spec §) | Check run | Result | Verdict | Severity |
|---|---|---|---|---|---|
| LE-1 | … | <exact command/query> | <observed> | HOLDS / REFUTED / UNVERIFIABLE | CRITICAL / MAJOR / MINOR |

CRITICAL/MAJOR REFUTED rows are auto-applied to the spec in the SKILL.md Step 5c fix step as prose
fixes (correct the premise and whatever design rested on it). UNVERIFIABLE
rows are listed as explicit open risks — never silently dropped. A
`bake-feasibility: THEATRE` verdict is always at least MAJOR.

### Spec Drift Findings (from Spec Drift Scout + optional investigators)
Kept in its own section — this lane checks whether the target spec is drifting
from recently pushed changes, dirty/in-progress worktrees, sibling specs,
architecture changes, feature work, test plans, and review artifacts across the
same local project scope.

**Scope scanned:** <N worktrees/repos scanned; fetched refs or local-only; skipped roots>

| Drift ID | Severity | Evidence | Impact | Recommended Action | Decision |
|---|---|---|---|---|---|
| DRIFT-1 | CRITICAL / MAJOR / MINOR | <worktree/spec/file/commit> | <what goes stale/conflicts> | update-current-spec / update-other-spec / amend-both / sequence-after / combine-specs / move-section / split-new-spec / create-missing-spec / mark-intentional / no-action | applied / user-decision-needed / noted, not owed |

When sibling specs under one map share a contract, reproduce the scout's Contract Agreement table
(| Shared contract | Spec A says | Spec B says | Agree? | Action |); each NO row is a MAJOR DRIFT row with
`amend-both` or `sequence-after`, and the no-build-past-sequencing-drift gate applies to both specs.

CRITICAL/MAJOR drift findings with `update-current-spec` are auto-applied when
the change is unambiguous and inside the target spec's scope. Findings that
touch sibling specs, other active worktrees, spec consolidation, moving sections,
or creating a new spec require explicit user decision —
do not silently edit another worktree. `mark-intentional` requires user
confirmation and should become project memory if accepted.

### Cross-Examined Disagreements
1. [severity] <topic>
   Position A: <position> (<lanes>)
   Position B: <position> (<lanes>)
   Independent answer: <which holds and why | unavailable>
   Resolution: <user decision / converged / escalated>
...

### Standard and Adversarial Reviewers Agree (high confidence — different prompts, same conclusion)
1. [severity] <standard finding> + <adversarial finding> — same file/concern
...

### Provider-Fit / Build-vs-Adopt (from Provider-Fit Auditor)
Its CRITICAL/MAJOR *defect* findings (hand-building what a class owns; a wrongful-adopt that
flattens a boundary / duplicates a live subsystem / routes regulated data upstream of
redaction) are classified with the other defects above and auto-applied as prose fixes when
in scope. Surface its explicit **build-vs-adopt call** separately here as a decision surface —
it is not severity-ranked against defects:

- Workload access pattern: <on-demand / persistent-workspace / batch / stream / …>
- [ADOPT <capability-class>] — <why the class owns it; the thin adapter seam that survives> · Verified: <investigation lane / yes-no>
- [BUILD / KEEP-OWNED] — <which tripwire disqualified adoption: boundary-flattening / live-subsystem-duplication / regulated-data-upstream / buys-nothing> ; scope any vendor to <the surface your stack physically cannot reach>
- [GATE] — substrate swap must land as a gated spike with a measured cost bake + adapter seam

### Primitive map
(from the Primitive-Reuse Auditor — every tier it ran)
One row per capability the spec needs. REUSE/EXTEND name the existing primitive with a file:line; NEW states why
no existing primitive can express it (a NEW without a reason is a MAJOR "parallel architecture" finding above).

| Capability | Existing primitive (file:line) | Verdict | Reason if NEW |
|---|---|---|---|
| <what the spec needs> | <path>:<line> <name> | REUSE / EXTEND / NEW | <why nothing existing expresses it, NEW only> |

### Constraint Reconciliation (from the Constraint Reconciler — standard/critical)
One line per RECON-N conflict: the constraint the spec adds or tightens and the lifecycle it cannot survive, each
with its anchor, the failing sequence, and the smallest reconciliation. `None found` when every pair holds.

- [RECON-N] [CRITICAL|MAJOR|MINOR] <constraint> (<spec section or file:line>) vs <lifecycle> (<file:line>): <sequence that breaks> — <smallest reconciliation> — <SURVIVES|REFUTED|not falsified at tier>

### Coexistence / Contract-Copy Findings (from Cutover Architect — when dispatched)
Its CRITICAL rows (a contract left at ≥2 hand-maintained representations with no
gate-invoked parity instrument; a new plane/profile/twin with no named shared owner) are
classified with the other defects above and auto-applied as prose fixes when in scope.
Surface the structural plan itself here — it is the spec's architecture section, not a
severity row:

- Verdict: STRUCTURED | COEXISTS | SKIPPED (greenfield)
- Contract × Representation matrix (HRC before → after) with `file:line` per cell
- MIGRATE ledger — what moves into each owner before its copies are deleted
- Probes that print the count after the change — and the spec's acceptance criterion that runs them post-implementation (an INSTRUMENT lands in the mandatory gate in the same change)

### System 1 Intelligence (from the System 1 Elevation lane — when dispatched)
Its CRITICAL/MAJOR rows (a model on an authorization / money / irreversible-write path with no
deterministic confirmation; a hard-coded decision the spec's own goals show will fail; a model
placement with no fallback, evaluation or spend bound) are classified with the other defects
above and go through the falsifier wave like any finding. List EVERY S1- id here (the report
check fails on a missing one); its ELEVATE items are a decision surface, never auto-applied:

- Decision inventory: <N decision points — X ELEVATE / Y KEEP-RULE / Z GUARD / W DYNAMIC>
- [S1-N] [ELEVATE | GUARD | DYNAMIC] <where (spec §)> — replaces "<quoted rule>" · envelope <p95, cost/call> · fallback <rule> · eval <labelled set + promotion bar> · <needs grounding: S1-Hn | grounded>
- Recommended decision architecture: <the decision seam(s), model tier, registry, rollout order shadow → guarded → default>
- Research hand-offs (for the main loop to send to the investigation skill; never auto-applied):
  - [S1-Hn] <one narrow question> — grounds S1-N · <answered by investigation brief <path> | open>

### Industry Insights (elevation, not defects) — Research Auditor + Investigation Workflow
Kept in its own section on purpose — elevation suggestions are NOT severity-ranked against defects. Present as a separate decision surface. **Two independent lanes feed it:** the Industry Research Auditor (external-only) and the Investigation Workflow (code-grounded, adversarially verified in code). Merge them per theme:
- Where **both lanes agree** on an ELEVATE/CAUTION → mark `lane: both` = high confidence.
- Where only the **investigation lane's *verified* evidence** supports a point → keep it (it cleared the in-code verify partition).
- Where a research-auditor ELEVATE/CAUTION is **unverified** by the investigation lane → flag it `(unverified)` and leave the call to the user; never auto-apply it.
- The investigation brief lives at `docs/investigations/…` — cite it as a source for the points it grounds.

**Theme: <spec theme>**
- [ELEVATE] <OSS library or industry pattern> — <repo URL or blog URL> — `lane: research | investigation | both`
  Why it fits: <one line> | Evidence: <file:line or live URL> | Refactor suggestion: <concrete change>
- [CAUTION] <spec claim vs. established practice> — <authoritative URL> — `lane: research | investigation | both`
  What the spec says: <quote> | What the source says: <quote> | Verified: yes/no | Your call: adopt / reject / flag

**Theme: <next spec theme>**
...

### Resolved (non-issues after cross-checking)
- <finding> — resolved because <reason>
...

### Changes Applied
1. <what was changed and why>
...

### Cut from this spec
Mandatory at every tier: scope this spec should remove to reach the smallest working feature (at least one line).
Each line names the item and where it goes:
- <item to cut> -> <tracker id | dropped>

### Follow-on dispositions
The completeness-reviewer's evidence-backed candidates, with disposition `IN` (spec edit), `PROBE` (a row in
Unknowns) or `NOTED` (see Step 5c). Without candidates, write `no candidates: <classes checked>`.

| # | Candidate | Class | Evidence | Disposition |
|---|---|---|---|---|
| 1 | <candidate> | <1-6 or other> | <spec line / file:line / PR / ledger row> | IN / PROBE / NOTED |

### Unknowns
Every unresolved claim about the acceptance path or an in-force rule: an uncaptured external sample, a deployed limit
(synth/diff, quota and import listings), a read-only dry run of EACH seam on real target bytes (per seam: the first
failure masks the next), fixture readiness for every drive or bake leg, and for a performance goal a full-path trace
with per-hop timing. Run each read-only, time-boxed probe before the affected build and apply its result to the spec before fix verification. At most 3
rows: merge probes that share a seam, or add `probe cap override: <reason>` under the table. Probes run on the
cheapest lane class (Haiku or Sonnet, never Opus).

| U-ID | Claim | Why unproven | Probe | Time-box | Blocks ship |
|---|---|---|---|---|---|
| U-1 | <the assumption> | <never measured / sample missing> | <command, target, expected value> | <e.g. 2h> | <ship name or none> |

### Founder decisions owed
Every open default, ruling, signature or ADR status change a ship needs. Grilled in ONE round (recommended answer
first) before the spec merges, so the spec merges once, after review fixes and rulings are applied. Each row must
make sense to someone who has not read the spec.

| D-ID | Decision | In plain words | Recommended answer | Blocks |
|---|---|---|---|---|
| D-1 | <the question> | <what it is about, what each choice changes and for whom> | <answer that "yes" settles> | <ship name or spec merge> |

### Legal items for the founder
Every LEGAL finding of the legal-auditor, with its id, plus each new WORDS sentence that gives customers less than the old one.
A list for the founder only: no obligation, no ticket, and nothing waits on it. Omit the section when there is none.
- LEG-<n>: <the legal question and who it is about, in plain words>

### Noted, not owed
List the finding ids, verdict and reason that each item falls outside Step 5c. Keep these ids out of Carried obligations.

### Carried obligations
The review-to-build closure table: one row per owed CRITICAL/MAJOR finding from ANY lane
(EC/Sec/Obs/LE ids and every F-N unit; one row may list several ids), plus one `UX-N` row per interaction/UX acceptance line the spec states.
Proof names the test, probe, drive or bake that closes the row ("TBD" or "owed" alone is refused).
Tier rows: `standard` with runtime or portal behavior adds a PRE-MERGE DRIVE row (portal: preview with
real auth; backend: staging/test-org probe of the changed seam; interaction UI: a browser scenario);
`critical` adds a PRE-MERGE DRIVE and a POST-DEPLOY BAKE row. Drive, bake and owed rows need an owner
and a close-by date (YYYY-MM-DD). The build PR reproduces this table with each row's receipt.
For each owed finding, use Scope `NOW`. Repro cites the affected file:line plus the failing acceptance test
or probe, or reads `in-force rule: <citation and conflict>` with a file:line anchor. At most 5 distinct must-fix finding
ids, each blocking the acceptance path or breaking a one-way-door rule; a 6th+ needs a `Founder override: <reason>` line.
A legal WORDS finding is owed in the same ship but outside that cap: its Obligation starts `WORDS:` and it needs no Repro.

| ID | Obligation | Scope | Proof | Repro | Owner | Close-by |
|---|---|---|---|---|---|---|
| F-1, EC-3 | <what must be true in the build> | NOW | test: `<test name>` | <path>:<line>; test `<test name>` fails today | - | - |
| F-2, LEG-1 | WORDS: <page>: replace "<old sentence>" with "<exact new sentence>"<; material: notice goes out first, release waits out the notice period> | NOW | test: `<check that the page carries the new sentence>` | - | - | - |
| UX-1 | <the stated interaction acceptance line> | NOW | drive: <browser scenario> | - | <owner> | <YYYY-MM-DD> |
| PRE-MERGE DRIVE | <the changed seam> | NOW | drive: <preview / staging probe / browser scenario> | - | <owner> | <YYYY-MM-DD> |
| POST-DEPLOY BAKE | <the live signal watched> | NOW | bake: <metric/alarm and window> | - | <owner> | <YYYY-MM-DD> |
```
