#!/usr/bin/env python3
"""SubagentStart/Stop acceptance telemetry. SHADOW ONLY: never emits a block.

Start records HEADs keyed by parent session + agent id. Stop accepts explicit
Role: implementation / Class: implementation in the lane's first user message,
or agent_type=implementation. Research/unclassified lanes are observational.
Unknown event/transcript shapes are logged as unproven, never inferred as success.
"""
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

_HERE = Path(__file__).resolve().parent


def _load_guard():
    """This hook's own copy of lane_commit_guard, so giving it a cheaper `git` touches no other hook."""
    # It lives beside the machine's scripts or in keel's bin/ (this file's clone).
    for folder in (_HERE.parent / "scripts", _HERE.parent.parent / "bin", Path.home() / ".claude" / "scripts"):
        path = folder / "lane_commit_guard.py"
        if path.exists():
            spec = importlib.util.spec_from_file_location("lane_acceptance_guard", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
    raise ImportError("lane_commit_guard.py not found")


guard = _load_guard()
_run_git = guard.git


class ListedGit:
    """`guard.git` for one snapshot or verdict, answering from the worktree list where it can.

    `git worktree list --porcelain` already names every worktree's HEAD. Asking each worktree again
    started 447 `git rev-parse HEAD` in one minute for a single lane (2026-12-23).
    """

    def __init__(self):
        self.heads = {}

    def __call__(self, cwd, *args):
        path = os.path.realpath(cwd)
        if args == ("rev-parse", "HEAD") and path in self.heads:
            return self.heads[path]
        if args == ("rev-parse", "--show-toplevel") and path in self.heads:
            return path
        out = _run_git(cwd, *args)
        if args[:2] == ("worktree", "list"):
            self.heads = listed_heads(out)
        return out


def git_dir(path):
    """The git directory `path`/.git is or names, or None."""
    link = os.path.join(path, ".git")
    if os.path.isdir(link):
        return os.path.realpath(link)
    try:
        text = Path(link).read_text()
    except (OSError, ValueError):
        return None
    if not text.startswith("gitdir: "):
        return None
    return os.path.realpath(os.path.join(path, text[len("gitdir: "):].rstrip("\n")))


def answers_for(path, common, main):
    """Whether git run in `path` reads this repository's record of that same worktree."""
    own = git_dir(path)
    if own is None or own == common:
        return own is not None and path == main
    try:
        back = Path(own, "gitdir").read_text().rstrip("\n")
    except (OSError, ValueError):
        return False
    return (os.path.dirname(own) == os.path.join(common, "worktrees")
            and os.path.realpath(os.path.join(own, back)) == os.path.join(path, ".git"))


def listed_heads(listing):
    """{worktree: HEAD} for worktrees git would answer for at that path; the rest are asked directly."""
    heads, common = {}, None
    for entry in listing.split("\0\0"):
        fields = dict(line.partition(" ")[::2] for line in entry.strip("\0").split("\0"))
        path, head = os.path.realpath(fields.get("worktree") or os.sep), fields.get("HEAD", "")
        if common is None:  # Git lists the main worktree first; a bare repository is its own git directory.
            common, main = git_dir(path) or path, path
        # A folder whose .git is gone or repointed answers for another repository; an unborn HEAD is all zeros.
        if head.strip("0") and answers_for(path, common, main):
            heads[path] = head
    return heads


def snapshot(cwd):
    guard.git = ListedGit()
    return guard.snapshot(cwd)


def evidence(before, cwd, actual_cwd=None):
    guard.git = ListedGit()
    return guard.evidence(before, cwd, actual_cwd)


IMPLEMENTATION = re.compile(r"^\s*(?:Role|Class):\s*implementation\b", re.I | re.M)


def transcript(path):
    records = []
    if not path:
        return records
    with open(path) as stream:
        for line in stream:
            try:
                value = json.loads(line)
            except ValueError:
                continue
            if isinstance(value, dict):
                records.append(value)
    return records


def user_text(record):
    message = record.get("message") or {}
    content = message.get("content", "") if isinstance(message, dict) else ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(block.get("text", "") for block in content
                         if isinstance(block, dict) and block.get("type") == "text")
    return ""


def evaluate(event, before, records):
    first_user = next((r for r in records if r.get("type") == "user"), {})
    implementation = (event.get("agent_type") == "implementation"
                      or bool(IMPLEMENTATION.search(user_text(first_user))))
    final = next((r for r in reversed(records) if r.get("type") == "result"), {})
    reasons = ["is_error"] if final.get("is_error") is True else []
    result = {}
    if implementation:
        if before is None:
            return {"would_block": reasons, "unproven": "missing_start", "class": "implementation"}
        actual = next((r["cwd"] for r in reversed(records) if isinstance(r.get("cwd"), str)), None)
        result = evidence(before, event["cwd"], actual)
        if not result["committed"]:
            reasons.append("zero_commit")
    return {**result, "class": "implementation" if implementation else "other",
            "would_block": reasons}


def main():
    try:
        event = json.load(sys.stdin)
        if not isinstance(event, dict) or event.get("hook_event_name") not in ("SubagentStart", "SubagentStop"):
            return 0
        if not event.get("agent_id") or not event.get("session_id"):
            return 0
        base = Path(os.environ.get("LANE_ACCEPTANCE_HOME", Path.home() / ".claude"))
        state = base / "state" / "lane-acceptance"
        state.mkdir(parents=True, exist_ok=True)
        key = hashlib.sha256((event["session_id"] + ":" + event["agent_id"]).encode()).hexdigest()
        path = state / (key + ".json")
        if event["hook_event_name"] == "SubagentStart":
            path.write_text(json.dumps(snapshot(event["cwd"])))
            return 0
        before = json.loads(path.read_text()) if path.exists() else None
        result = evaluate(event, before, transcript(event.get("agent_transcript_path")))
        row = {"ts": datetime.now(timezone.utc).isoformat(), "mode": "shadow",
               "session_id": event["session_id"], "agent_id": event["agent_id"], **result}
        log = base / "analytics" / "lane-acceptance.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a") as stream:
            stream.write(json.dumps(row) + "\n")
        path.unlink(missing_ok=True)
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
        print("lane-acceptance-shadow: unproven: %s" % exc, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
