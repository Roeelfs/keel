#!/usr/bin/env bash
# codex-dispatch.sh — run a headless Codex offload lane with a MINIMAL preamble.
#
# WHY. Every dispatch re-sends its preamble and bills it against the weekly cap, which is the
# binding constraint on offload (a window holds ~29 default dispatches). Measured 2026-08-12 on a
# one-word prompt, same model, same prompt, same sandbox:
#
#   default invocation   input 20,530  (cached 11,008 + fresh 9,522)   skills block 16,447 chars
#   via this script      input 14,371  (cached 11,008 + fresh 3,363)   skills block  2,914 chars
#                        -> 30% less total input, 65% less of the VARIABLE part
#
# The 11,008-token cached prefix is Codex's own base instructions: not removable, and cached.
# What this script removes is everything that is re-sent per dispatch for no benefit to a bounded,
# self-contained lane:
#   * plugin-provided skill catalogs — 10 skill roots, 147 entries, only 75 unique; the vercel
#     plugin alone contributed 54 entries
#   * the <recommended_plugins> block — ~5,900 chars advertising plugins that are NOT installed
#   * the operator's global ~/.codex/AGENTS.md and the ~/.agents/skills root
#
# HOW. Two isolations, because one is not enough:
#   CODEX_HOME -> a lean profile (no plugins, no MCP servers, no marketplaces)
#   HOME       -> a scratch dir, because the ~/.agents/skills root resolves off $HOME and is
#                 therefore invisible to CODEX_HOME alone. This was measured, not assumed: with
#                 CODEX_HOME alone the skills block was still 16,312 chars.
#
# THE LANE MUST BE ABLE TO WRITE ITS OWN OUTFILE. Measured 2026-08-12: a research lane ran the
# whole census, then died writing nothing, because this wrapper passed `-s read-only` — the CLI
# cannot create the `-o` file in a read-only sandbox. It exited having said "provide a writable
# workspace and I will write the report", and only the log survived. The lane looked dead; it was
# muzzled. So: cwd is a FRESH per-dispatch scratch dir (writable) and the real workdir is NOT
# attached as a WRITABLE root. `--add-dir` is NOT a read grant: the CLI's own help says "Additional
# directories that should be writable alongside the primary workspace", and under `-s workspace-write`
# it handed every lane WRITE access to the real repo (canary 2026-09-06: 5/5 lanes wrote into the
# added dir). Reads need no grant at all — measured on codex 0.153.4, cwd=$SCRATCH, no --add-dir:
#   ABS_READ  head -1 <repo>/package.json   -> "{"                    (allowed)
#   ABS_LIST  ls <repo>                     -> AGENTS.md CLAUDE.md ... (allowed)
#   WRITE     touch <repo>/canary           -> Operation not permitted (denied)
# So: writable = $SCRATCH only, readable = everywhere.
#
# BUT cwd IS NOT THE WORKDIR, AND THAT BROKE EVERY RELATIVE PATH. Same canary, same run:
#   REL_READ  head -1 package.json          -> No such file or directory
# The lane sits in an empty temp dir, so a caller prompt naming `docs/specs/foo.md` — which is what
# the spec-review contract mandates — resolves to nothing and the lane reports it cannot see the
# repo. Between 2026-09-06 03:2x and 13:4x this argument was accepted and then ignored entirely.
# Fixed by conveying the workdir WITHOUT making it writable: a `repo` symlink inside $SCRATCH plus a
# REPO header prepended to the prompt. Never "fix" this by moving `-C` to the workdir — under
# workspace-write the working root IS the writable root, which is the write grant this removed.
#
# CONSEQUENCE OF THE HOME ISOLATION — read before using: the lane gets NO git identity, NO ssh
# keys, and none of the operator's shell config. That is correct for a read-only document-producing
# lane and WRONG for anything that commits, pushes, or authenticates over ssh. Those stay on Claude
# anyway under the (a)/(b)/(c) test. The lane can still READ any repo — it works from `-C`, not $HOME.
#
# Overriding HOME also means the CLI cannot be invoked through an asdf/rbenv-style shim: the shim
# resolves its own runtime through $HOME and dies rc=126/127. This script invokes the real node and
# the real codex.js directly for that reason.
#
# NEVER BACKGROUND THIS WITH SHELL `&` OR `nohup`. Measured 2026-08-12: a lane launched as
# `nohup codex-dispatch.sh ... &` from a tool call was KILLED when that call returned — the
# harness reaps the process group. The tell is unambiguous: the EXIT trap never fires, so an
# orphaned scratch dir is left behind and no verdict line is ever printed. It reads exactly like
# a lane that crashed on its own. Use the Bash tool's `run_in_background: true` instead; that is
# harness-tracked and survives the call. Two separate deaths were mistaken for one Codex bug:
# this, and the read-only sandbox above.
#
# A LANE THAT SAVES ITS ANSWER TO A FILE USED TO LOSE IT. Measured 2026-09-13 (product-repo session, class
# research, CODEX_NETWORK=1, gpt-5.6-terra): 4 of 5 lanes wrote an 8-14 KB document into $SCRATCH
# and ended with only a markdown link to it, e.g.
#   [name.md](/private/var/folders/.../T/codex-lane-XXXX/name.md)        119-183 bytes
# `-o` captures the FINAL MESSAGE, so the floor flagged each one SUSPECT ARTIFACT (rc=6) and the
# EXIT trap then deleted the real document with $SCRATCH. 2 of the 4 were recovered only by an
# external copy loop. Telling the lane "your FINAL MESSAGE must be the complete document; do not
# write it to a file" fixed 4/4 re-dispatches. So, both on purpose:
#   * every prompt ends with that DELIVERY contract (prevention);
#   * before any grading exit, a final message that points at exactly ONE file inside $SCRATCH and
#     is smaller than it gets that file PROMOTED to the artifact (still graded by the floor), and
#     every other lane-written *.md is copied to <outfile>.salvaged.md (recovery). Paths are
#     canonicalized: the lane reports /private/var/... while mktemp hands us /var/..., and the
#     `repo` symlink resolves to WORKDIR, so a link into the real repo is never promoted.
#
# Usage:
#   codex-dispatch.sh <class> <promptfile> <outfile> [workdir]
#     class = frontier|falsifier|review|research|mining|census|trivial
#             (codex-headroom.sh --route owns the model AND effort for each class)
#     workdir = the repo the lane reads. Readable, never writable; exported to the lane as
#               $SCRATCH/repo and named in a REPO header prepended to the prompt.
#   Writes <outfile> on success, plus <outfile>.log always, <outfile>.suspect on a sub-floor
#   answer, and <outfile>.salvaged.md whenever the lane left documents in its scratch dir.
#   CODEX_SERVICE_TIER=fast  latency tier for a lane a caller is actively waiting on. Unset by default.
#   CODEX_NETWORK=0  close the lane's shell network access. ON by default (founder, 2026-12-06:
#                    "allow codex with network"): a lane that hits a vendor doc, a CVE, an RFC or
#                    an API fails without it, and the isolated HOME means the lane holds no git
#                    identity, ssh key or credential helper, so egress confers no push authority.
#                    Probed 2026-12-06: default lane `curl https://example.com` -> HTTP 200; with
#                    CODEX_NETWORK=0 -> `curl: (6) Could not resolve host: example.com`.
# Exits 2 without dispatching when the headroom gate says the cap is too hot.

