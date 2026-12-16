#!/bin/bash
# spawn-lane.sh — launch a headless lane (the manager's lane verb, sessions-to-chips skill), on either runtime.
#
# The operator allowlists THIS path once; a manager session may not invoke
# --permission-mode bypassPermissions or write its own allow rules directly.
#
# Usage:
#   spawn-lane.sh --mission <file|-> [--cwd <worktree>] [--worktree <name>]
#                 [--runtime claude|codex] [--model <alias>] [--effort low|medium|high|xhigh|max] [--class <task-class>] [--mode <permission-mode>]
#                 [--mcp-config <file>] [--connectors full] [--ticket <id>]
#                 [--max-turns <n>] [--max-budget-usd <x>] [--admission <id>] [--proof <command> <args...>]
# --proof must be last; argv runs directly, without shell parsing. Use sh -c explicitly
# for shell syntax. Proof rc 0 passes, 75 defers (launcher rc 75), other failures exit 4.
# Heavy commands must name the project's heavy-lock wrapper in this argv.
#
#   No --runtime:     the measured Claude account with the largest pace deficit (expected usage minus
#                     actual usage), one at or over its limit skipped; else plan-included API credits
#                     (lane_credits.py); else codex while it has room (codex-headroom.sh --json under
#                     100%). scripts/lane_pool.py decides.
#                     Credits within five days of expiring go first. A credits lane runs
#                     claude with that organization's key for this one process, under the pool's
#                     spend cap and without claude.ai connectors; a spent or refused key parks the
#                     pool, and the lane ends rc=3 CREDITS PARKED: just re-spawn it.
#                     Unmeasured pools → claude, and stderr says which and why. A claude-only
#                     option passed for THIS lane (--worktree, --mcp-config, --mode, --max-turns,
#                     --max-budget-usd) pins claude, loudly: stderr names the option and the
#                     decision log records it. LANE_MCP_CONFIG never pins (see the hook below).
#                     A Claude --model does not pin: on an auto-picked Codex lane it is dropped
#                     for the gate's class route, so a security lane names its runtime explicitly. A codex-only option
#                     (--no-network, a gpt-* --model, a --class other than
#                     standard|research|implementation) with no --runtime is refused: say which
#                     runtime you mean, never a silent switch.
#   --runtime claude  No reason flag, no model gate: any model runs here. No --model means opus
#                     when the mission's Role: is implementation, fix or spec, or --class is
#                     implementation (manager-contract.md, Model policy); otherwise sonnet.
#                     --class must be standard|research|implementation.
#   --connectors full A claude lane is launched with ONE --disallowedTools token (before -p) that
#                     fences off outward-acting connector verbs: generic rules below, plus the
#                     machine's own entries from $LANE_DISALLOWED_TOOLS (comma list; a repo's
#                     lane-env.sh may export it) and ~/.claude/lane-disallowed-tools.txt (one rule
#                     per line, # comments; untracked, so private connector names never land here).
#                     `--connectors full` launches with no list, for a lane that must send or share.
#                     This is a fence, not a write boundary: SQL execute tools and Bash stay open.
#                     Codex lanes are unaffected.
#   --runtime codex   A separate billing pool, routed through codex-headroom.sh.
#   Explicit --runtime always wins over the measurement.
#   SPAWN_LANE_POOL_MEASUREMENTS=<file>  replaces the live measurement with a lane_pool.py input
#                     document (tests). The live measurement is `lane_pool.py` itself (Codex gate +
#                     usage snapshots at $LANE_POOL_CLAUDE_USAGE_DIR, default ~/.claude/run/claude-usage).
#   Every runtime decision (explicit, pinned or pool) appends one JSON row to the lane decision
#   log, $SPAWN_LANE_DECISION_LOG (default ~/.claude/analytics/lane-runtime.jsonl).
#
#   --admission <id>  Required when the mission declares `Role: fix` in its first 10 lines (a round
#                     acting on review findings). The lane is refused unless the Overseer's ledger shows
#                     <id> as an admitted fix or review request, or an admitted build whose ONE fix lane
#                     is unspent (founder 2026-12-08). admit.py lane-check reads it (read-only, fails
#                     closed, honours WORK_STATE_PROGRAMS); admit.py lane-claim, run just before the model
#                     starts, records a build's fix lane in the ledger under its lock. A refusal before
#                     that keeps the allowance; a lane failing after it (runtime missing, auth dead, quota
#                     wall) has spent it and says so on exit. No flag skips it. Other roles ignore it.
#
# WHY A CODEX LANE COULD NOT SHIP UNTIL NOW, and what changed (probed 2026-08-24):
#   The Codex-first rule kept failing its metric because no Codex route could COMMIT, so
#   every shippable lane correctly fell to Claude. Two separate blockers, often conflated:
#     1. `codex-dispatch.sh` isolates $HOME to strip the preamble (~30% off input). That
#        also strips git identity and ssh keys — right for a read-only document lane,
#        disqualifying for anything that ships. This script does NOT use that wrapper.
#     2. Raw `codex exec -s workspace-write` still cannot commit: the sandbox excludes
#        `.git`, and the lane dies on
#          `fatal: Unable to create .../.git/index.lock: Operation not permitted`
#        Git IDENTITY was never the binding constraint; write access to `.git` was.
#   Granting `.git` as an explicit writable root fixes it. Verified both directions: with
#   the grant, commit `d79c968` was authored with the host's own git
#   identity, unchanged; without it, the same prompt produced only the seed commit and the
#   `index.lock` error above.
#
#   The grant permits history rewriting inside that worktree. That is bounded by the
#   one-lane-one-worktree rule and is the price of a lane that can ship; do not widen it to
#   a repo root shared with other lanes.
#
#   --worktree  ONLY on the first spawn. Every continuation uses --cwd <existing>;
#               a second --worktree collides with the locked worktree.
#
# Repo-specific setup (static-credential MCP servers, secrets, env) is NOT in this
# script. A repo supplies it as an executable hook at <lane-cwd>/.claude/lane-env.sh,
# sourced AFTER the runtime is chosen (it sees RUNTIME); it may export
# LANE_MCP_CONFIG=<path to an mcp-config json>. LANE_MCP_CONFIG, whether the hook set it or it
# was inherited from the caller's environment, is attached to a claude lane and ignored (with a
# stderr line) on a codex lane: it never decides the runtime.
# Interactive-OAuth MCPs do not load in -p mode — only static-credential ones work.
set -euo pipefail
# Follow every link, resolving relative targets against the link's own directory.
# macOS readlink has no -f; keep this compatible with its stock Bash 3.2.
lane_script_dir() {
  local source="$0" directory
  while [ -L "$source" ]; do
    directory="$(cd -P "$(dirname "$source")" && pwd)" || return
    source="$(readlink "$source")" || return
    case "$source" in
      /*) ;;
      *) source="$directory/$source" ;;
    esac
  done
  cd -P "$(dirname "$source")" && pwd
}
LANE_SCRIPT_DIR="$(lane_script_dir)"

MISSION_SRC="" ; WORKTREE="" ; MODEL="" ; MODE="bypassPermissions" ; LANE_CWD="" ; MCP_CFG="" ; LANE_EFFORT="medium"
PROOF=() ; ADMISSION="" ; TICKET="" ; MAX_TURNS="" ; MAX_BUDGET="" ; CONNECTORS=""
RUNTIME="" ; AUTO_PICKED=0 ; NO_NETWORK=0 ; CLASS="standard" ; CLASS_SET=0 ; EFFORT_SET=0
CREDIT_POOL="" ; CREDIT_SETTINGS="" ; CREDITS_PARKED=0
GUARD_STATE="" ; LANE_LAUNCHED=0 ; AUTH_DEAD=0 ; LANE_PID="" ; LANE_ID="" ; FIX_LANE_SPENT=""

# ---- LANE RESULT: the response a tracked caller reads -------------------------------------
# A manager launches this script with `run_in_background` (one tracked Bash call), so the
# harness re-invokes it when the lane exits. That completion notification is the response, and
# this block is what it reads: every exit, an early refusal included, ends stdout with
#   LANE RESULT: rc=<n> runtime=<r> lane=<id|none> artifact=<items|none> outfile=<path|none> mission=<file>
# plus the last <=5 lines of the lane's final message. Earlier output is unchanged.
#   lane      the id a manager binds (`work_state.py carrier --type lane --id <lane>`), also
#             printed to stderr at launch. 2026-11-25: the Codex lane key was printed nowhere, so
#             such a lane could never be bound and stayed UNBOUND.
#   artifact  what the lane PRODUCED (lane_artifact.py): commits beyond its launch HEAD, the PR on
#             its branch, mission-declared `Artifact:` paths written during the run. `none` means
#             nothing was produced.
#   outfile   where the lane's final message went: the Codex -o file, or LANE_RECORD_OUTFILE.
# (A detached `nohup … &` launch fires no notification at all; 2026-11-19 the founder had to ask.)
lane_final_lines() {
  # $1 = file, $2 = json (claude envelope) | text (codex -o last message)
  [ -s "$1" ] || return 0
  python3 -I -c '
import json, sys
path, kind = sys.argv[1], sys.argv[2]
try:
    text = open(path, encoding="utf-8", errors="replace").read()
    if kind == "json":
        e = json.loads(text)
        if isinstance(e, list):
            e = next((x for x in reversed(e) if isinstance(x, dict) and x.get("type") == "result"), {})
        text = e.get("result") if isinstance(e, dict) else None
        text = text if isinstance(text, str) else ""
except (OSError, ValueError):
    sys.exit(0)
for line in [l for l in text.splitlines() if l.strip()][-5:]:
    print("  " + line)
' "$1" "$2" 2>/dev/null || true
}
lane_result() {
  local rc=$? artifact=none outfile=none
  trap - EXIT
  if [ "$LANE_LAUNCHED" = 1 ] && [ -n "$GUARD_STATE" ]; then
    artifact="$(printf '%s' "$MISSION" | python3 "$LANE_SCRIPT_DIR/lane_artifact.py" "$GUARD_STATE" "$PWD" "$WORKTREE")" \
      || artifact=none
  fi
  [ -z "$GUARD_STATE" ] || rm -f "$GUARD_STATE"
  if [ "$LANE_LAUNCHED" = 1 ] && [ "$RUNTIME" = codex ]; then outfile="${LANE_OUT:-none}"; fi
  if [ "$LANE_LAUNCHED" = 1 ] && [ "$RUNTIME" = claude ]; then outfile="${LANE_RECORD_OUTFILE:-none}"; fi
  [ "$LANE_LAUNCHED" = 1 ] && printf '\n'
  printf 'LANE RESULT: rc=%s runtime=%s lane=%s artifact=%s outfile=%s mission=%s\n' \
    "$rc" "${RUNTIME:-none}" "${LANE_ID:-none}" "${artifact:-none}" "$outfile" \
    "$( [ "$MISSION_SRC" = "-" ] && echo stdin || echo "${MISSION_SRC:-none}" )"
  if [ "$AUTH_DEAD" = 1 ]; then
    echo "  AUTH DEAD: run \`claude /login\`, then re-spawn the lane."
  elif [ "$CREDITS_PARKED" = 1 ]; then
    echo "  CREDITS PARKED: re-spawn the lane; the next pick skips credits:$CREDIT_POOL. No human step."
  elif [ "$LANE_LAUNCHED" = 1 ] && [ "$RUNTIME" = codex ]; then
    lane_final_lines "${LANE_OUT:-}" text
  elif [ "$LANE_LAUNCHED" = 1 ]; then
    lane_final_lines "${LANE_OUT:-}" json
    rm -f "${LANE_OUT:-}"
  fi
  if [ -n "$FIX_LANE_SPENT" ] && [ "$rc" -ne 0 ]; then
    echo "spawn-lane.sh: admission $ADMISSION: its one fix lane is spent by lane $FIX_LANE_SPENT (rc=$rc), even if" \
      "the model never started; another fix lane needs its own request: python3 $LANE_SCRIPT_DIR/admit.py request --kind fix …" >&2
  fi
  exit "$rc"
}
trap lane_result EXIT

# Run the lane as a child this launcher waits on and can signal: a kill of this pid must stop
# the lane (not orphan it), and the EXIT trap above must still run after it.
await_lane() {
  LANE_PID=$1 ; LANE_RC=0
  trap 'kill -TERM "$LANE_PID" 2>/dev/null' TERM INT
  wait "$LANE_PID" || LANE_RC=$?
  # A trapped signal interrupts the first wait; reap the child for its real exit status.
  if kill -0 "$LANE_PID" 2>/dev/null; then wait "$LANE_PID" || LANE_RC=$?; fi
}

while [ $# -gt 0 ]; do
  case "$1" in
    # --proof consumes the remaining argv, without eval; put launcher options first.
    --proof)      shift; [ $# -gt 0 ] || exit 2; PROOF=( "$@" ); break ;;
    --ticket)     TICKET="$2"; shift 2 ;;
    --admission)  ADMISSION="$2"; shift 2 ;;
    --max-turns)  MAX_TURNS="$2"; shift 2 ;;
    --max-budget-usd) MAX_BUDGET="$2"; shift 2 ;;
    --mission)    MISSION_SRC="$2"; shift 2 ;;
    --cwd)        LANE_CWD="$2"; shift 2 ;;
    --worktree)   WORKTREE="$2"; shift 2 ;;
    --model)      MODEL="$2"; shift 2 ;;
    --effort)     LANE_EFFORT="$2"; EFFORT_SET=1; shift 2 ;;
    --runtime)    RUNTIME="$2"; shift 2 ;;
    --class)      CLASS="$2"; CLASS_SET=1; shift 2 ;;
    --no-network) NO_NETWORK=1; shift 1 ;;
    --mode)       MODE="$2"; shift 2 ;;
    --mcp-config) MCP_CFG="$2"; shift 2 ;;
    --connectors)
      [ "${2:-}" = full ] || { echo "spawn-lane.sh: --connectors takes only 'full' (got '${2:-}')" >&2; exit 2; }
      CONNECTORS=full; shift 2 ;;
    *) echo "spawn-lane.sh: unknown arg $1" >&2; exit 2 ;;
  esac
done

[ -n "$MISSION_SRC" ] || { echo "spawn-lane.sh: --mission <file|-> required" >&2; exit 2; }
[ -n "$LANE_CWD" ] && cd "$LANE_CWD"

if [ "$MISSION_SRC" = "-" ]; then MISSION="$(cat)"; else MISSION="$(cat "$MISSION_SRC")"; fi
[ -n "$MISSION" ] || { echo "spawn-lane.sh: empty mission" >&2; exit 2; }

# ---- admission: a fix round runs only on an admitted Overseer request (manager-contract.md) --
# The role is the mission's own `Role:` line (first 10 lines); prose is never guessed from. awk
# reads all input, so a long mission cannot SIGPIPE the printf under pipefail.
LANE_ROLE="$(printf '%s\n' "$MISSION" | awk 'NR <= 10 && !done && /^[[:space:]]*Role:/ {
  sub(/^[[:space:]]*Role:[[:space:]]*/, ""); split($0, w, /[^A-Za-z-]/); print tolower(w[1]); done = 1 }')"
