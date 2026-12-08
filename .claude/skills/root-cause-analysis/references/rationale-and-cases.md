# RCA — rationale, worked cases and the long-form recap

Out-of-line companion to `../SKILL.md`. Everything here is **explanation or example**; every binding rule
lives in `SKILL.md`. If this file and `SKILL.md` disagree, `SKILL.md` wins. Sections are keyed by the
SKILL.md phase that points here.

## Phase 1 — why the anchor matters

The commonest failure is a session that widens into "the whole subsystem is flaky" and then chases every
anomaly it trips over, pinning down nothing. The method is hypothesis-driven debugging: characterize the
failure, form one hypothesis, change one variable at a time.

A guess that hardened into a durable anchor is how an investigation spends many runs solving the wrong
problem. The classic case: chasing the wrong variant for a dozen runs because the first session guessed it
from a code artifact and never reproduced the failing state.

## Phase 1 — why the terminal status comes first

A run that ended in "resource/capacity/quota not acquired" means no work code ever ran, so theorizing about
a code-path wedge wastes the RCA. Async/queued work is modeled the same way everywhere: a status is
authoritative only when it is *terminal*; an accepted/queued/running state is not an outcome.

A retry/ceiling/timeout code can fold an *unrelated* failure (a readiness probe, a downstream call, a smoke
check) into a label that names the wrong layer. Confirm the measured condition, not just the string, or you
will RCA the layer the label blames instead of the one that broke.

## Phase 1 — traces, provenance and the wrong-source trap

The span tree reads invoke-agent → chat per model call → execute-tool per tool call. One agent's failure is
often another's ambiguous output several steps upstream, so cross-agent traces count. A caller-asserted
provenance id is the log-injection class. An error/trace sink captures *upstream* of business-data
redaction, which is why the trail must be scrubbed at the write boundary.

Wrong-source trap: when a component's log/telemetry destination is derived from an internal identifier (a
construct id, a build hash, an auto-generated name) rather than a stable one, that identifier can drift or
point at a stale/orphaned destination that has been silent for months. A stale dashboard or a coarse
pre-aggregated view is the same trap: it encodes a now-stale "normal."

## Phase 1 — why evidence citation is strict

A paraphrase ("the logs show it failed") is precisely where false positives and mis-read or mis-counted
logs enter. Sub-agents and summaries confabulate log evidence with total confidence, and citing a source you
did not open is the single most common way an RCA reaches a confident-but-wrong conclusion. Relayed status
labels ("pre-existing", "known-flaky", "dead code", "safe to disable", "already fixed") propagate
agent-to-agent on faith and are a top source of both false positives and mis-scoped fixes.

## Phase 1 — why count prior fixes

The fingerprint check catches same-signature regressions. The per-subsystem count catches what it can't:
a cluster of differently-signed fixes that all land inside one premise.

## Phase 2 — blameless, as an agent rule

Sources: Google SRE, PagerDuty. The agent-equivalent of blaming a person is premature culprit-fixation on a
suspicious diff. Ask *what could have led any reasonable change to produce this?*

## Phase 4 — why a causal graph, not 5-Whys

A linear 5-Whys chain isolates a single cause, stops at the first symptom, and drifts toward *who*. CAST /
STAMP and Why-Because Analysis model interacting contributing factors; most failures have several.

## Phase 5 — Step 0 worked case (version and vendor-native check)

Founder case 2026-10-22: about 12 PRs over about 3 months of batch workarounds for a serverless database
client at version 1.1.2, when 1.4.x ships the capability natively. An ADR had recorded the fix 7 weeks
earlier and nobody owned the upgrade.

## Phase 5 — ownership-inversion illustration

Generic example: a warm-pool plus lifecycle state machine hand-built to force an *on-demand* workload onto a
*persistent-workspace* provider. The managed on-demand-compute class owns that lifecycle, so the state
machine is deletable, not portable. Contention becomes a raisable provider quota instead of your own
reducer/reaper/supervisor glue.

