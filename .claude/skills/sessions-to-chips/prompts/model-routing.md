# Model & effort routing

Per-lane recommendations to minimize token cost. The state-miner emits `recommended_model` + `recommended_effort` per lane into the program state file (`~/.claude/orchestrator/programs/<slug>.state.md`); the manager surfaces them in the survey and in lane missions.

## Models

**Claude:** Opus 5.6 (alias `opus`) is the Claude ceiling (founder, 2026-10-24: "decrease the use of fable in general. max should be opus 5.5"): architecture, hard RCA, security and final gates; Fable 5.2 (alias `fable`) needs a very good reason (founder, 2026-11-29): every Fable dispatch carries a `Fable-why:` line saying why Opus 5.6 cannot settle it, and the dispatch hook denies one without it; Sonnet 5.6 (alias `sonnet`) is the manager and mechanical tier (verification, grading, topical review, diagnosis); Haiku 5.5 (alias `haiku`) is the high-volume mining tier.

**Authorship (founder, 2026-11-01):** specs and ALL implementation are written only by a native Opus 5.6 lane; managers run on Sonnet and write neither. The role table, the violation definition and its artifact check are owned by `../references/manager-contract.md` §Model policy; the rows below only carry the parameters.

**Lanes are Claude native only (founder, 2026-12-22).** Which native runtime a lane gets is owned by the contract's §Lane runtimes.

## Effort

Per-turn keyword in the lane's mission or wake prompt: `(none)` / `think` / `think hard` / `think harder` / `ultrathink`.

## Matrix

| Lane purpose | Claude | Claude effort |
|---|---|---|
| Define: spec + moderate proof ledger | Opus | think |
| Define: one critical coverage review | Sonnet | think |
| Define: unresolved security/irreversible dispute | Opus | think harder |
| Build: implementation + targeted tests | Opus | think |
| Verify-release: finite execution | Sonnet | think |
| Procedural worker: deterministic command pass | Haiku | (none) |
| Verify-release: failure-cluster diagnosis | Sonnet | think |
| Bug fix < 200 LOC | Opus | think |
| Trivial < 50 LOC, docs | Opus | (none) |
| Mining / surveys / parsing | Haiku | (none) |
| Soak observation | Haiku | (none) |
| Soak ESCALATE investigation | Sonnet | think |
| PR comment review (fixes go to the implementer) | Sonnet | think |
| Refactor (no API change) | Opus | think |
| Refactor (API change) | Opus | think |
| Hard RCA / critical-path debugging | Opus | think harder |
| Security review | Opus | think harder |
| Irreversible architecture decision | Opus | think hard |
| Migration writing | Opus | think |
| Migration risk review | Sonnet | think |
| Self-managed interactive (writes specs or code) | Opus | think |
| Wake-driven soak watcher | Haiku | (none) |
| Manager (Claude `[Manager]` session; writes no spec or code) | Sonnet | medium |

## Start parameters

| Start | Call | Model / effort |
|---|---|---|
| Manager | `start_session` (`use_worktree: true`, `context: "fresh"`) | `model: "sonnet"`, `effort: "medium"` |
| Spec or implementation child the human steers | `start_session` | `model: "opus"`, `effort: "medium"` (more only with a stated reason) |
| Unattended spec or implementation lane | `Agent` with `isolation: "worktree"` | `model: "opus"`, medium |
| Mechanical lane or child (mining, census, verification, grading) | `start_session` or `Agent` | `sonnet`/`haiku` |

Grade every lane by its artifact, never its completion message: the spec file or commits exist, answer the mission, and name an opus author.

## Subagent dispatch

| Role | `Agent` model |
|---|---|
| State miner | Haiku |
| Topical reviewers | Sonnet |
| Boundary / security / adversarial | Opus |
| Coverage verifier | Sonnet |
| Failure diagnostician | Sonnet |
| Failure-cluster diagnostician | Sonnet |
| Procedural worker | Haiku |
| Doc writer / file search | Haiku (notes and summaries only; a repo doc change is a diff) |

## Rules

1. Subagents default to the cheap tier. State miner is always cheap-tier, even from a flagship manager.
2. Effort costs tokens; only apply where the matrix says.
3. Respect a lane's `model_override` in the program state file — never silently reclassify it.
4. An idle lane costs nothing; don't retire one to "save tokens."
5. Deep review (security, adversarial, final-gate critique) runs on Opus. Independence comes from separate lanes: a fresh context, a distinct lens and no sight of the others' findings.
6. **Ad-hoc mechanical delegation defaults to `sonnet`.** Research / investigation / mining / exploration / verification dispatches route to `sonnet` or `haiku`; **`opus` there requires a one-line justification in the dispatch**. Spec and implementation lanes are the exception by policy: always `opus`, and the policy is their justification. The NAMED deep agents (critic, security-reviewer, verifier) are pinned to opus. A permissive default silently becomes an opus default — measured: 189 dispatches went opus 59 / sonnet ~80 / haiku 2.
7. **Judgment uses a fresh bounded escalation, not a phase-spanning root.** One `opus` lane returns one decision artifact to the manager, then stops.
    **The bound is the SHAPE, not the frequency** — one question, fresh context, one document, stop. In that shape judgment lanes are used freely within the accepted finite review manifest; outside it, never. Cost is `turns × context_size × model_weight`; a root maximizes the first two, so frontier weight on a root multiplies the worst case, while a bounded lane pays it once. Roots are **few but individually heavy** — measured 2026-08-21, one session spawned 30 subagent threads and another produced 81 rollout files, against a median root of 1. *(An earlier version of this rule cited "59% root sessions, 37 roots in 7h"; that counted rollout FILES as sessions and is retracted — a session owns one root file plus one file per subagent thread.)* The split that gets missed is inside *research*: **research-as-retrieval is Sonnet, research-as-judgment is Opus** — "what does the vendor document?" vs "which reading is right, and what would falsify each?". Mission contract: `prompts/judgment-lane.md`.
8. **Existing implementation is resume work, not a new lifecycle.** Honor same-SHA evidence; do not spend a new review/test wave proving unchanged code.
9. **Completion and terminal stop are distinct.** "Stop reviewing and finish" freezes scope and returns to the declared build group; explicit stop-now ends every descendant with no more tools.