if [ "$LANE_ROLE" = fix ]; then
  ADMIT_RC=0
  ADMIT_LINE="$(python3 -I "$LANE_SCRIPT_DIR/admit.py" lane-check --role fix --id "$ADMISSION" 2>&1 | tail -n 1)" \
    || ADMIT_RC=$?
  if [ "$ADMIT_RC" -ne 0 ]; then
    echo "spawn-lane.sh: refused: ${ADMIT_LINE:-the admission check failed}" >&2
    exit 2
  fi
  echo "spawn-lane.sh: $ADMIT_LINE" >&2
fi
# The claim: the last step before the model starts, so a lane refused or failing earlier never
# spends a build's one fix lane. admit.py lane-claim re-runs the check under the ledger lock and
# records the use there (two racing launches spend it once); a fix/review admission writes nothing.
claim_fix_lane() {
  [ "$LANE_ROLE" = fix ] || return 0
  local rc=0 line
  line="$(python3 -I "$LANE_SCRIPT_DIR/admit.py" lane-claim --role fix --id "$ADMISSION" --lane "$1" 2>&1 \
    | tail -n 1)" || rc=$?
  if [ "$rc" -ne 0 ]; then
    echo "spawn-lane.sh: refused: ${line:-the admission claim failed}" >&2
    exit 2
  fi
  case "$line" in *" claims its one fix lane") FIX_LANE_SPENT="$1"; echo "spawn-lane.sh: $line" >&2 ;; esac
}