set -uo pipefail

CLASS="${1:?usage: codex-dispatch.sh <class> <promptfile> <outfile> [workdir]}"
PROMPT="${2:?missing promptfile}"
OUT="${3:?missing outfile}"
WORKDIR="${4:-$PWD}"

LEAN_CODEX_HOME="${CODEX_LEAN_HOME:-$HOME/.codex-lean}"
LEAN_HOME="${CODEX_LEAN_SCRATCH_HOME:-/tmp/codex-leanhome}"

[ -f "$PROMPT" ] || { echo "codex-dispatch: no such promptfile: $PROMPT" >&2; exit 3; }
# A workdir that does not exist is a lane that will report "I cannot see the repo" after spending
# a model call. Fail before the dispatch, not after it.
[ -d "$WORKDIR" ] || { echo "codex-dispatch: no such workdir: $WORKDIR" >&2; exit 3; }
WORKDIR="$(cd "$WORKDIR" && pwd -P)"

# --- capacity gate: never dispatch blind -------------------------------------
# The gate owns the whole route — model AND effort — in one case statement. This script used to
# keep its own class->effort table beside the gate's class->model table; two hand-maintained
# copies of one contract drift, so there is now one.
[ "${CODEX_DISPATCH_DRY_RUN:-0}" = "1" ] && export CODEX_HEADROOM_SELF_TEST=1   # dry-run consultations are self-test rows
ROUTE="$("$HOME/.claude/scripts/codex-headroom.sh" --route "$CLASS" 2>/dev/null)"
MODEL="${ROUTE%% *}"
EFFORT="${ROUTE##* }"
case "$EFFORT" in low|medium|high|xhigh|max) ;; *)
  echo "codex-dispatch: the gate returned no usable route ('$ROUTE') — refusing to dispatch blind." >&2
  exit 2 ;;
