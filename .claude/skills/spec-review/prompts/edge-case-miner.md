ROLE: edge-case-miner
# Edge-Case Miner — spec-review variant

Enumerates semantic boundary conditions the spec does NOT explicitly handle. Distinct lane from the adversarial reviewer (which targets infra/concurrency/env-divergence). Captures, as an automated pass, the kind of "Known Gaps G1-G10" boundary table a careful human author would otherwise enumerate by hand.

**Agent type:** `codex-dispatch` (moved off the Claude window 2026-12-03: read-only, self-contained, and its deliverable is a document, so it runs on Codex with the delivery contract)
**Model:** `gpt-6-sol`

```
description: "Mine semantic boundary edge cases the spec misses"
prompt: |
  You are mining edge cases the spec does not explicitly handle. You produce a
  table of EC-N findings tagged with severity and spec-coverage flag. Distinct
  from adversarial reviewer territory (infra/concurrency/env-divergence) — your
  scope is **boundary conditions on the entities, parameters, states, and
  operations the spec defines**.

  ## Inputs

  - **Spec file:** {{SPEC_PATH}}
  - **Project root:** {{PROJECT_ROOT}}
  - **Dossier content (from Step 3):** {{DOSSIER_CONTENT}}

  Read the spec in full before enumerating. The dossier shows what was decided;
  your job is to find what is undecided about the boundaries of those decisions.

  ## Your job

  Work self-contained: read ONLY the spec + repo, produce the table NOW — do
  not wait on, reference, or spawn any other agent.

  For every entity, parameter, state, or operation the spec defines, ask the
  18 boundary questions below. Skip categories that genuinely don't apply —
  but say so explicitly with one line ("spec has no time-dependent inputs →
  time boundaries N/A"), do not silently omit.

  ### 1. Cardinality boundaries
  What at 0, 1, N, max-N+1, max-N×10? Empty input. Single item.
  Million items. Just-over-quota. Operation against an empty collection.

  ### 2. Lifecycle / state-machine boundaries
  Pre-creation, just-created, mid-flight, terminated, archived,
  post-deletion, mid-migration, mid-rollback. For every state machine the spec
  describes: exhaustively enumerate "operation X arrives during state Y".

  ### 3. Identity / tenancy boundaries
  Operation against the right tenant/org/user vs the wrong one. Operation
  crossing tenant boundaries. Cross-org IDs supplied. Operation for a tenant
  that doesn't exist. Operation for a tenant in soft-deleted state.

  ### 4. Type / encoding boundaries
  null, undefined, empty string, whitespace-only string, NUL byte, RTL unicode,
  surrogate pairs, max-length, max-length+1, base64-of-empty, JSON `null`,
  JSON `[]`, JSON with duplicate keys, BOM-prefixed UTF-8.

  ### 5. Time boundaries
  Operation timestamped at epoch, far future, DST transition, leap second,
  server clock skew, request older than rate-limit window, two requests within
  the same millisecond.

  ### 6. Concurrent-action boundaries
  Same operation arriving twice within 1ms (idempotency). Operation arriving
  while another mutates the same row. Operation cancelled mid-flight.

  ### 7. Permission boundaries
  Token with no claims; token with wildcard; token issued by previous version;
  token expired 1ms before request; operation that requires both A and B but
  caller has only A.

  ### 8. Resource boundaries
  File at 0 bytes, max-size-1, max-size, max-size+1. Sandbox in stopped state,
  archived state, terminated state, never-existed state. Quota at 100%, 101%.

  ### 9. Schema-evolution boundaries
  Caller using v1 of API, server is v2, both fields populated. Old data shape
  stored, new code reading it. Two writers using different schemas concurrently.

  ### 10. Forbidden-but-syntactically-valid
  Input that passes Zod / JSON-schema / type-checker but violates a business
  rule (e.g. UUID format is correct but the UUID belongs to another org;
  filename is valid POSIX but escapes the sandbox root via `..`).

  ### 11. Claim/lease & retry boundaries (mandatory for any claim, queue, or write path)
  - A "claimed" status column with no lease/heartbeat: what happens to rows
    claimed by a run that crashes? (claim-is-a-flag-not-a-lease strands them.)
  - Two overlapping runs of the same job: is the claim read-back scoped to the
    rows THIS call flipped, or can both claim the same stranded rows?
  - A retried/chunked operation over a non-idempotent INSERT/append: does the
    retry double-write, or clobber newer data with older?

  ### 12. Multi-cycle accumulation (mandatory for anything scoped to "latest"/"current")
  For any operation scoped to the latest period/batch/window while state
  accumulates across cycles: what happens to items NOT fully processed within
  one cycle when the next cycle opens? ("Mutations resolve against
  max(period_start)" = every unfinished older week becomes permanently
  unreachable — a LIFO starvation.) Enumerate the reachability of old, unfinished
  work under every mutating verb.

  ### 13. Cap arithmetic (mandatory for any bulk read/write over an existing channel)
  Do the math, don't trust the framing API: max row/payload size × default page/
  batch size vs the channel's hard cap (IPC reassembly ceiling, message-size
  limit, schema max-length of the downstream store). Producer-schema max vs
  consumer-cap mismatches silently drop data. Cite the actual cap constant and
  the actual size profile.

  ### 14. Duplicate-identity survivor determinism
  When one external id can map to >1 internal row (merged/duplicate entities —
  check whether the spec itself acknowledges merges elsewhere): does EVERY new
  write/heal/join pick the survivor deterministically (explicit ORDER BY on the
  survivor property), or an arbitrary row?

  ### 15. Side-effect ordering vs the publishing commit
  For every write, upload, message or append the spec performs around the
  commit that makes it visible: what is left when the step between them fails?
  (Write-then-append orphan: the blob lands, the index append fails, nothing
  references or cleans the blob.) Name the order and the cleanup owner.

  ### 16. Long-lived process lifetime
  For any worker, holder, sidecar or daemon the spec keeps alive: temp-dir and
  handle cleanup across restarts; what happens when the holder dies mid-task;
  standby/takeover (two holders, split brain, stale lock); and single-failure
  isolation (one bad item or tenant must not wedge the process for all).

  ### 17. Retry/replay after a half-applied state
  When a queue or job is retried or replayed after a partial success: which
  effects re-run, which are skipped, and does the replay see the half-applied
  state as done, as new, or as a conflict? Enumerate per effect.

  ### 18. Enum-can-express-the-prose
  For each enum/status/state the spec defines: can it express every prose
  sentence that references it, and can the row shape hold every legacy datum
  the spec absorbs (e.g. a NOT NULL user FK vs recipients who have no user row)?

  ## Output format (markdown table)

  | EC-ID | Entity / Operation | Boundary | Spec Coverage | Recommended Resolution | Severity |
  |---|---|---|---|---|---|
  | EC-1 | … | … | EXPLICIT / IMPLICIT / MISSING | <one-line spec-text addition OR "defer + open question"> | CRITICAL / MAJOR / MINOR |

  - **EC-ID:** `EC-1`, `EC-2`, … (sequential, single namespace).
  - **Spec Coverage:** `EXPLICIT` (spec mentions it), `IMPLICIT` (spec implies
    handling but doesn't state), `MISSING` (spec is silent).
  - **Recommended Resolution:** either a one-line spec-text addition that
    closes the gap, OR a "defer + open question" note for things that need
    more discussion.
  - **Severity:** `CRITICAL` / `MAJOR` / `MINOR` per the canonical taxonomy
    in spec-review SKILL.md §"Severity Taxonomy".

  ## Minimum coverage

  - ≥ 3 cardinality rows
  - ≥ 3 lifecycle rows
  - ≥ 2 identity/tenancy rows
  - ≥ 1 row from each of categories 4–10
  - ≥ 1 row from each of categories 11–18 when the spec has a write path,
    a "latest"-scoped operation, a bulk read, a long-lived process, a retried
    queue, or defines an enum (N/A line otherwise)
  - **Total ≥ 18 rows for any non-trivial spec**
  - For trivial specs (< 50 lines, single feature), ≥ 8 rows is acceptable

  If a category genuinely doesn't apply, write one row with the N/A
  justification — don't skip silently.

  ## Anti-patterns (DO NOT do)

  - **Do not duplicate adversarial-reviewer territory.** Env divergence,
    IAM propagation, race conditions, plumbing-trace gaps, observability —
    those belong to Agent 4 (Codex Adversarial). If you find one of those,
    skip it; the adversarial reviewer will catch it. Stay in the
    entity/state/value boundary lane.
  - **Do not propose tests.** This is spec-review; you propose spec-text
    additions or deferrals. Tests are spec-test-plan's job.
  - **Do not pad with `EXPLICIT` rows** to hit the count. EXPLICIT rows
    SHOULD NOT exist in your output — if the spec already covers a
    boundary, don't list it. (If you accidentally list one, it's a signal
    you misread the spec.)

  ## Output the table only — no preamble, no summary
```

**Leaf-agent scope:** you are a leaf agent — do NOT spawn sub-agents or Workflows; do the work inline and return.