# ---- runtime: the claude account with the largest pace deficit, then api credits, then codex ------------
# Native Agent/Workflow dispatch stays gated by the codex-first-gate hook (Native-why); this
# launcher only picks the headless runtime, and refuses an option the chosen runtime would drop.
CLAUDE_CLASS=0
case "$CLASS" in standard|research|implementation) CLAUDE_CLASS=1 ;; esac
# Measurement for lane_pool.py --measure. Codex: the headroom gate's --json reading, with its
# consultation log pointed at /dev/null (a probe is not a dispatch). Claude: each account's usage
# snapshot (lane_pool.py docstring); a missing, stale, expired or malformed one is unmeasured.
lane_pool_pick() {
  if [ -n "${SPAWN_LANE_POOL_MEASUREMENTS:-}" ]; then
    python3 -I "$LANE_SCRIPT_DIR/lane_pool.py" --measurements "$SPAWN_LANE_POOL_MEASUREMENTS"
  else
    python3 -I "$LANE_SCRIPT_DIR/lane_pool.py"
  fi
}
# One JSON row per runtime decision. Best-effort: a write failure never blocks the lane.
DECISION_BY="" ; DECISION_REASON=""
log_runtime_decision() {
  local log="${SPAWN_LANE_DECISION_LOG:-$HOME/.claude/analytics/lane-runtime.jsonl}"
  python3 -I -c '
import json, os, sys, time
os.makedirs(os.path.dirname(sys.argv[1]) or ".", exist_ok=True)
keys = ("runtime", "decided_by", "pool", "reason", "class", "ticket", "session")
row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **dict(zip(keys, sys.argv[2:]))}
with open(sys.argv[1], "a") as f:
    f.write(json.dumps(row) + "\n")