esac

# Verification surface: exercise routing and the live headroom classifier without spending a
# model call. Keep the prompt existence check above so dry runs still validate their inputs.
if [ "${CODEX_DISPATCH_DRY_RUN:-0}" = "1" ]; then
  printf 'class=%s model=%s effort=%s\n' "$CLASS" "$MODEL" "$EFFORT"
  exit 0
fi

# --- resolve the REAL runtime, never the shim --------------------------------
# CODEX_NODE_BIN / CODEX_JS_PATH exist so the regression test can stub the runtime and assert the
# ARGV this script builds, without spending a model call. Unset in every real dispatch.
NODE="${CODEX_NODE_BIN:-}"; CODEX_JS="${CODEX_JS_PATH:-}"
[ -n "$NODE" ] || for n in "$HOME"/.asdf/installs/nodejs/*/bin/node /opt/homebrew/bin/node /usr/local/bin/node; do
  [ -x "$n" ] && NODE="$n" && break
done
[ -n "$CODEX_JS" ] || for c in "$HOME"/.asdf/installs/nodejs/*/lib/node_modules/@openai/codex/bin/codex.js \
         /opt/homebrew/lib/node_modules/@openai/codex/bin/codex.js; do
  [ -f "$c" ] && CODEX_JS="$c" && break
done
# A CLI OLDER THAN THE ROSTER CANNOT SERVE THE ROSTER. Measured 2026-09-23: the roster, fetched by
# client 0.155.0, listed gen 6, while this path resolved 0.153.4, and every gen-6 call failed
# `The 'gpt-6-luna' model is not supported when using Codex with a ChatGPT account.` That is a
# model rejection that reads like an account problem. Warn before the call; the dead-lane branch
# names the fix after it.
CLI_VER=""; ROSTER_VER=""
if [ -n "$CODEX_JS" ] && [ -z "${CODEX_JS_PATH:-}" ]; then
  read -r CLI_VER ROSTER_VER CLI_STALE <<<"$(/usr/bin/python3 - "$(dirname "$(dirname "$CODEX_JS")")/package.json" "$HOME/.codex/models_cache.json" <<'PY' 2>/dev/null
