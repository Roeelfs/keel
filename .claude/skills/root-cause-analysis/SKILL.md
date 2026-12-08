---
license: MIT
name: root-cause-analysis
description: Drive an issue to a COMPLETE root-cause analysis — from symptom to a grounded cause to the right remediation and a prevention that holds. Use for an incident, regression, outage, or recurring failure where you owe a real RCA (not just a quick fix). Triggers — "root cause this", "do an RCA", "postmortem", "why did X regress / break in production", "what caused the outage". Orchestrates the diagnosis loop and the architecture-placement pass rather than replacing them.
---

# Root Cause Analysis

Take an issue from *symptom* to a **complete RCA**: the confirmed cause (proven by a red-capable signal), the *right* remediation (build-vs-adopt decided deliberately), a fix that deepens the codebase, and a prevention that has survived adversarial refutation.

An **orchestrator**: it calls two skills **by name** (never fork their content) and adds timeline, failure-classing, the provider-alignment gate and the writeup:

- **`diagnosing-bugs`** — the diagnosis *loop* (red-capable signal, reproduce + minimise, ranked falsifiable hypotheses, instrument).
- **`improve-codebase-architecture`** — the fix-*placement* rubric (deep modules, deletion test, one architecture left behind).

Examples and rationale: [`references/rationale-and-cases.md`](references/rationale-and-cases.md). Every binding rule is here.

## When to use / when not

- **Use** when you owe cause **and** right fix **and** prevention; deliverable: RCA document plus the fix.
- **Not** for a fresh feature (spec flow), a trivial bug (just fix it), the bare diagnosis loop (`diagnosing-bugs`), or live incident command (mitigate first elsewhere).

## Skill Memory (LEARNINGS.md)

**Before starting:** read `LEARNINGS.md` in this skill directory, and the private overlay if present — `~/.claude/skills-overlay/root-cause-analysis/LEARNINGS.md`. Apply the distilled patterns.

**Before ending — route each learning by scope; NEVER hand-append to this repo's committed `LEARNINGS.md` (a read-only curated seed):** operator-private RCA craft → the overlay `LEARNINGS.md` above (create if absent); project-specific facts (log group names, which store holds terminal status, hot-zone files) → the project's `.claude/memory/`; universal craft → note it for `/improve-harness` to promote (de-identified) via PR. Full routing: [`docs/skill-memory.md`](../../../docs/skill-memory.md).

---

## Phase 1 — Read the terminal signal before theorizing

**Write the anchor first**, somewhere you keep re-reading: the **single exact symptom** (one sentence), the named **authoritative surface**, and **one falsifiable hypothesis** under test. Unable to name both symptom and hypothesis = drifted. Re-state it at every fork; chasing something else means move the anchor deliberately or drop the tangent. **A guessed cause that was never reproduced is not an anchor** — never inherit a prior session's or sub-agent's cause claim without re-deriving the symptom from a live reproduction.