' "$log" "$RUNTIME" "$DECISION_BY" "${PICK_POOL:-}" "$DECISION_REASON" "$CLASS" "$TICKET" "${CLAUDE_SESSION_ID:-}" \
    2>/dev/null || true
}
if [ -z "$RUNTIME" ]; then
  CODEX_ONLY="" ; CLAUDE_ONLY=""
  [ "$NO_NETWORK" = 1 ] && CODEX_ONLY="$CODEX_ONLY --no-network"
  [ "$CLAUDE_CLASS" = 0 ] && CODEX_ONLY="$CODEX_ONLY --class $CLASS"
  case "$MODEL" in gpt-*) CODEX_ONLY="$CODEX_ONLY --model $MODEL" ;; esac
  if [ -n "$CODEX_ONLY" ]; then
    echo "spawn-lane.sh:${CODEX_ONLY} is codex-only and no --runtime was named. Codex: pass --runtime codex. Claude: drop it." >&2
    exit 2
  fi
  [ -n "$WORKTREE" ] && CLAUDE_ONLY="$CLAUDE_ONLY --worktree"
  [ -n "$MCP_CFG" ] && CLAUDE_ONLY="$CLAUDE_ONLY --mcp-config $MCP_CFG"
  [ "$MODE" != bypassPermissions ] && CLAUDE_ONLY="$CLAUDE_ONLY --mode"
  [ -n "$MAX_TURNS$MAX_BUDGET" ] && CLAUDE_ONLY="$CLAUDE_ONLY --max-turns/--max-budget-usd"
  if [ -n "$CLAUDE_ONLY" ]; then
    RUNTIME=claude ; DECISION_BY=pinned
    DECISION_REASON="pinned by claude-only option passed for this lane:${CLAUDE_ONLY}; the pool measurement was not consulted"
    echo "spawn-lane.sh: runtime claude ($DECISION_REASON)" >&2
  else
    AUTO_PICKED=1
    PICK="$(lane_pool_pick)" || PICK=""
    PICK_RUNTIME="" ; PICK_POOL="" ; PICK_REASON=""
    { read -r PICK_RUNTIME PICK_POOL; IFS= read -r PICK_REASON; } <<< "$PICK" || true
    case "$PICK_RUNTIME" in
      claude|codex) RUNTIME="$PICK_RUNTIME" ;;
      *) RUNTIME=claude; PICK_POOL=claude; PICK_REASON="fallback: the pool picker gave no answer" ;;
    esac
    case "$PICK_POOL" in credits:*)
      CREDIT_POOL="${PICK_POOL#credits:}"
      CREDIT_LAUNCH="$(python3 -I "$LANE_SCRIPT_DIR/lane_credits.py" launch "$CREDIT_POOL")" || CREDIT_LAUNCH=""
      { read -r CREDIT_SETTINGS; read -r MAX_BUDGET; } <<< "$CREDIT_LAUNCH" || true
      if [ -z "$CREDIT_SETTINGS" ] || [ -z "$MAX_BUDGET" ]; then
        PICK_REASON="fallback: $PICK_POOL is not launchable; $PICK_REASON"
        PICK_POOL=claude ; CREDIT_POOL="" ; CREDIT_SETTINGS="" ; MAX_BUDGET=""
      fi ;;
    esac
    DECISION_BY=pool ; DECISION_REASON="$PICK_REASON"
    echo "spawn-lane.sh: runtime $RUNTIME (pool $PICK_POOL; $PICK_REASON)" >&2
    case "$PICK_POOL" in claude:*)
      echo "spawn-lane.sh: spawn-lane.sh cannot select a Claude account; this lane runs on the terminal \`claude auth login\` account" >&2 ;;
    esac
  fi
fi
case "$RUNTIME" in
  claude)
    [ "$CLAUDE_CLASS" = 1 ] || { echo "spawn-lane.sh: claude --class must be standard|research|implementation" >&2; exit 2; }
    [ "$NO_NETWORK" = 1 ] && { echo "spawn-lane.sh: --no-network is codex-only; a claude lane's network is set by its permission mode" >&2; exit 2; }
    if [ -z "$MODEL" ]; then
      case "$LANE_ROLE" in implementation|fix|spec) MODEL=opus ;; *) MODEL=sonnet ;; esac
      [ "$CLASS" = implementation ] && MODEL=opus
    fi ;;
  codex)
    if [ "$EFFORT_SET" = 1 ]; then
      case "$LANE_EFFORT" in
        low|medium|high|xhigh) ;;
        *) printf "spawn-lane.sh: codex --effort must be low|medium|high|xhigh (got '%s')\n" "$LANE_EFFORT" >&2; exit 2 ;;
      esac
    fi ;;
  *) echo "spawn-lane.sh: --runtime must be claude|codex (got '$RUNTIME')" >&2; exit 2 ;;
esac
[ -n "$DECISION_BY" ] || { DECISION_BY=explicit; DECISION_REASON="--runtime $RUNTIME"; }
log_runtime_decision