import json,sys
def v(s): return tuple(int(x) for x in s.split(".")[:3] if x.isdigit())
cli=json.load(open(sys.argv[1]))["version"]
try: roster=json.load(open(sys.argv[2])).get("client_version") or ""
except Exception: roster=""
print(cli, roster or "-", "stale" if roster and v(cli) < v(roster) else "ok")
PY
)"
  [ "${CLI_STALE:-}" = stale ] && echo "codex-dispatch: WARNING — dispatch CLI $CLI_VER is older than the roster's client $ROSTER_VER; models it predates are rejected as 'not supported'. Fix: $(dirname "$NODE")/npm i -g @openai/codex@latest" >&2
fi
if [ -z "$NODE" ] || [ -z "$CODEX_JS" ]; then
  echo "codex-dispatch: could not resolve the real node + codex.js; refusing." >&2
  echo "  Repair the runtime before dispatching: a plain CLI fallback would grant repo writes." >&2
  exit 3
fi

# --- the lean profile is created on demand and is disposable -----------------
mkdir -p "$LEAN_CODEX_HOME" "$LEAN_HOME"
ln -sf "$HOME/.codex/auth.json" "$LEAN_CODEX_HOME/auth.json"
if [ ! -f "$LEAN_CODEX_HOME/config.toml" ]; then
  cat > "$LEAN_CODEX_HOME/config.toml" <<'TOML'
# Lean dispatch profile. Deliberately EMPTY of skills, plugins, marketplaces and MCP
# servers: a bounded self-contained lane needs none of them, and each is re-sent as
# preamble on every dispatch, billed against the weekly cap.
approval_policy = "never"
sandbox_mode = "read-only"
model_reasoning_effort = "medium"
TOML
fi

SCRATCH="$(mktemp -d "${TMPDIR:-/tmp}/codex-lane-XXXXXX")" || exit 4
trap 'rm -rf "$SCRATCH"' EXIT

# MODEL AVAILABILITY IS A SECOND, INDEPENDENT CAPACITY LIMIT. The headroom gate answers "is our
# QUOTA hot"; it cannot see "is this MODEL serving". Measured 2026-08-12: a lane died exit 1 on
# `ERROR: Selected model is at capacity. Please try a different model.` with quota at 7%. Stepping
# DOWN the ladder is a different call, not a blind retry of the same one — the standing rule
# against re-firing an identical failing call is not violated by changing the model.
# Make the workdir REACHABLE without making it writable. Two redundant channels on purpose: the
# symlink lets the lane `cd repo` and run git/ls there, and the header gives it the absolute base
# for any repo-relative path its caller wrote. Either alone has failed: the symlink is invisible to
# a prompt that says "the spec at docs/specs/x.md", and a header alone leaves `cd` nowhere to go.
ln -sfn "$WORKDIR" "$SCRATCH/repo"
LANE_PROMPT="$SCRATCH/prompt.md"
{
  printf 'REPO: %s\n' "$WORKDIR"
  printf 'Your shell starts in a scratch directory, NOT in the repo. Every repo-relative path in\n'
  printf 'this task is relative to REPO above: read `<path>` as `%s/<path>`, or `cd %s` first\n' "$WORKDIR" "$SCRATCH/repo"
  printf '(that symlink points at REPO). The repo is READ-ONLY: reads and git queries work, writes\n'
  printf 'are denied by the sandbox and are not part of any task given to you. Write only here: %s\n\n' "$SCRATCH"
  cat "$PROMPT"
  # Last, so it outranks any "save the report" phrasing in the caller's task. See the 2026-09-13 header.
  printf '\n\nDELIVERY: your FINAL MESSAGE is the deliverable; it is captured verbatim as the output.\n'
  printf 'Put the complete document in that message. Do not write the deliverable to a file and reply\n'
  printf 'with a link or a path: %s and everything in it is deleted when you finish.\n' "$SCRATCH"
} > "$LANE_PROMPT"

