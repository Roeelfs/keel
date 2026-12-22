# The spec → review → test flow

keel's three big skills form a pipeline: write a spec, review it with a panel of
models, then plan and execute real tests against the implementation. The throughline
is **judging work against intent, by independent perspectives, with evidence** —
the three things a single agent reviewing its own output cannot give you.

## spec-review — a panel, not a mirror

[`.claude/skills/spec-review/`](../.claude/skills/spec-review/)

A long session that produces a spec accumulates blind spots: the author (human or
model) is too close to it. `spec-review` breaks that with a linear, no-compaction
flow:

1. **Mine the session's decisions.** `claude-sessions` turns the transcript that
   produced the spec into structured JSON — user-turn windows, files edited,
   commits, rejected alternatives. A dossier agent distills it. Now reviewers can
   check the spec against what you actually *decided*, not just what got written
   down. (Skippable if the spec arrived from elsewhere.)

2. **Dispatch the reviewers in parallel**, each a native Claude agent with one job, a
   fresh context and no sight of the others' findings. `critical` runs the full set
   below; lighter tiers run a subset, and a fired gate adds its own lane (ADR, legal,
   cutover, live evidence, dependencies and so on). `lanes.json` owns the list:

   | Lane | Model | Job |
   |------|-------|-----|
   | Completeness | Sonnet | Does the spec honor the mined decisions and corrections? |
   | Codebase verifier | Sonnet | Do referenced files exist? Duplicates? Stale code? |
   | Constraint reconciler | Sonnet | Does every value the spec adds or tightens survive each lifecycle it must live through? |
   | Primitive-reuse auditor | Sonnet | Does the spec rebuild something the codebase already has? |
   | Provider-fit auditor | Sonnet | Build-vs-adopt, run both ways — does a provider class already own this capability, and does the *inherited* architecture the spec extends rest on a measured premise? |
   | Observability auditor | Sonnet | Does the change ship its own telemetry and terminal status? |
   | Spec-drift scout | Sonnet | Scans sibling worktrees/specs/recent pushes for parallel work that conflicts |
   | Standard reviewer | Sonnet | One unscoped read for completeness, correctness, feasibility |
   | Research auditor | Sonnet | *Elevation, not defects* — OSS libraries and big-company patterns that already solve this, with URLs |
   | Architecture auditor | Opus | Fit, simplicity, abstraction level, maintenance cost |
   | Edge-case miner | Opus | Semantic boundary enumeration — cardinality, lifecycle, tenancy, encoding, time, concurrency, permission, resource, schema-evolution, forbidden-but-valid |
   | Security miner | Opus | Audits against **your** `docs/security-policy.md` + portable categories; cites the rule each finding violates |
   | Adversarial reviewer | Opus | Attack surface, race conditions, rollback safety, cross-referenced to real CVEs/post-mortems |
   | Frontier judge | Opus | Runs in every tier: rules on the spec as a whole rather than hunting defects |

   In parallel, the **`investigation` skill's dynamic Workflow grounds the
   elevation lane**: it frames the spec's core themes against *this* codebase,
   fans out across sources, adversarially cross-verifies, and returns
   code-anchored industry-standard + best-in-class evidence — so "what the
   industry does" comes from live primary sources, not the model's recollection.

3. **Cross-examine genuine disagreements.** When lanes disagree on a
   MAJOR+ judgment, one fresh agent weighs both positions and the coordinator presents
   them to *you* — it never silently picks a winner.

4. **Report, then fix the prose only.** Findings go in a report (consensus issues,
   single-lane findings, edge cases, security, drift, industry insights). Only real
   design defects get written back into the spec — as corrected *prose*, never as
   review scaffolding (no traceability matrices or "EC-N" tables bolted onto your
   spec).

The security miner is the part you customize: it reads *your* policy file and cites
it, so the audit is grounded in your system's actual rules rather than generic
hygiene. See [`templates/security-policy.example.md`](../templates/security-policy.example.md).

## spec-test-plan — E2E-first, no theatre

[`.claude/skills/spec-test-plan/`](../.claude/skills/spec-test-plan/)

Generates a lean test plan whose **spine is real staging verification**: for each
way a customer experiences the feature, what they trigger, what the system should
produce, and *how you'd observe success on real staging* — which UI surface, which
log line, which data result. Unit/integration tests are added only where they're
cheap and catch a regression the E2E path wouldn't surface.

It reads `docs/testing-config.md` to know your actual commands, staging URLs, and
test accounts — so the plan references real selectors and real log strings, not
placeholders. Things that genuinely need human setup (third-party creds, hardware)
are flagged as blocking dependencies; deploying to staging is **not** one of them.

## spec-test-execute — run it, triage failures, loop

[`.claude/skills/spec-test-execute/`](../.claude/skills/spec-test-execute/)

Executes the plan tier by tier, marking each test PASS / FAIL / SKIP / BLOCKED in
the plan file. On failures it fans out **parallel failure-diagnostician agents**,
escalates genuinely-stuck tests to a deeper rescue pass, and loops (bounded) until
the plan is green or honestly blocked. The deliverable is a real, evidence-backed
verification — "I deployed it, ran it as a customer would, here's the log line that
proves it worked" — not a green checkmark with nothing behind it.

## How they share a vocabulary

All three skills normalize findings to one **severity taxonomy** (CRITICAL / MAJOR /
MINOR) so one lane's "high" and another's "MAJOR" mean the same thing across the
pipeline, and so what blocks a ship is unambiguous.
