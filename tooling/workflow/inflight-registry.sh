#!/usr/bin/env bash
# tooling/workflow/inflight-registry.sh
#
# Builds the IN-FLIGHT WORK REGISTRY: a single machine-joined view of every
# worktree, branch, open PR, the issue each maps to, and how stale each base
# is. Two modes:
#
#   --hook   Emit SessionStart JSON ({hookSpecificOutput.additionalContext})
#            so the registry is injected into every new session's context.
#   (none)   Print the registry as plain markdown to stdout (human / on-demand).
#
# WHY THIS EXISTS: parallel agent sessions kept doing double work — rebuilding
# code that already lived on a branch, branching off stale bases, opening a
# 2nd/3rd branch per issue — because no session could see what the others held.
# The raw data always existed (git worktrees + gh PRs); it was just never joined
# and shown at session start. This is that join.
#
# CONFIG (env, all optional):
#   ISSUE_KEY_RE   Regex (grep -E, case-insensitive) matching your tracker's
#                  issue keys so each branch can be joined to its ticket.
#                  Default: '[A-Z]+-[0-9]+' (matches JIRA/Linear-style keys like
#                  ACME-123). Set to '' to disable the Issue column entirely.
#   DEFAULT_BRANCH The trunk to measure staleness against. Default: 'main'.
#   REGISTRY_MAX_AGE_DAYS  Fold a worktree into the summary line when its branch
#                  tip is older than this AND it has no open PR and no issue key.
#                  Default: 14. Set 0 to disable age folding.
#   REGISTRY_MAX_ROWS      Hard backstop on printed worktree rows. Default: 40.
#
# THE CAP IS NOT OPTIONAL, AND IT LIVES HERE ON PURPOSE. In --hook mode this
# output is injected into the fixed preamble of EVERY session in the repo, so it
# is re-read on every turn for the life of that session. Measured 2026-08-06 on
# a real machine: 241 registered worktrees produced a 23,359-byte table (~5,840
# tokens/turn) — the single largest preamble item, and larger than the repo's
# whole instructions file. It had never been measured because it is not a file
# anyone audits; it is generated at session start.
#
# The cap is enforced in the script rather than by "keeping the registry tidy",
# because a registry left to human discipline regrows silently and the cost is
# invisible until someone thinks to execute the hook and pipe it to `wc -c`.
# Rows are never dropped silently — the summary line always states how many were
# folded and how to see them (a silent cap reads exactly like a short registry).
#
# Anything with an open PR or an issue key is ALWAYS kept regardless of age: the
# table exists to stop a second branch being opened for work already in flight,
# and a long-running branch is precisely the one that costs the most to duplicate.
#
# Contract: fail-open. Never block a session. Never exit non-zero in --hook mode.

set +e

MODE="${1:-print}"
ISSUE_KEY_RE="${ISSUE_KEY_RE-[A-Z]+-[0-9]+}"
DEFAULT_BRANCH="${DEFAULT_BRANCH:-main}"
REGISTRY_MAX_AGE_DAYS="${REGISTRY_MAX_AGE_DAYS:-14}"
REGISTRY_MAX_ROWS="${REGISTRY_MAX_ROWS:-40}"

REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null)"
# In a linked worktree, point at the main checkout so the view is repo-global.
COMMON_DIR="$(git rev-parse --git-common-dir 2>/dev/null)"
if [ -z "$REPO_ROOT" ]; then
  [ "$MODE" = "--hook" ] || echo "not a git repo"
  exit 0
fi