NET_ARGS=(--config sandbox_workspace_write.network_access=true)
[ "${CODEX_NETWORK:-1}" = "0" ] && NET_ARGS=(--config sandbox_workspace_write.network_access=false)
# Latency tier, opt-in. Callers that fan several lanes out and then wait on all of them (spec review)
# set CODEX_SERVICE_TIER=fast; a background census does not care and should not ask for it.
[ -n "${CODEX_SERVICE_TIER:-}" ] && NET_ARGS+=(--config "service_tier=\"$CODEX_SERVICE_TIER\"")

run_lane() {
  env HOME="$LEAN_HOME" CODEX_HOME="$LEAN_CODEX_HOME" PATH="$(dirname "$NODE"):/usr/bin:/bin" \
    "$NODE" "$CODEX_JS" exec --skip-git-repo-check --ignore-rules \
    -m "$1" -c "model_reasoning_effort=$EFFORT" \
    -s workspace-write -C "$SCRATCH" "${NET_ARGS[@]}" \
    -o "$SCRATCH/out.md" - < "$LANE_PROMPT" 2>&1 | tee "$SCRATCH/lane.log"
  return "${pipestatus[1]:-${PIPESTATUS[0]:-0}}"
}

case "$MODEL" in
  gpt-6.2-sol)   LADDER="gpt-6.2-sol gpt-6.1-sol gpt-6-sol gpt-6-luna" ;;   # 2026-11-22 D3 pin; acceptance on this plan unproven, so step down loudly
  gpt-6.3-astra) LADDER="gpt-6.3-astra gpt-6.2-astra gpt-6.2-sol gpt-6.1-sol" ;;   # 2026-12-13: 6.3 is rejected on this ChatGPT plan until it is rolled out; step down to 6.2 loudly, then never below sol
  gpt-6.2-astra) LADDER="gpt-6.2-astra gpt-6.2-sol gpt-6.1-sol" ;;   # a frontier judgment never degrades below sol   # a frontier judgment never degrades below sol
  gpt-6.1-sol) LADDER="gpt-6.1-sol gpt-6-sol gpt-6-luna" ;;   # 6.1 is rejected intermittently on a ChatGPT account (2026-10-01); step down
  gpt-6-astra) LADDER="gpt-6-astra gpt-6.1-sol gpt-6-sol" ;;   # a frontier judgment never degrades below sol
  gpt-6-sol)   LADDER="gpt-6-sol gpt-6-luna" ;;   # the prior-gen sol rung is retired; step straight down to luna
  gpt-6-luna)  LADDER="gpt-6-luna gpt-5.6-luna gpt-6-sol" ;;
  *)           LADDER="$MODEL gpt-6-luna" ;;
esac

# --- lane row: one writer (work_state.py lane-row), full row for the work-state engine ----
# pid + start time prove the lane live without matching a binary name; the outfile is the
# artifact it grades. This shell waits on every rung, so its pid lives exactly as long as the lane.
# Best-effort: a failed write never blocks the dispatch.
if [ -n "${CLAUDE_SESSION_ID:-}" ]; then
  python3 -I "$HOME/.claude/skills/sessions-to-chips/scripts/work_state.py" lane-row \
    --lane "codex-dispatch-$(basename "$SCRATCH")" --parent "$CLAUDE_SESSION_ID" --runtime codex \
    --model "$MODEL" --pid "$$" --outfile "$OUT" --worktree "$WORKDIR" >/dev/null 2>&1 || true
fi

rc=1
for m in $LADDER; do
  run_lane "$m"; rc=$?
  [ -s "$SCRATCH/out.md" ] && { MODEL="$m"; break; }
  if grep -qiE 'at capacity|model is not supported when using Codex' "$SCRATCH/lane.log" 2>/dev/null; then
    echo "codex-dispatch: $m is at capacity or rejected — stepping down the ladder." >&2
    [ "$m" = "${LADDER##* }" ] && break   # LAST RUNG keeps its log: it is copied to $OUT.log below, and the exit-7 CAUSE grep reads it
    rm -f "$SCRATCH/lane.log"; continue
  fi
  break   # a failure that is NOT capacity: stop, do not walk the whole ladder
