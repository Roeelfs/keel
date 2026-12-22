#!/usr/bin/env python3
"""PreToolUse(Agent|Task|Workflow): log native lane dispatches. Never blocks.

Lanes are Claude native only (founder ruling 2026-12-22), so native dispatch needs no reason.
Each dispatch appends one row to ~/.claude/analytics/codex-first-gate.jsonl, which
tooling/harness/codex_share.py counts. The file keeps its historical name and log path so the
existing registration and log keep working. Any error exits 0 with no output.
"""
import datetime
import json
import os
import re
import sys

HOME = os.path.expanduser("~")
LOG = os.path.join(HOME, ".claude/analytics/codex-first-gate.jsonl")
LOG_MAX_BYTES = 2 * 1024 * 1024
SCRIPT_MAX_BYTES = 512 * 1024
WF_AGENT_RE = re.compile(r"\bagent\s*\(")


def workflow_script(ti):
    script = ti.get("script")
    if isinstance(script, str):
        return script
    path = ti.get("scriptPath")
    if isinstance(path, str) and path:
        with open(os.path.expanduser(path), encoding="utf-8", errors="replace") as fh:
            return fh.read(SCRIPT_MAX_BYTES)
    return ""


def dispatch_detail(d):
    """The log fields for a native lane dispatch, or None when the call is not one."""
    tool, ti = d.get("tool_name"), d.get("tool_input")
    if not isinstance(ti, dict):
        return None
    if tool in ("Agent", "Task") and isinstance(ti.get("prompt"), str):
        return {"surface": "agent", "model": ti.get("model") or "inherit",
                "subagent_type": ti.get("subagent_type")}
    if tool == "Workflow" and WF_AGENT_RE.search(workflow_script(ti)):
        return {"surface": "workflow", "script": os.path.basename(str(ti.get("scriptPath") or "inline"))}
    return None


def log(d, detail):
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    if os.path.exists(LOG) and os.path.getsize(LOG) > LOG_MAX_BYTES:
        os.replace(LOG, LOG + ".1")
    row = dict(detail, dispatch_runtime="native", verdict="allow",
               ts=datetime.datetime.now(datetime.timezone.utc).isoformat(),
               session_id=d.get("session_id"), synthetic=not d.get("transcript_path"))
    with open(LOG, "a") as fh:
        fh.write(json.dumps(row) + "\n")


def main():
    try:
        d = json.load(sys.stdin)
        detail = dispatch_detail(d)
        if detail:
            log(d, detail)
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
