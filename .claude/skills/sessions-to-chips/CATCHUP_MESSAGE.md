# Catch-up message (Resume / mine: a manager takes its program back after an account switch)

ONE message per manager, sent by its full `local_<uuid>` session id after every sweep has landed
(SKILL.md Mode 2 steps 3 and 5): the app pauses sends after about 10 session messages since the human
last typed, so a second message for the same manager is a budget breach. The one exception is ONE
absorption addendum, only to hand the manager a program found later in the same round (a candidate
routed `absorb`). Rename the manager to `{{TITLE}}` BEFORE sending, so the first line is true when
it reads it. Fill `{{TITLE}}` (the manager's title after the rename), `{{DATE}}`, `{{SLUG}}`,
`{{HANDOFF_PATHS}}` (every handoff and `-children` file for this manager, each as a full absolute
path with its timestamp prefix: a shortened name made a manager find nothing and file 0 cards for
11 children, 2026-11-24), `{{DISPATCHER_ID}}` (the dispatcher's full `local_<uuid>`; a short id
bounces),
`{{FROM}}`/`{{TO}}` (the dates the program ran on the other account), `{{SWEEPS}}` (that manager's
rows from the child ledger, decisions sweep and worktree sweep, numbered, with the one-line fix
each) and `{{EXTRA}}` (cross-program conflicts, scope splits, one owner for a shared deliverable).
A cross-cutting founder ruling is never put in the message: append it to the rulings ledger (the
machine's overlay `rulings-ledger.md`) before sending, and every manager's role load prints it. The
message carries program facts only; the rules come from `/manager-role <slug>` (`references/role.md`).
Leave no `{{` in the sent text. If a send is refused, write the filled text to
`relay/<date>-pending-sends.md` at once, with the full session id and its cwd.

```text
Your title is now `{{TITLE}}`; no other manager holds it.
CATCH-UP ({{DATE}}): your program ran on another Claude account from {{FROM}} to {{TO}}; that account is now capped, so you take it back here. Your own context stops at {{FROM}} and is STALE.
0. Run `/manager-role {{SLUG}}` first and do its wake steps; it prints your role, the rulings in force and the changes since you last loaded them. This message adds program facts only.
1. Read FIRST (absolute paths, exact filenames): {{HANDOFF_PATHS}} (and the story map they name). They override your checkpoint wherever they differ; do not redo items marked done or superseded. Items marked "claimed" are unverified.
2. CLEAN UP FIRST, before any new work (HYGIENE.md "Backlog first", standing authority): every session in your family idle ≥1 day (leftovers of previous iterations: merged, closed, open or no PR) is archived, folded, or kept with a named reason and its gate in your state file; `review` rows are mandatory; also check list_sessions for old sessions you started that the script missed. Start no new child while finished ≥1-day-old sessions remain open.
3. Re-verify before acting: `git fetch origin`, each listed PR's last recorded event in your state file (Auto-fix `<ci-monitor-event>`, `pr-merge` result or a child's completion note; none recorded means `claimed`, so ask its owner and bind the PR with Auto-fix, never `gh`), branch HEADs of the worktrees it names.
4. The other account's children have stopped and they ARE your program's work, even though they are not in your family here. To continue one, start a new child whose prompt opens with a WORKTREE NOTE to `cd` into that child's existing worktree and continue from its branch. A continuation, never a replay. A worktree that belongs to a RUNNING child is pushed by that child at its next checkpoint, never by a second writer. Unpushed work first: `git status --porcelain`, then one branch push of your own branches. This turn was started by another session's message, so the app refuses `start_session` in it: file each child as a card (`own_initiative`) and say "type go here to start N cards"; never hide session-sized work in a background lane to dodge the refusal. This is mandatory and counted: for EVERY in-progress or blocked row in your `-children` files, file a card (WORKTREE NOTE: cd <worktree>, continue <branch> from <HEAD>); a founder-blocked row is asked here; a DONE row is recorded and closed.
5. Gaps the sweeps found for you (fix each in your state file or the named place; reply with fixed N of M): {{SWEEPS}}
6. Reconcile your Linear map to real state in one pass: every gap row and every in-flight lane is a child ticket with its true state and owner, then post the `State as of <ISO time>` map comment and refresh your state file and page (role wake steps 5-8). Include the comment URL in your one-line reply.
7. {{EXTRA}}
Reply with ONE line to {{DISPATCHER_ID}} (and print it in your own chat too): your end state, archived N (before → after), live children X, in-progress N, cards filed N, closed N, each kept ≥1-day session with its reason, fixed N of M, and how many founder decisions you hold. Ask the founder those decisions here in your own session and record the answers in your state file; the dispatcher does not collect them.
```

A manager the dispatcher started fresh in this mode gets the Mode 1 prompt instead, with the
handoff path under START HERE and the same points 2 and 4 under STATE.

**Fold notice (an absorbed manager).** When program A absorbed B and `[Manager] B` is still live,
B gets this instead of the catch-up, and A gets a takeover note naming B's live children by session
id and its first step, `work_state.py absorb --program A --from B` when the plan carries a repair line
(`repairs`) for B, then `work_state.py bind --program B` for each child. B's note: "[Manager] B was absorbed into A on <date> (handover: <path>). Start no further child. Let each
live child reach its next checkpoint (push once, record the PR), send A `Taking over from B: ...`
(≤900 chars), then run hygiene and report before → after; archive yourself only after A
acknowledges, because archiving a parent cascades to a working child."

**Repairs and owed missions.** A message's `repairs` lists programs folded into its target with no
fold record; relay each line verbatim (`work_state.py absorb --program <owner> --from <slug>`). A
`no-manager-here` message with `missions` names a program that owes open folded missions and has
no live manager: its kit names each mission and both exits, driving it (`bind --program <mission>`
plus a carrier) or `work_state.py mission-close --mission <mission> --reason "<evidence>"`.