done

# GRADE THE LANE BY ITS ARTIFACT, NEVER ITS EXIT CODE. A Codex run can exit 0 having answered a
# different question, and — as of 2026-08-12 — can exit 0 having written nothing at all. Say which
# happened, loudly, so the caller never reads an empty outfile as an empty finding.
# A NON-EMPTY ARTIFACT IS NOT AN ANSWER. Measured 2026-08-12: a lane returned 77 bytes reading
# "What output path should I use for -o?" — file present, exit 0, question unanswered. `-o` captures
# the model's FINAL MESSAGE, so a prompt that says "write the report to -o" invites exactly that.
# Floor is advisory: override with CODEX_MIN_ARTIFACT=0 for a lane whose answer is legitimately terse.
MIN_ARTIFACT="${CODEX_MIN_ARTIFACT:-400}"
mkdir -p "$(dirname "$OUT")" 2>/dev/null

# The lane log is the GRADING input (quota wall vs dead vs real) and $SCRATCH is deleted on exit,
# so it has to outlive the run or a dead lane is undiagnosable. Copied before ANY grading exit: a
# SUSPECT lane needs its log as much as a dead one.
[ -s "$SCRATCH/lane.log" ] && cp "$SCRATCH/lane.log" "$OUT.log" 2>/dev/null

# --- recover file-delivered work before the EXIT trap deletes it (2026-09-13 header) -----------
SCRATCH_REAL="$(cd "$SCRATCH" && pwd -P)"