# ---- repo-supplied lane hook, now that the runtime is known -------------------------------
# Sourced after the pick so its LANE_MCP_CONFIG cannot pin the runtime: on 2026-12-03 an
# unconditional hook export pinned every lane in its repo to claude (lane cca71a7b qualified for
# Codex). Only an explicit --mcp-config pins (above).
LANE_HOOK="${LANE_CWD:-$PWD}/.claude/lane-env.sh"
if [ -r "$LANE_HOOK" ]; then . "$LANE_HOOK"; fi
if [ -n "${LANE_MCP_CONFIG:-}" ] && [ -z "$MCP_CFG" ]; then
  if [ "$RUNTIME" = claude ]; then
    MCP_CFG="$LANE_MCP_CONFIG"
    echo "spawn-lane.sh: attaching LANE_MCP_CONFIG as --mcp-config (environment; it did not pick the runtime)" >&2
  else
    echo "spawn-lane.sh: ignoring LANE_MCP_CONFIG on a codex lane (environment, not an explicit --mcp-config; codex takes no MCP config)" >&2
  fi
fi
unset LANE_MCP_CONFIG

# Snapshot every existing worktree before dispatch, for every class: the commit guard and the
# LANE RESULT artifact both resolve the lane's worktree against its own initial HEAD, never the
# launching checkout's HEAD.
GUARD_STATE="$(mktemp "${TMPDIR:-/tmp}/lane-heads.XXXXXX")"
python3 "$LANE_SCRIPT_DIR/lane_commit_guard.py" snapshot "$PWD" > "$GUARD_STATE"
check_commits() {
  python3 "$LANE_SCRIPT_DIR/lane_commit_guard.py" check "$GUARD_STATE" "$PWD" "$RUNTIME" "$WORKTREE"
}

# Proof failure is distinct from runtime/dead-lane errors. Exit 75 means deferred:
# it is neither acceptance nor failure, and the worktree is always kept for salvage.
run_proof() {
  [ "${#PROOF[@]}" -gt 0 ] || return 0
  python3 "$LANE_SCRIPT_DIR/lane_proof.py" "$GUARD_STATE" "$PWD" "$1" "$TICKET" "$WORKTREE" "${PROOF[@]}"
}

# ---- lane row (one writer: work_state.py lane-row) --------------------------------------
# A full row (lane id, parent manager, runtime, model, pid + start time, outfile, worktree) lets
# the work-state engine prove a lane live by pid identity and bind it, for both runtimes. The pid
# is this launcher's: it either execs the runtime or waits on it, so it lives exactly as long as
# the lane. Best-effort: a write failure never blocks the lane.
record_lane_row() {
  LANE_ID="$1"
  echo "spawn-lane.sh: lane id $1 (bind: work_state.py carrier --type lane --id $1)" >&2
  [ -n "${CLAUDE_SESSION_ID:-}" ] || return 0
  python3 -I "$LANE_SCRIPT_DIR/work_state.py" lane-row --lane "$1" --parent "$CLAUDE_SESSION_ID" \
    --runtime "$2" --model "$MODEL" --pid "$$" --outfile "${3:-}" --worktree "${WORKTREE:-$(pwd -P)}" \
    ${ACCOUNT_PREFERRED:+--account-preferred "$ACCOUNT_PREFERRED"} \
    >/dev/null 2>&1 || true
}

# ---- Claude account preflight (two accounts; references/manager-contract.md §Lane runtimes) --
# A headless Claude lane runs on the terminal `claude auth login`, not the desktop login. The
# preferred account is named in a private one-line file; its email never leaves that file: only
# a boolean reaches the row and stderr. Absent file, failing or slow `claude auth status`, or no
# email → unknown, skipped silently. A mismatch warns once and NEVER blocks the lane.
ACCOUNT_PREFERRED=""
claude_account_preflight() {
  local pref="$HOME/.claude/run/preferred-claude-account"
  [ -r "$pref" ] || return 0
  ACCOUNT_PREFERRED="$(python3 -I -c '
import json, subprocess, sys
want = open(sys.argv[1]).read().strip().lower()
if not want:
    sys.exit(0)
try:
    out = subprocess.run(["claude", "auth", "status", "--json"], capture_output=True, text=True,
                         timeout=15, stdin=subprocess.DEVNULL)
    got = json.loads(out.stdout).get("email") if out.returncode == 0 else None
except (OSError, ValueError, AttributeError, subprocess.TimeoutExpired):
    got = None
if isinstance(got, str) and got.strip():
    print("true" if got.strip().lower() == want else "false")
' "$pref" 2>/dev/null)" || ACCOUNT_PREFERRED=""
  if [ "$ACCOUNT_PREFERRED" = false ]; then
    echo "spawn-lane.sh: lane runs on a non-preferred Claude login; run \`claude auth login\` as the preferred account" >&2
  fi
  return 0
}



