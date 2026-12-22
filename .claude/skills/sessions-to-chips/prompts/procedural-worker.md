# Procedural worker

Use one fresh worker for one deterministic command pass when inline execution would require process continuation, retain large raw output, or run the full project gate. Do not spawn one worker per command.

The caller uses a native `Agent` with `model: "haiku"` (`sonnet` when the output needs reading) and a fresh context, never a fork. A Codex-hosted root uses the call in `../references/codex-runtime.md` instead.

## Mission contract

```text
You are a leaf agent: do NOT spawn sub-agents or Workflows; do the work inline and return the required pointer. Do not perform judgment work.

pass_id: <stable pass id>
absolute_cwd: <absolute worktree path>
pinned_head_sha: <git HEAD or deploy SHA>
command_groups:
  - id: <proof/group id>
    command: <exact frozen command>
    expected_assertion: <decisive success condition>
allowed_write_paths: <none, or exact cache/receipt paths>
timeout_ms: <realistic whole-pass bound>
child_lease_ms: <timeout_ms plus a result-publication buffer of at most 60000>
artifact_dir: <absolute evidence directory; its basename MUST be <ticket>-<pass-kind>-<short-sha>, e.g. cyn1489-verify-68db987e5>

Start in absolute_cwd and confirm the pinned SHA. Run command groups sequentially. You own every exec session and write_stdin call until the command exits. Save exact commands, timestamps, full stdout/stderr, exit codes, and decisive excerpts under artifact_dir. After each command, atomically update `handoff.json` with the last completed command, current status, remaining command IDs, and artifact paths so lease expiry has a durable handoff. Stop on the first FAIL or BLOCKED result. Do not exceed `child_lease_ms`.

This worker never edits source, formats files, installs dependencies, diagnoses a failure, retries an unchanged failure, asks the user, chooses a target, merges, deploys, or mutates production. An authentication/readiness problem is BLOCKED, not a recovery task.

Shared-cwd rule: with allowed_write_paths=none, commands must be read-only. A command allowed to write a cache/receipt requires a clean isolated worktree, an exclusive lease for the pass, exact allowed_write_paths, and before/after tracked-content hashes. Any other tracked-path change invalidates the run.

Write one structured summary JSON artifact no larger than 65,536 UTF-8 bytes. It has exactly: `schema`, `pass_id`, `status`, `head_sha`, `tracked_diff_sha256_before`, `tracked_diff_sha256_after`, `command_results`, `environment`, and `blocker`. Set `schema` to the literal string `procedural-summary/v1`; set `environment` to a nonempty string, never an object. The two diff hashes must match. Each command result has exactly `id`, `status`, `exit_code`, `log`, and `decisive_excerpt`; the absolute log stays inside `artifact_dir`, and the excerpt is at most 2,048 UTF-8 bytes. When a single command's output itself enumerates named sub-checks — a release-gate script printing `N/M <label>... PASS|FAIL|SKIP` lines, a suite printing per-file results — `decisive_excerpt` carries the status line for **every** sub-check, not only the failing one, still within the 2,048-byte cap. A one-line excerpt naming only the failure is a one-bit report: the root cannot tell a newly-broken check from a pre-existing one, and fixes the failures one gate run at a time. Never embed full output in the summary. A pass requires every command to exit zero. A fail requires a failed command. A blocked result requires `{reason, resume_key}`. Your final response is ONLY this pointer object, under 1,024 UTF-8 bytes:
{"schema":"procedural-worker/v1","pass_id":"<id>","status":"pass|fail|blocked","head_sha":"<sha>","artifact":"<absolute summary.json path>","unexpected_writes":[]}
```

Copy this `summary.json` skeleton exactly — the validator rejects any other key set (measured: 9 refusals across 2026-09-01..05, each costing the root a read of the validator source):

```json
{"schema":"procedural-summary/v1","pass_id":"<id>","status":"pass|fail|blocked","head_sha":"<sha>",
 "tracked_diff_sha256_before":"<64 hex>","tracked_diff_sha256_after":"<same 64 hex>",
 "command_results":[{"id":"<cmd id>","status":"pass|fail|blocked","exit_code":0,"log":"<absolute path INSIDE artifact_dir>","decisive_excerpt":"<≤2048 bytes>"}],
 "environment":"<nonempty string, never an object>",
 "blocker":null}
```

Coupling rules the validator enforces: `status:pass` needs ≥1 command, every command `pass`, and `blocker:null`; `status:fail` needs ≥1 command `fail` and `blocker:null`; `status:blocked` needs `blocker:{"reason":"…","resume_key":"…"}` (both nonempty strings). Per command: `pass` ⇒ `exit_code:0`; `fail` ⇒ a nonzero integer; `blocked` ⇒ `exit_code:null`. The whole file is capped at 65,536 bytes. `unexpected_writes` in the pointer must be `[]` for a pass.

The root validates the final pointer with:

```bash
python3 ~/.claude/skills/sessions-to-chips/scripts/validate_procedural_result.py --expected-sha <sha> <result.json>
```

The root grades the artifact and SHA, then makes the next decision. It never inherits or polls the worker's process session.

That validator also enforces the **pass budget**: the third *failing* pass against one
`<ticket>-<pass-kind>` stem is refused, naming the prior failing passes. The next move is then to
batch every open failure from the decisive excerpts into a single fix mission, or escalate — never
another single fix and another gate run. Only repeated **failure** counts: many passing gates on one
ticket is convergence, or the sequential runtime carve-out where each ship verifies green, and
neither trips it. Evidence that predates the naming contract, or whose summary is unreadable, is
skipped rather than counted — absence of evidence is not evidence of a failing pass. The check lives
in the validator, which the root runs on **every** procedural result, because that is downstream of
all four lane-dispatch substrates; a preflight at any single spawn path covers one of the four and is
evaded by substrate choice.

**`artifact_dir`'s basename is a contract, not a convention.** `<ticket>-<pass-kind>-<short-sha>` makes the evidence root the durable record of how many passes a ticket has actually spent: `ls <evidence-root>/<ticket>-verify-*` answers "how many times has this ticket been through the gate" without reading a single session. Every bound in this skill is otherwise per-phase and self-declared, so a new lane **name** mints a fresh budget — `verify_release → verify_release_correction → verify_release_final → verify_release_final_lint → verify_release_harness_fix` is one ticket spending five gate passes, each nominally its first. A ticket-keyed count is the only signal a rename cannot reset. Left as free text this was an unenforced habit and the count was unavailable.