# Every regular file the final message references that canonicalizes to a path INSIDE $SCRATCH.
# Markdown link targets (absolute or scratch-relative) plus bare absolute *.md paths; `file://`,
# `#anchor` and `:line[:col]` decorations are stripped. The wrapper's own files never count.
scratch_file_refs() {
  { grep -oE '\]\([^)[:space:]]+\)' "$SCRATCH/out.md" | sed -E 's/^\]\(//; s/\)$//'
    grep -oE '(file://)?/[^][:space:]()<>`"'"'"']+\.md' "$SCRATCH/out.md"
  } 2>/dev/null | while IFS= read -r ref; do
    ref="${ref#file://}"; ref="${ref%%#*}"
    ref="$(printf '%s' "$ref" | sed -E 's/:[0-9]+(:[0-9]+)?$//')"
    case "$ref" in /*) ;; *) ref="$SCRATCH_REAL/$ref" ;; esac
    dir="$(cd "$(dirname "$ref")" 2>/dev/null && pwd -P)" || continue
    p="$dir/$(basename "$ref")"
    case "$p" in
      "$SCRATCH_REAL/prompt.md"|"$SCRATCH_REAL/out.md"|"$SCRATCH_REAL/lane.log") continue ;;
      "$SCRATCH_REAL"/*) ;;
      *) continue ;;
    esac
    [ -f "$p" ] && [ ! -L "$p" ] && printf '%s\n' "$p"
  done | sort -u
}

# A pointer is not an answer, but the document it points at is. Promote only when the message names
# exactly one scratch file and is smaller than it — a substantive answer that merely cites a side
# file keeps its message, and the side file falls through to the salvage below.
PROMOTED=""
if [ -s "$SCRATCH/out.md" ]; then
  REFS="$(scratch_file_refs)"
  if [ -n "$REFS" ] && [ "$(printf '%s\n' "$REFS" | wc -l | tr -d ' ')" -eq 1 ]; then
    msg_bytes="$(wc -c < "$SCRATCH/out.md" | tr -d ' ')"
    doc_bytes="$(wc -c < "$REFS" | tr -d ' ')"
    if [ "$doc_bytes" -gt "$msg_bytes" ] && [ "$doc_bytes" -ge "$MIN_ARTIFACT" ]; then
      echo "codex-dispatch: PROMOTED — the final message ($msg_bytes bytes) only pointed at ${REFS#"$SCRATCH_REAL"/} ($doc_bytes bytes); that file is the artifact. The pointer was:" >&2
      head -c 200 "$SCRATCH/out.md" >&2; echo >&2
      cp "$REFS" "$SCRATCH/out.md" && PROMOTED="$REFS"
    fi
  fi
fi

# Every other document the lane left in scratch goes beside the outfile: one file verbatim, several
# concatenated under a provenance comment each. Runs on success too — a lane that answered in its
# message may still have written the fuller version to disk. `find` does not follow the repo symlink.
SALVAGE=()
while IFS= read -r -d '' f; do
  [ "$f" = "$PROMOTED" ] || SALVAGE+=("$f")
done < <(find "$SCRATCH_REAL" -path "$SCRATCH_REAL/repo" -prune -o -type f -name '*.md' \
           ! -path "$SCRATCH_REAL/prompt.md" ! -path "$SCRATCH_REAL/out.md" -print0 2>/dev/null | sort -z)
if [ "${#SALVAGE[@]}" -eq 1 ]; then
  cp "${SALVAGE[0]}" "$OUT.salvaged.md"
elif [ "${#SALVAGE[@]}" -gt 1 ]; then
  for f in "${SALVAGE[@]}"; do
    printf '<!-- salvaged from %s (%s bytes) -->\n' "${f#"$SCRATCH_REAL"/}" "$(wc -c < "$f" | tr -d ' ')"
    cat "$f"; printf '\n'
  done > "$OUT.salvaged.md"
fi
[ "${#SALVAGE[@]}" -gt 0 ] &&
  echo "codex-dispatch: SALVAGED ${#SALVAGE[@]} lane-written document(s) from scratch -> $OUT.salvaged.md" >&2

if [ -s "$SCRATCH/out.md" ] && [ "$(wc -c < "$SCRATCH/out.md" | tr -d " ")" -lt "$MIN_ARTIFACT" ]; then
  echo "codex-dispatch: SUSPECT ARTIFACT — only $(wc -c < "$SCRATCH/out.md" | tr -d ' ') bytes (floor $MIN_ARTIFACT):" >&2
  head -c 200 "$SCRATCH/out.md" >&2; echo >&2
  echo "  Treating as a dead lane. If this lane's answer is legitimately short, set CODEX_MIN_ARTIFACT=0." >&2
  cp "$SCRATCH/out.md" "$OUT.suspect" 2>/dev/null
  exit 6
fi

if [ -s "$SCRATCH/out.md" ]; then
  cp "$SCRATCH/out.md" "$OUT"
  echo "codex-dispatch: artifact written ($(wc -c < "$OUT" | tr -d ' ') bytes, model=$MODEL, effort=$EFFORT) -> $OUT" >&2
  exit "$rc"
fi

echo "codex-dispatch: DEAD LANE — exit $rc but NO artifact at $OUT." >&2
if grep -qi 'is not supported when using Codex' "$OUT.log" 2>/dev/null; then
  echo "  CAUSE: the CLI rejected model $MODEL (dispatch CLI ${CLI_VER:-?}, roster client ${ROSTER_VER:-?})." >&2
  echo "  This is a stale CLI, not quota and not the account. Upgrade, then re-dispatch once:" >&2
  echo "    $(dirname "$NODE")/npm i -g @openai/codex@latest" >&2
  exit 7
fi
echo "  Grade it before re-dispatching — the lane log is preserved at $OUT.log:" >&2
echo "    grep -ciE 'hit your usage limit|try again at' $OUT.log   # BLOCKED-ON-QUOTA, do NOT retry" >&2
echo "  The lane may also have produced work in its transcript:" >&2
echo "    ls -t ~/.codex-lean/sessions/**/rollout-*.jsonl | head -1" >&2
exit 5