if [ "$RUNTIME" = codex ]; then
  # Codex has no equivalent turn/spend caps. Refuse explicitly rather than drop them.
  if [ -n "$MAX_TURNS$MAX_BUDGET" ]; then
    echo "spawn-lane.sh: --max-turns/--max-budget-usd are claude-only" >&2; exit 2
  fi
  # ---- parity: refuse options this path cannot honor, never accept-and-drop -------------
  # Accepting a capability-bearing option and then omitting the capability is a dead-lane
  # defect: a caller asking for a restrictive --mode would get Codex's unrelated defaults,
  # and an explicit --mcp-config (LANE_MCP_CONFIG never reaches here: it is ignored on codex) would
  # become dead data while the skill still promises the lane gets those MCPs.
  [ -n "$WORKTREE" ] && { echo "spawn-lane.sh: --worktree is claude-only; create it first and pass --cwd" >&2; exit 2; }
  [ -n "$MCP_CFG" ] && { echo "spawn-lane.sh: --mcp-config is claude-only; supplied MCP config is unsupported on codex. Keep this lane on claude." >&2; exit 2; }
  [ "$MODE" != bypassPermissions ] && { echo "spawn-lane.sh: --mode is claude-only; codex sandboxing is set by this script. Keep this lane on claude." >&2; exit 2; }

  # All Codex launches, including explicit model overrides, consult the central cap gate.
  # Unknown-cap routes intentionally dispatch; missing or malformed gate responses do not.
  GATE="$HOME/.claude/scripts/codex-headroom.sh"
  [ -x "$GATE" ] || { echo "spawn-lane.sh: missing executable headroom gate" >&2; exit 2; }
  GATE_RC=0
  ROUTE="$("$GATE" --route "$CLASS")" || GATE_RC=$?
  case "$GATE_RC" in
    0|1) ;;
    *) echo "spawn-lane.sh: headroom gate failed (rc=$GATE_RC); use Claude" >&2; exit 2 ;;
  esac
  read -r ROUTED_MODEL EFFORT EXTRA <<< "$ROUTE" || true
  case "$ROUTED_MODEL" in
    gpt-*) ;;
    *) echo "spawn-lane.sh: unusable headroom model; refusing" >&2; exit 2 ;;
  esac
  case "$EFFORT" in
    low|medium|high|xhigh|max) ;;
    *) echo "spawn-lane.sh: unusable headroom effort; refusing" >&2; exit 2 ;;
  esac
  [ -z "$EXTRA" ] && [ "$ROUTE" = "$ROUTED_MODEL $EFFORT" ] || {
    echo "spawn-lane.sh: malformed headroom route; refusing" >&2; exit 2;
  }
  # An auto-picked Codex lane drops a Claude model name (opus/sonnet/haiku/claude-*): the gate's
  # class route is its model. Only an explicit --runtime codex keeps an explicit --model.
  if [ "$AUTO_PICKED" = 1 ] && [ -n "$MODEL" ]; then
    case "$MODEL" in gpt-*) ;; *)
      echo "spawn-lane.sh: claude model $MODEL does not apply on codex; class $CLASS routes to $ROUTED_MODEL $EFFORT" >&2
      MODEL="" ;;
    esac
  fi
  : "${MODEL:=$ROUTED_MODEL}"
  EFFORT_SOURCE="route for class $CLASS"
  if [ "$EFFORT_SET" = 1 ]; then
    EFFORT="$LANE_EFFORT"
    EFFORT_SOURCE="explicit --effort"
  fi
  printf 'spawn-lane.sh: codex effort %s (%s)\n' "$EFFORT" "$EFFORT_SOURCE" >&2

  # ---- writable roots: BOTH git dirs, and ENCODED, never interpolated -------------------
  # Both, because in a linked worktree --absolute-git-dir is .git/worktrees/<name> (HEAD,
  # index, per-worktree refs) while objects and refs/heads live in the COMMON dir, outside
  # the workspace. Granting only the first writes the file then dies on
  # `Operation not permitted` — the manager's actual shape.
  #
  # THE COMMON GRANT IS A REAL WIDENING. Do not repeat the earlier claim that it is "bounded
  # by one-lane-one-worktree" — that was false. The common dir carries every local and
  # remote-tracking ref, the stash, the object database, shared config, and metadata for
  # EVERY linked worktree of this repo. It is also a persistence path: a lane can rewrite
  # `.git/config` to point core.hooksPath at a hook it placed there, so a later git command
  # in the parent or a sibling worktree would execute lane-authored code outside this
  # sandbox. What actually bounds the blast radius is that the lane CANNOT PUSH (below), so
  # damage stays local and is recoverable by discarding the worktree and resetting refs.
  #
  # The value is TOML, and it was previously built by pasting the path between literal
  # quotes. A `"` in a path then injects ADDITIONAL writable roots — demonstrated granting
  # ~/.ssh with exit 0 and no shell metacharacter. Encode with a real serializer.
  GIT_DIR_PATH="$(git rev-parse --path-format=absolute --absolute-git-dir 2>/dev/null || true)"
  GIT_COMMON_PATH="$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)"
  [ -n "$GIT_DIR_PATH" ] || { echo "spawn-lane.sh: --runtime codex must run inside a git repo (--cwd)" >&2; exit 2; }
  ROOTS_JSON="$(GIT_DIR_PATH="$GIT_DIR_PATH" GIT_COMMON_PATH="$GIT_COMMON_PATH" /usr/bin/python3 -c '
import json, os, sys
roots = [os.environ["GIT_DIR_PATH"]]
common = os.environ.get("GIT_COMMON_PATH") or ""
if common and common != roots[0]:
    roots.append(common)
for r in roots:
    # A control character cannot appear in a path we are willing to grant; refuse rather
    # than emit an escape whose handling in the TOML reader we have not verified.
    if any(ord(c) < 0x20 for c in r):
        sys.exit("spawn-lane.sh: refusing a git dir containing a control character")
