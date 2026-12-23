# keel hooks — the one owner of every generic hook

A hook here is the running copy, not a seed. A machine wires it by **symlink** from
`~/.claude/hooks/<name>` to this directory, and `~/.claude/settings.json` calls the
`~/.claude/hooks/` path. An edit here is live on the next tool call that fires it.
One owner per file: never keep a second copy of a hook that lives here.

## What lives here, what stays on the machine

- **Here:** a hook that reads the same on a stranger's machine. It may write its own log
  under `~/.claude/analytics/`, call a sibling by `~/.claude/hooks/<name>` or its own
  directory, and call a keel script by `~/.claude/scripts/<name>`.
- **On the machine only:** a hook that names a repo, tracker prefix, customer, machine path
  or operator ruling, or that cites a private evidence file. This repo is public and
  marker-free (`AGENTS.md`), and `.githooks/pre-commit` blocks most such text. A hook that
  needs one private rule stays private whole; it is never split into a public copy plus
  a private delta.
- A machine-only hook may import a keel hook's module from `~/.claude/hooks/` (the link
  makes it a sibling), never the other way round.

`tooling/sandbox/install-resource-hooks.py` treats a hook that already links to its keel
source as current, so re-running it never turns a link back into a copy.

Hooks are still **not** auto-wired by `tooling/wire-skills.sh`: a hook can block every tool
call on the machine, so wiring one is a deliberate act (read it, link it, register it in
`settings.json`, run `~/.claude/scripts/replay-hook.sh syntax`).

`session-start.sh`, `session-end.sh`, `heartbeat-reaper.sh` and `serialize-heavy-ops.sh`
are starter hooks for a new machine; nothing here requires them.

## One process for the Bash guards

`bash-guards.py` runs every PreToolUse(Bash) guard from one process and gives the merged answer. It owns no
rule: each guard file stays the owner of its own. The machine-only table `~/.claude/hooks/bash-guards.json`
names the guards and, for each, a shortcut that is pinned to the guard's exact text. After editing a guard,
run `bash-guards.py --stale`: a listed guard still runs in full, but as a slow separate process until its
shortcut is re-checked and re-pinned.
The registration names every guard (`--expect a.sh,b.py`), and a table that lacks one is refused. A parse error
in `bash-guards.py`, or a broken table, denies every Bash call on the machine: edit it in a worktree and run
`test_bash_guards.py` before it reaches the linked clone.

It also carries the stuck-`ps` warning. When `work_state.py guard` finds a `ps` that survives SIGKILL (a macOS
kernel hang that has come before a crash), it raises `~/.claude/run/ps-stuck`; every session's next Bash call then
says, once, to commit and push now. The next `ps` that answers clears the flag, and so does a restart.

## One process for the other hooks of an event

`hook-chain.py a.py=30 ../scripts/b.py=10` runs several Python hooks of one event (Stop, SessionEnd,
UserPromptSubmit, ...) in one process and answers as one hook. The registration is the whole list, with each
hook's seconds; there is no table. Register it even for a single Python hook: the shell shim it replaces cost
four to eight processes per run. A hook that crashes or times out is named in a systemMessage and the others
still answer; so is one that answers in the wrong shape or tries to end the process. After `--within` seconds (220 by
default, keep it under the registration's timeout) the hooks still waiting are skipped and named. A block carries every
other hook's context inside its reason. It refuses to join several PreToolUse or PermissionRequest hooks: permission
decisions are `bash-guards.py`'s job, or one registration per hook.

Python exits 2 when a script file is missing, and 2 means "block" to the runtime. So a registration tests for the
file first: `[ -f ~/.claude/hooks/hook-chain.py ] || exit 0; exec python3 -I ~/.claude/hooks/hook-chain.py ...`.

## Before changing a hook

A hook can block a tool call. Replay it against the **actual transcripts** that motivated
it — it must fire at the real friction point, stay silent on a healthy session, and emit a
bounded number of times over a long incident. A dry-run against fixtures you invented
proves only that the hook matches your model of the bug. See
`.claude/skills/improve-harness/GOTCHAS.md`. `hook-syntax-sentinel.py` reports a hook that
stops parsing in the same turn, including one reached through a symlink.