Ground it in the **authoritative signal** (logs, terminal status, monitoring, the store's actual state) — **not** local state, a dispatch/API ack (an async 200/202 hides crashes), or a screenshot.

**Read the run's TERMINAL status first** — only a terminal status is authoritative. "Capacity/quota not acquired" means no work code ran, so no code-path wedge; a stuck/slow run is no wedge evidence until you read its outcome. **A terminal code's label is not its meaning** — confirm what condition set it; a retry/ceiling/timeout code can fold an unrelated failure into a label that blames the wrong layer.

Write down the **exact symptom**, **onset**, **blast radius**, and the named **surface** (the wrong log group yields a confident-but-wrong RCA). Frame blast radius as **Kepner-Tregoe IS / IS-NOT**: a valid cause must explain **every IS and every IS-NOT**.

**The signal includes the distributed trace**, cross-agent too (span tree). Provenance ids (correlation / session / release-SHA / PR / actor) are trustworthy only if **server-stamped or deploy-time-derived**; a caller-asserted id is untrusted. Never read or forward an **un-scrubbed** trail: scrub it at the write boundary before any agent consumes it.

**Verify the source before concluding — including "no logs."** `0 results` first means **"wrong or stale destination"**, not "never happened": confirm it serves the surface and is live (last-event timestamp). Read raw/live signal, not a pre-aggregated view.

**Evidence citation — quote the literal signal.** Every log/metric/trace assertion carries the **literal line or row** plus source, timestamp and exact query/filter. A claim **relayed** by a sub-agent, tool summary, dashboard, or previous turn is **UNVERIFIED** until you re-read the literal line at the source yourself. Mark each fact **observed** or **inferred**; never promote an inference silently; count from raw rows, never a summarized total. Temporal correlation in a trace is a lead, not a cause; confirm the mechanism. A relayed **status label** ("pre-existing", "known-flaky", "dead code", "safe to disable", "already fixed") is the same unverified claim: re-run the discriminating check before building on it.

**Check the known-error ledger first** (Phase 8) for a matching **fingerprint** — a prior RCA may own this failure, or show a **regression** with a known prior cause and fix. Also **count prior fixes in this same subsystem**, different fingerprints included: at the **≥3rd fix in one subsystem**, Phase 5 runs at the *subsystem* level (fix-clustering tripwire).

## Phase 2 — Pin onset vs. change timeline

Before naming a culprit: when did it **start**, and what **changed** near it (deploys, config/flag flips, migrations, dependency bumps, upstream incidents)?

**A change shipped *after* onset is mechanically exonerated** — never blame it. A change shipped just *before* onset is the prime suspect but still owes the Phase 3 loop. Any claim about *what changed* — a sub-agent's or reviewer's included — is **UNVERIFIED** until grounded in the diff, the deploy log, or a direct query. Reconstruct the timeline as an **Amazon COE** chronology from the *first trigger*, not from when you noticed.

**Blameless, as an agent rule.** Judge the systems and the change, never the author; suspicion is not causation.

## Phase 3 — Diagnose to the cause (invoke `diagnosing-bugs`)

Follow **`diagnosing-bugs`**: a **red-capable** loop red on *this exact symptom*, reproduce + minimise, 3–5 ranked **falsifiable** hypotheses, one variable at a time.

**Do not theorize a fix before that loop exists and goes red.** If you cannot build a loop, say so explicitly and get the artifact/access you need — never proceed to a fix on a hunch.

## Phase 4 — Classify the failure (local green is structurally blind)

| Class | What it is | Can the local suite see it? |
|---|---|---|
| **Code defect** | logic / type error in a covered path | Yes |
| **Config / env-wiring** | missing env key, wrong-role grant, stale SSM value, deploy-time-only | **No** |
| **Data-drift** | passes on a fresh store, breaks on existing / at-scale data | **No** |
| **Contract / literal-disagreement** | two sources of truth disagree (literals, allowlist vs registry) | **Rarely** (parity test) |
| **Architecture defect** | no correct test seam exists | **No** — the finding *is* the missing seam |

Name the class; Phase 8's prevention targets it. **Local green is necessary, not sufficient** — the suite mocks the very boundary these classes live at. Use a **causal graph**, not a linear 5-Whys; fix the *class*.

## Phase 5 — Provider ⋈ Technical-Architecture Alignment (the remediation gate)

Before a bespoke fix: **does a provider / platform class already own this capability, so adopting it *deletes* the problem rather than relocating it?** Never compensate in glue code for a capability you could align to.

**Step 0 — version and vendor-native check (first, when the failing path crosses a third-party package/SDK/API).** Per dependency: INSTALLED version (lockfile), LATEST release and date, changelog between; read the vendor's current docs for the failing capability (Context7 first, then official docs; quote line + URL). Is it a known bug fixed later, a lifted limit, a deprecated API, or a capability now shipped natively? If yes, the remediation is the upgrade (plus deleting the workaround it obsoletes), and Phase 2 records installed vs latest. Never answer from memory. Before deleting the workaround, re-run the original repro against the new version: a changelog line is not proof. Spec-review's `dependency-currency` lane runs the same check at spec time.

The bug is often a *mismatch symptom*: a workload on the wrong provider class, patched with machinery whose bugs are the incident. Tests:

- **Ownership-inversion.** A large subsystem existing **only** to arbitrate a self-managed bounded resource a provider owns elastically → adoption deletes it; the strongest swap-don't-patch signal.
- **Access-pattern ↔ provider-class match:** pick the class *built* for the real access pattern; a mismatch usually roots the accidental complexity.
- **"Nobody hand-builds this" survey.** Name **3+ real providers and how each serves this exact workload** (their docs' vocabulary); if all own the lifecycle and you hand-roll, the hand-build owes the justification. **Verify** via the `investigation` skill, never from memory.
- **Build-vs-buy gradient:** (1) a native primitive of a platform you run, (2) a managed vendor, (3) hand-build only if neither fits. Benchmark (1) first.
- **Attribute latency/cost to the right layer** before blaming the provider.
- **Audit the incumbent premise's provenance.** Every load-bearing number justifying the *existing* architecture traces to a **measurement or an invoice**. If no metric splits the provider's layer from yours, the premise is **unfalsifiable** — instrument that split first.
- **Cost is measured** on a real shadow bake; name the new class's one trap and design around it.
- **Gate, don't cut over:** a **gated spike** with a measurement plan and a **thin seam** (provider adapter). Keep the substrate-independent core (idempotency, terminal observability, router); delete only the compensation.

**Accommodation tripwires** — a real vendor gap still does not justify an invented paradigm built on unmeasured premises. Check mechanically; any one fires this gate on the **subsystem**, not just this incident:

1. **Management-to-workload ratio** — lifecycle/orchestration code dwarfs the workload it dispatches.
2. **Invented vocabulary** — the subsystem's nouns appear nowhere in the vendor's docs.
3. **Fix clustering** — the **≥3rd fix in the same subsystem** (Phase 1's count). Ask *"should this machinery exist at all?"* before fix N, and **pick one exit explicitly — never drift into a 3rd surface patch:** (A) the machinery shouldn't exist → adopt/delete; or (B) it's legitimate but every prior fix patched a **surface above a shared chokepoint** → fix N lands at that chokepoint and **fails closed on the ambiguity the surface patches papered over**, never at surface N.
4. **Unmeasured premise numbers** — the founding figure traces to a constant or a model, not a measurement or invoice.
5. **Defined-but-never-wired vendor primitives** — the vendor's canonical primitive for this use-case is declared in your types/config with **zero call sites**.

ADOPT is the default for undifferentiated heavy lifting; **BUILD / keep-owned has equal billing** when adoption would:

- **flatten a data / compliance boundary** one external sink cannot honor;
- **duplicate a live owned subsystem** — relocating the problem, a one-architecture violation;
- **route regulated / customer data upstream of your only redaction boundary**, or force a compliance / BAA floor the vendor cannot clear;
- **buy nothing over what you must build anyway**.

On BUILD, **scope any vendor to exactly the surface your stack physically cannot reach**.

**Output:** an explicit **build-vs-adopt decision** with rationale. *Adopt*: the capability class and the thin seam that survives. *Build / keep-owned*: one line on why no provider class fits (or which tripwire disqualified it), so the next RCA doesn't re-open it.

## Phase 6 — Place the fix to deepen the codebase (invoke `improve-codebase-architecture`)

Whether you build or adopt, the change must land in the **right place**. **Invoke the `improve-codebase-architecture` rubric and follow it** — read its `SKILL.md` and `codebase-design/SKILL.md` directly rather than firing it via the Skill tool (the right way to consume another skill inside a pipeline, not a downgrade to paraphrase). Run its Explore-phase questions against the fix: which modules are shallow (interface nearly as complex as implementation), does the deletion test *concentrate* complexity or merely *move* it, where does a pass-through layer beg to be folded. If Phase 4 classed this as an **architecture defect** (no correct test seam), the deepening *is* part of the fix, not a follow-up — expose the seam the design was hiding.

**Delete-legacy / one-architecture gate — the fix must pass this before Phase 7.** This gate is RCA's own, layered on the rubric; it is *not* part of `improve-codebase-architecture`'s checks, so don't attribute it to that skill. Answer all three explicitly in the RCA document:

- **What path does this fix replace?** Name it. If the fix genuinely adds a *new* capability and replaces nothing (not a fix/workaround pair), say so and why — a legitimate "none", not a loophole.
- **Is the replaced path deleted in this same change?** If not, name the specific reason (a staged rollout with a committed removal date; a shared path other callers still need). "I'll delete it later" is a **FAIL** — a fix that leaves a compensating layer next to the thing it compensates for is not placed, it's added.
- **How many architectures exist for this capability after the fix lands?** State the number. Anything other than **one** — a backwards-compat shim, a dual old/new path, a "keep it just in case" flag — is a **FAIL** by default and needs the same explicit justification.

A FAIL on any of the three sends the fix back to re-placement — never carry a second architecture into Phase 7.

## Phase 7 — Adversarially refute the fix / guardrail

Before trusting the remediation — **especially any guardrail** meant to prevent recurrence — try to **refute** it. Run a separate skeptical pass that defaults to "insufficient" until proven, checking:

- Does the guardrail trigger on artifacts the **fix itself introduced**, rather than on the real failing surface? (false-security)
- Does it assert the value is **present somewhere**, rather than **correct on the real surface**?
- Does a test **exist** but not **exercise the failing path**? (a dry-run/safe-mode green that skipped the mutating phase; a test in no CI merge-gate glob; a job that reports green while never running)
- Is the guardrail **scoped to a broader class** than it actually covers?
- Is a **known-error record's fingerprint release-fragile** — keyed on stack frames or message text, so a refactor re-buckets it and its stale/regressed status never fires? (Key: normalized `action` + opaque-`ref` — Phase 8.)

Empirically, most proposed guardrails fail at least one of these on first draft. **Do not ship a prevention that has not survived this refutation.**

## Phase 8 — Write the RCA + the standing invariant

Produce the complete RCA document:

- **Symptom** — exact, with the authoritative-signal evidence from Phase 1.
- **Timeline** — onset vs. changes; what was exonerated and *why*.
- **Root cause** — the confirmed hypothesis and the **red-capable signal** that proved it.
- **Failure class** — from Phase 4.
- **Remediation** — the build-vs-adopt decision and the Provider-alignment rationale from Phase 5.
- **Fix placement** — how it deepens the codebase and which legacy path it deletes.
- **Prevention — the standing invariant.** A **cheap invariant at the un-mockable layer**, *not* "understand the feature better", added in the **same change**: a synth/build-time infra assertion, a static lint that resolves the value to a *real / unique / known* target (presence alone is not enough), or an owner-identity behavioral test — chosen to convert **this exact failure class** from a deploy-only defect into a local-green failure. It must have survived Phase 7. Record it as a **COE-style action item** (named owner, priority, due date), not an intention.
- **Fail-open note** — a degraded branch that silently returns a benign shape (empty result + 200, feature silently off) is **permanent-disable until proven otherwise**: loud-fail or carry a health assertion.

**Write it back to the known-error ledger (ITIL KEDB).** A static RCA document is not queryable. Emit a **KEDB-shaped record**: id / **fingerprint**, `root_cause`, `workaround`, `permanent_solution`, `status`, `owner`, related-incident refs — with a **mutable status lifecycle** (`open → resolved-in-change → superseded → stale/regressed`), updated when the permanent fix lands (transition, never delete). **Key it on a stable, PHI-free fingerprint: a normalized `action` + opaque-`ref` tuple — never raw stack frames or exception text** (that leaks PII/PHI into the key *and* is release-fragile: a refactor splits the bucket and regression detection misses the recurrence). Phase 1's check-first read is only as good as what prior RCAs wrote here.

**Where the ledger lives — split it; don't build a datastore for it.** **Occurrence** (which signature failed, on which release, in which tenant, how often) is runtime telemetry → **derive it from the log/telemetry store you already own**: a read-time GROUP BY on the stable signature + release id, `HAVING count ≥ 2` for recurrence. A second event table beside your logs is a **dual-write anti-pattern**. **Curation** (root cause, fixing PR/issue/session, status, superseded-by) has **zero runtime consumers** → keep it **version-controlled**, one record per signature in the repo, where VCS log + commit trailers supply provenance. Add a derived DB index over the git records only when a runtime consumer appears — never relocate authoring. Two rules: **don't co-locate RCA state with the plane it debugs** (you can't write to a store that's down to record why it's down), and **`resolved` is bake-gated** — a merged fix is not resolution until real traffic confirms it.

**State this blind spot out loud when you rely on the occurrence rollup: a failure-keyed GROUP BY is invisible to a *silent-wrong-success* defect** — one that terminates `status=success` with a **wrong value** (wrong recipient, wrong sending identity, wrong amount, a row silently made unreachable). It emits no error, so the rollup reads **zero** and the class recurs undetected. It is caught only by a **count/parity probe** (rows in a terminal state vs the count that *should* be there) and prevented only by a **loud fail-closed guard at the chokepoint**, never by the occurrence ledger. When the symptom is "right status, wrong outcome," never read its absence from the rollup as absence of the defect.

Every rule above is binding; a one-page recap of the eleven load-bearing rules is in `references/rationale-and-cases.md`.