print(json.dumps(roots))')" || exit 2

  # ---- network ON, push OFF -----------------------------------------------------------
  # Network is OPEN by default (founder, 2026-12-06: "allow codex with network"). A lane that
  # cannot reach a package registry, a vendor API or a doc page fails on exactly the work it
  # was picked for. `--no-network` closes egress for a lane that must stay offline.
  #
  # Open egress plus a preserved HOME would hand the lane the operator's push authority
  # (ssh keys, credential helpers), with no ref-level restriction. Until 2026-12-06 egress
  # was denied to avoid that. Now push is refused at git itself: GIT_CONFIG_PARAMETERS
  # rewrites every network push URL (pushInsteadOf over git@, ssh://, https://, http://,
  # git://) to a scheme with no transport, so `git push` dies with
  #   git: 'remote-codex-lane-push-denied' is not a git command
  # Fetch and clone are untouched (insteadOf, not pushInsteadOf). It is a guard against an
  # accidental push, not a wall: the lane could unset the variable. The mission text below
  # forbids pushing too, and the manager still grades what landed.
  #
  # THE SEAM is unchanged: the lane commits; the MANAGER pushes after grading the artifact.
  CARGS=( --skip-git-repo-check -m "$MODEL" -s workspace-write
          -c "model_reasoning_effort=$EFFORT"
          -c "sandbox_workspace_write.writable_roots=$ROOTS_JSON" )
  if [ "$NO_NETWORK" = 1 ]; then
    CARGS+=( -c "sandbox_workspace_write.network_access=false" )
  else
    CARGS+=( -c "sandbox_workspace_write.network_access=true" )
  fi
  PUSH_DENY=""
  for prefix in "git@" "ssh://" "https://" "http://" "git://"; do
    PUSH_DENY="$PUSH_DENY 'url.codex-lane-push-denied://.pushinsteadof'='$prefix'"
  done
  PUSH_DENY="${PUSH_DENY# }"

  # ---- dead-lane signal ----------------------------------------------------------------
  # The claude path gets --output-format json, so empty stdout + exit 0 proves it never ran.
  # Codex has no equivalent unless asked: docs/codex-lane-contract.md requires -o <outfile>
  # and grades THAT to separate DEAD from BLOCKED-ON-QUOTA. Without it a caller has no
  # runtime-health signal at all.
  # ONE id names the lane: the default outfile is <lane key>.json, so the path a caller sees and
  # the lane-row key agree (2026-11-25: two uuids left a Codex lane unbindable).
  LANE_KEY="codex-lane-$(uuidgen | tr 'A-Z' 'a-z')"
  LANE_OUT="${LANE_OUT:-${TMPDIR:-/tmp}/$LANE_KEY.json}"
  CARGS+=( -o "$LANE_OUT" )
  echo "spawn-lane.sh: codex lane output -> $LANE_OUT" >&2

  # ---- Session-Id trailer --------------------------------------------------------------
  # ~/.codex/AGENTS.md requires every Codex commit to carry a Session-Id trailer, and no
  # commit-msg hook exists here to add one. The launcher cannot force the model's git
  # invocation, so it does the two things it CAN do deterministically: mint a stable lane
  # key (above), and state the requirement in the mission every single time.
  # The lane never pushes; the session that spawned it does, and owns the resulting PR. Record
  # lane -> parent session BEFORE the identity scrub below, so a PR whose commits carry only lane
  # keys still resolves to a session a peer can message. Best-effort: a write failure never
  # blocks the lane.
  claim_fix_lane "$LANE_KEY"
  record_lane_row "$LANE_KEY" codex "$LANE_OUT"
  MISSION="$MISSION

--- appended by spawn-lane.sh (non-negotiable) ---
Every commit you make MUST carry this git trailer, or it is invalid on this machine:
  --trailer \"Session-Id: $LANE_KEY\"
Do NOT push, open a PR, or touch a remote. Commit locally and report your branch and SHAs;
the manager pushes after grading. If you find yourself wanting to push, you are done.
If with-heavy-lock refuses with \"Codex sandbox\", heavy commands cannot run here: do not retry,
report those tests as NOT RUN (Unverified)."

  # Same stdin discipline as the claude path, and for the same reason: `codex exec` with an
  # inherited pipe hangs on "Reading additional input from stdin" and never runs the mission.
  # The mission is already in argv (a `-` mission was read above), so stdin is always /dev/null.
  # Never exec: the lane must return here so the LANE RESULT block prints for every class.
  LANE_LAUNCHED=1
  env -u CLAUDE_SESSION_ID -u CLAUDE_CODE_ENTRYPOINT -u CLAUDECODE CYNAP_HEADLESS_LANE=1 \
    GIT_CONFIG_PARAMETERS="${GIT_CONFIG_PARAMETERS:+$GIT_CONFIG_PARAMETERS }$PUSH_DENY" \
    codex exec "${CARGS[@]}" "$MISSION" < /dev/null &
  await_lane $!
  CODEX_RC=$LANE_RC
  PROOF_RC=0
  run_proof "$LANE_KEY" || PROOF_RC=$?
  [ "$CODEX_RC" -ne 0 ] && exit "$CODEX_RC"
  [ "$PROOF_RC" -eq 0 ] || exit "$PROOF_RC"
  if [ "$CLASS" = implementation ]; then check_commits; fi
  exit 0
fi

# The lane deny list, one owner (see --connectors in the header). Planned founder-verb entries
# (specs/2026-11-30-manager-ticks.md) belong here too, outside the --connectors opt-out.
lane_disallowed_tools() {
  [ "$CONNECTORS" = full ] && return 0
  local rules=( 'mcp__*__send_*' 'mcp__*__*_post' 'mcp__*__share_*' 'mcp__*__forward'
                'mcp__*__reply' 'mcp__*__apply_migration' ) line local_file
  local_file="$HOME/.claude/lane-disallowed-tools.txt"
  if [ -f "$local_file" ]; then
    while IFS= read -r line || [ -n "$line" ]; do
      line="${line%%#*}"; line="$(printf '%s' "$line" | tr -d '[:space:]')"
      [ -n "$line" ] && rules+=( "$line" )
    done < "$local_file"
  fi
  local -a extra=()
  IFS=',' read -r -a extra <<< "${LANE_DISALLOWED_TOOLS:-}"   # read -a: a rule's `*` never globs
  for line in ${extra[@]+"${extra[@]}"}; do
    line="$(printf '%s' "$line" | tr -d '[:space:]')"
    [ -n "$line" ] && rules+=( "$line" )
  done
  local IFS=','
  printf '%s' "${rules[*]}"
}