## Phase 5 — access-pattern axes

On-demand spawn-and-teardown vs persistent stateful workspace; stream vs batch; request/response vs
long-running; read-heavy vs write-heavy.

## Phase 5 — build-vs-buy gradient, the reasoning

(1) A native primitive of a platform you already run: you own invocation, the provider owns lifecycle, your
data stays in your account. (2) A more-managed third-party vendor: less to own, but another vendor, margin
and data egress. (3) Hand-build.

## Phase 5 — provenance audit examples

Bad premise sources: a timeout constant remembered as a measurement, a hard cap misread as a latency, a
modeled cost never checked against a bill. Unfalsifiable example: no metric splits provider-create time from
your own convergence time.

## Phase 5 — cost trap example

Snapshotting large state per run can cost more than the compute of a short run; design around it with
resume-from-image per run, not tight suspend/resume loops.

## Phase 5 — why symptom-scoped RCAs miss the accommodation class

Each fix lands *inside* the premise, and the machine's size reads as evidence of its necessity. Invented
vocabulary examples: pool, floor, convergence, admission, wake.

## Phase 5 — fix clustering, exit B explained

A 3rd patch of one failure class at a 3rd call site is the tell that the resolver / gate / dispatch point
*below* all of them is the real fix site: patch it once there and the class dies for every surface at once;
patch surface N and it recurs at the next un-covered call site. Exit B is a fix-*placement* error, not a
build-vs-adopt one, which is why the premise re-audit alone doesn't catch it.

## Phase 5 — ADOPT as the industry default

The *undifferentiated heavy lifting* (provisioning, scaling, lifecycle, monitoring) belongs to a managed
class; only the *differentiating* core stays owned. BUILD example: a release identifier you have to stamp
regardless buys nothing from a vendor.

## Long-form recap (the original 11 load-bearing rules)

1. **Anchor the issue, then read the terminal status** before theorizing — name the one exact symptom + one
   falsifiable hypothesis, read the **right** authoritative surface (verify it serves the surface and is live
   before trusting a `0 results`), and **quote the literal signal**: a paraphrased, mis-counted, or
   sub-agent-relayed log claim is UNVERIFIED, and a terminal code's label is not its meaning until you
   confirm what set it.
2. Pin **onset vs. deploy timestamp** — a change deployed after onset is exonerated.
3. A **red-capable loop before any fix** — no loop, no root cause.
4. **Local green is structurally blind** to the config / data / contract / architecture classes — name the
   class, then prevent it at the un-mockable layer.
5. Before inventing architecture, run the **Provider ⋈ Technical-Architecture Alignment** gate — adopt the
   capability class that owns the problem *or* keep-owned when adopting would flatten a boundary / duplicate
   a live subsystem / breach a data-compliance line.
6. **Place the fix to leave exactly one architecture** — invoke `improve-codebase-architecture`, delete the
   path the fix replaces **in the same change**, and clear the delete-legacy / one-architecture gate before
   Phase 7.
7. **Fix clustering fires a premise re-audit** — the ≥3rd fix in one subsystem escalates Phase 5 to the
   subsystem itself; premise numbers trace to a measurement or invoice; when the machinery *is* legitimate,
   fix N belongs at the shared chokepoint, failing closed, never at surface N.
8. **Adversarially refute** every guardrail before trusting it.
9. The prevention is a **cheap standing invariant added in the same change**, proven on real signal.
10. **Consume and contribute to the known-error ledger** — check the fingerprint first, write the finding
    back (KEDB-shaped, stable PHI-free fingerprint).
11. **Blameless** — judge the change and the systems, never the author; scrub the trail at the write
    boundary before consuming it.

## See also — incident command (ICS)

This skill drives *post-hoc RCA*, separate from *live* incident command (Google SRE / PagerDuty): during an
incident the Incident Commander coordinates mitigation and does **not** touch the system, and the postmortem
is written *after*.