# Resolve the main worktree root (the one whose .git is a dir, not a file).
MAIN_ROOT="$REPO_ROOT"
case "$COMMON_DIR" in
  /*) MAIN_ROOT="$(dirname "$COMMON_DIR")" ;;
esac
cd "$MAIN_ROOT" 2>/dev/null || cd "$REPO_ROOT" 2>/dev/null || exit 0

# ---- open PRs (best-effort; gh may be absent / unauthenticated) -------------
PR_TSV=""
if command -v gh >/dev/null 2>&1; then
  PR_TSV="$(gh pr list --state open --limit 200 --json number,headRefName,title \
            --jq '.[] | "\(.headRefName)\t\(.number)\t\(.title)"' 2>/dev/null)"
fi

# ---- join worktrees, refs, issue keys and PRs in ONE pass -------------------
# No process may start per row. The per-row version started about 3,900 processes (15 s) for 253
# worktrees at every session start, resume and compaction (measured 2026-12-23).
WORKTREES="$(git worktree list --porcelain 2>/dev/null)"
WT_REFS=()
NAMES=""
while IFS= read -r line; do
  case "$line" in
    branch\ *) WT_REFS+=("${line#branch }"); NAMES="${NAMES}${line#branch refs/heads/}
" ;;
  esac
done <<EOF
$WORKTREES
EOF
while IFS=$'\t' read -r br _; do
  [ -n "$br" ] && NAMES="${NAMES}${br}
"
done <<EOF
$PR_TSV
EOF

# Tip time and behind-count vs the trunk per branch (no fetch: uses the last-known ref). Without the
# trunk ref, or on a git older than 2.41, the count is unknown and prints as "?".
REFS=""
if [ "${#WT_REFS[@]}" -gt 0 ]; then
  REFS="$(git for-each-ref --format="%(refname)%09%(committerdate:unix)%09%(ahead-behind:origin/$DEFAULT_BRANCH)" "${WT_REFS[@]}" 2>/dev/null)" ||
    REFS="$(git for-each-ref --format='%(refname)%09%(committerdate:unix)' "${WT_REFS[@]}" 2>/dev/null)"
fi
KEYS=""
[ -n "$ISSUE_KEY_RE" ] && KEYS="$(printf '%s' "$NAMES" | grep -noiE "$ISSUE_KEY_RE")"

# Each candidate row is prefixed with its branch-tip epoch so the set can be
# ordered newest-first before the cap is applied. The prefix is stripped on emit.
NOW_EPOCH="$(date +%s 2>/dev/null || echo 0)"
AGE_CUTOFF=0
[ "$REGISTRY_MAX_AGE_DAYS" -gt 0 ] 2>/dev/null && AGE_CUTOFF=$(( NOW_EPOCH - REGISTRY_MAX_AGE_DAYS * 86400 ))

CANDIDATES=""
ORPHAN_PR_ROWS=""
FOLDED_AGE=0
while IFS= read -r line; do
  case "$line" in
    C*) CANDIDATES="${CANDIDATES}${line#C}
" ;;
    O*) ORPHAN_PR_ROWS="${ORPHAN_PR_ROWS}${line#O}
" ;;
    F)  FOLDED_AGE=$(( FOLDED_AGE + 1 )) ;;
  esac
done < <(
  printf '%s\n' @refs "$REFS" @keys "$KEYS" @names "$NAMES" @prs "$PR_TSV" @worktrees "$WORKTREES" |
  awk -F'\t' -v cutoff="$AGE_CUTOFF" '
    /^@(refs|keys|names|prs|worktrees)$/ { part = $0; n = 0; next }
    $0 == "" { next }
    part == "@refs" { tip[$1] = $2; split($3, ab, " "); behind[$1] = ab[2]; next }
    part == "@keys" { i = index($0, ":"); k = substr($0, 1, i - 1); if (!(k in key)) key[k] = toupper(substr($0, i + 1)); next }
    part == "@names" { n++; if (n in key) issue[$0] = key[n]; next }
    part == "@prs" { if ($1 == "") next; if (!($1 in pr)) pr[$1] = "#" $2; order[++prs] = $0; next }
    /^worktree / { path = substr($0, 10); sub(/.*\//, "", path); next }
    /^detached/ { print "C0\t| — | _(detached)_ | — | — | " path " |"; next }
    /^branch / {
      ref = substr($0, 8); br = ref; sub(/^refs\/heads\//, "", br); held[br] = 1
      iid = (br in issue) ? issue[br] : "—"; num = (br in pr) ? pr[br] : "—"
      b = (behind[ref] == "") ? "?" : behind[ref]; t = tip[ref] + 0
      # Keep unconditionally when the branch is joined to real in-flight
      # work — an open PR or an issue key. Age only folds the unjoined.
      if (num == "—" && iid == "—" && cutoff > 0 && t < cutoff) print "F"
      else print "C" t "\t| " iid " | `" br "` | " num " | " b " | " path " |"
    }
    END {  # open PRs that are NOT checked out in any worktree
      for (i = 1; i <= prs; i++) {
        split(order[i], f, "\t")
        if (!(f[1] in held)) print "O| " ((f[1] in issue) ? issue[f[1]] : "—") " | `" f[1] "` | #" f[2] " | " f[3] " |"
      }
    }'
)

CANDIDATE_N="$(printf '%s' "$CANDIDATES" | grep -c . )"
WT_ROWS="$(printf '%s' "$CANDIDATES" | sort -t'	' -k1,1nr | head -n "$REGISTRY_MAX_ROWS" | cut -f2-)"
[ -n "$WT_ROWS" ] && WT_ROWS="${WT_ROWS}
"
FOLDED_CAP=$(( CANDIDATE_N > REGISTRY_MAX_ROWS ? CANDIDATE_N - REGISTRY_MAX_ROWS : 0 ))
FOLDED_TOTAL=$(( FOLDED_AGE + FOLDED_CAP ))

# NO SILENT CAPS. A truncated table and a genuinely short one look identical, so
# say what was withheld and how to see it — otherwise a session reads "nothing
# else is in flight" off a table that simply stopped printing.
FOLD_NOTE=""
if [ "$FOLDED_TOTAL" -gt 0 ]; then
  FOLD_NOTE="_+ ${FOLDED_TOTAL} more worktree(s) not shown: ${FOLDED_AGE} idle >${REGISTRY_MAX_AGE_DAYS}d with no PR and no issue key, ${FOLDED_CAP} beyond the ${REGISTRY_MAX_ROWS}-row cap. Full list: \`tooling/workflow/inflight-registry.sh\` (no --hook), or raise \`REGISTRY_MAX_ROWS\`. A high count here means the registry needs reaping, not a bigger cap._
"
fi

LOCAL_N="$(git branch 2>/dev/null | wc -l | tr -d ' ')"
REMOTE_N="$(git branch -r 2>/dev/null | grep -vc HEAD)"
WT_N="$(git worktree list 2>/dev/null | wc -l | tr -d ' ')"

read -r -d '' BODY <<EOF
## 🗂️ In-flight work registry (repo-global)

Counts: ${WT_N} worktrees · ${LOCAL_N} local / ${REMOTE_N} remote branches. \
Behind = commits on \`origin/${DEFAULT_BRANCH}\` missing from that branch (staleness of its base; from last fetch).

### Worktrees → branch → issue → PR
| Issue | Branch | PR | Behind | Worktree |
|-------|--------|----|-------:|----------|
${WT_ROWS}${FOLD_NOTE}
### Open PRs not in a worktree
| Issue | Branch | PR | Title |
|-------|--------|----|-------|
${ORPHAN_PR_ROWS}
**Before starting work:** (1) find your issue ID above — if a branch/worktree already exists for it, **continue that one, do not open a new branch**. (2) New branches: \`git fetch origin\` then base off fresh \`origin/${DEFAULT_BRANCH}\` (a high "Behind" means a stale base — the #1 divergence cause). (3) Name branches so the issue key appears (e.g. \`feat/ACME-123-slug\`) so this join works. (4) Run \`git fetch origin --prune\` if counts look stale.
EOF

if [ "$MODE" = "--hook" ]; then
  if command -v jq >/dev/null 2>&1; then
    jq -nc --arg ctx "$BODY" \
      '{hookSpecificOutput:{hookEventName:"SessionStart",additionalContext:$ctx}}' 2>/dev/null
  fi
  exit 0
fi

printf '%s\n' "$BODY"
exit 0