case "$LANE_EFFORT" in low|medium|high|xhigh|max) ;; *) echo "spawn-lane.sh: --effort must be low|medium|high|xhigh|max (got '$LANE_EFFORT')" >&2; exit 2 ;; esac
LANE_SESSION="$(uuidgen | tr 'A-Z' 'a-z')"
ARGS=( --permission-mode "$MODE" --session-id "$LANE_SESSION" --model "$MODEL" --effort "$LANE_EFFORT" )
# CLI probe (2026-11-04): --help lists --max-budget-usd. --max-turns is
# registered with hideHelp() in the installed CLI; --help omits that supported option.
[ -n "$MAX_TURNS" ] && ARGS+=( --max-turns "$MAX_TURNS" )
[ -n "$MAX_BUDGET" ] && ARGS+=( --max-budget-usd "$MAX_BUDGET" )
[ -n "$CREDIT_SETTINGS" ] && ARGS+=( --settings "$CREDIT_SETTINGS" )
[ -n "$WORKTREE" ] && ARGS+=( --worktree "$WORKTREE" )
[ -n "$MCP_CFG" ] && ARGS+=( --mcp-config "$MCP_CFG" )
LANE_DENY="$(lane_disallowed_tools)"
# One `=` token: the flag is variadic, so a space-form list would swallow the mission.
[ -n "$LANE_DENY" ] && ARGS+=( "--disallowedTools=$LANE_DENY" )
ARGS+=( -p --output-format json --permission-prompts none )

# Stdin discipline: an inherited pipe or tty makes `claude -p` wait on stdin and can
# silently no-op the run (observed: exit 0, 0 bytes, zero work, locked empty worktree).
# Unless the mission itself came from stdin, hard-detach stdin from /dev/null.
# Identity scrub: the child must not masquerade as the parent session.
#
# Two env settings every headless claude lane carries:
#   CLAUDE_CODE_FORK_SUBAGENT=0  since 2.1.302 `-p` forks subagents by default, and a fork
#       bypasses the Model-why gate in the dispatch normalizer. Pin it off for lanes.
#   CYNAP_HEADLESS_LANE=1        the marker serialize-heavy-ops.py reads: an interactive
#       session gets its heavy command rewritten to run under the lock, a headless lane has
#       no one to wait for a rewrite and keeps the deny.
#
# The JSON envelope is captured, not exec'd, so an auth death can be told apart from a run.
# A headless lane that is not logged in answers with envelope subtype:"success",
# is_error:true and rc=1: indistinguishable from a work failure unless the result text is read.
LANE_OUT="$(mktemp "${TMPDIR:-/tmp}/spawn-lane-out.XXXXXX")"  # removed by lane_result
[ -n "$CREDIT_POOL" ] || claude_account_preflight
claim_fix_lane "$LANE_SESSION"
record_lane_row "$LANE_SESSION" claude "${LANE_RECORD_OUTFILE:-}"
# Run claude as a child we can signal: with `exec` a kill of this pid killed claude, and
# capturing the envelope must not turn a lane cancel into an orphaned, still-working lane.
LANE_LAUNCHED=1
LANE_ENV=( env -u CLAUDE_SESSION_ID -u CLAUDE_CODE_ENTRYPOINT -u CLAUDECODE )
# An inherited key or token would outrank the credits key helper and bill another account.
[ -n "$CREDIT_POOL" ] && LANE_ENV+=( -u ANTHROPIC_API_KEY -u ANTHROPIC_AUTH_TOKEN )
LANE_ENV+=( CLAUDE_CODE_FORK_SUBAGENT=0 CYNAP_HEADLESS_LANE=1 )
if [ "$MISSION_SRC" = "-" ]; then
  "${LANE_ENV[@]}" claude "${ARGS[@]}" "$MISSION" > "$LANE_OUT" &
else
  "${LANE_ENV[@]}" claude "${ARGS[@]}" "$MISSION" < /dev/null > "$LANE_OUT" &
fi
await_lane $!
CLAUDE_RC=$LANE_RC
PROOF_RC=0
run_proof "$LANE_SESSION" || PROOF_RC=$?
# auth = the login or key was refused; credits = the balance ran out; empty = anything else.
LANE_DEATH="$(python3 -I -c 'import json,sys
try:
    e=json.load(open(sys.argv[1]))
except (ValueError, OSError):
    sys.exit(0)
if isinstance(e,list):
    e=next((x for x in reversed(e) if isinstance(x,dict) and x.get("type")=="result"), {})
r=e.get("result") if isinstance(e,dict) and e.get("is_error") is True else None
if isinstance(r,str):
    if r.startswith(("Failed to authenticate","Not logged in","Invalid API key",
            "Your apiKeyHelper script is failing")): print("auth")
    elif r.lower().startswith(("credit balance","your credit balance")) or "credit balance is too low" in r: print("credits")
' "$LANE_OUT")"
if [ -n "$CREDIT_POOL" ] && [ -n "$LANE_DEATH" ]; then
  CREDITS_PARKED=1
  echo "spawn-lane.sh: CREDITS PARKED ($LANE_DEATH): $(python3 -I "$LANE_SCRIPT_DIR/lane_credits.py" park "$CREDIT_POOL" 2>&1)" >&2
  exit 3
fi
[ "$LANE_DEATH" = auth ] && AUTH_DEAD=1
if [ "$AUTH_DEAD" = 1 ]; then
  echo "spawn-lane.sh: AUTH DEAD: this lane's claude is not logged in. One human step: run \`claude /login\`, then re-spawn the lane." >&2
  exit 3
fi
cat "$LANE_OUT"
[ "$CLAUDE_RC" -eq 0 ] || exit "$CLAUDE_RC"
if python3 -c 'import json,sys
try:
    e=json.load(open(sys.argv[1]))
except (ValueError, OSError):
    sys.exit(1)
# --output-format json may contain init/tool events followed by the final result.
if isinstance(e,list):
    e=next((x for x in reversed(e) if isinstance(x,dict) and x.get("type")=="result"), {})
sys.exit(0 if isinstance(e,dict) and e.get("is_error") is True else 1)' "$LANE_OUT"; then
  echo "spawn-lane.sh: claude final result is_error=true" >&2
  exit 1
fi
[ "$PROOF_RC" -eq 0 ] || exit "$PROOF_RC"
if [ "$CLASS" = implementation ]; then check_commits; fi
exit 0
