#!/usr/bin/env python3
"""PreToolUse(Bash): every Bash guard of this machine, run from ONE process.

WHY: each registered hook is its own process tree. Measured on a 12-core machine at 2 Bash calls/s, the
guards cost about 1.9 CPU-seconds and 150 processes per call, a third of the machine. Almost all of it is
starting shells and interpreters, not deciding anything.

WHAT IT DOES NOT DO: own a rule. Each guard file stays the only owner of its rule. The table
`~/.claude/hooks/bash-guards.json` (machine-only, it names private guards) lists them in order:

  name      the hook file `_run.sh` would run; also the name logged to analytics/hook-runs.jsonl
  module    a Python guard to run in this process instead of `name` (`args`: its argv)
  skip_env  {"VAR": "1"}: the escape hatch the guard's shell shim checks before its module
  only_if   a regex over the command (`cwd_if`: over /cwd/); no match means the guard has nothing to say
  pins      {file: sha256}: the exact guard text `module`/`skip_env`/`only_if`/`cwd_if` were derived from
  timeout   seconds, as a hook registration has
  fail      "closed": a crash or a bad exit denies the call (the resource guard's launcher contract)

PINS ARE THE SAFETY RULE. A shortcut holds only while every pinned file still has its pinned hash. Edit a
guard and it runs the old way, `bash _run.sh <name>`, until the shortcut is re-checked and re-pinned
(`bash-guards.py --stale` lists them). A stale pin costs speed, never coverage.

FAILURE: one guard's crash or timeout is that guard's alone, with the outcome it had as a separate hook. A
failure of this file or its table exits non-zero, which the registered launcher turns into a deny.
"""
import hashlib
import io
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from importlib.machinery import SourceFileLoader

HOOKS = os.path.expanduser("~/.claude/hooks")
TABLE = os.path.join(HOOKS, "bash-guards.json")
RUN_LOG = os.path.expanduser("~/.claude/analytics/hook-runs.jsonl")
SHELL_TIMEOUT = 540   # inside the registration's 600
MODULE_TIMEOUT = 60   # modules run one after another, so each needs a share of the 600
CLOSED = "resource guard unavailable: launcher failed"


class GuardTimeout(BaseException):
    """BaseException: a guard's own `except Exception` must not swallow its deadline."""


def on_alarm(_signal, _frame):
    raise GuardTimeout


def pins_hold(guard):
    for name, pin in guard.get("pins", {}).items():
        try:
            with open(os.path.join(HOOKS, os.path.expanduser(name)), "rb") as fh:
                if hashlib.sha256(fh.read()).hexdigest() != pin:
                    return False
        except OSError:
            return False
    return True


def silent(guard, command, cwd):
    """True when the pinned guard text cannot produce output for this call."""
    if any(os.environ.get(k) == v for k, v in guard.get("skip_env", {}).items()):
        return True
    if "only_if" in guard and isinstance(command, str) and not re.search(guard["only_if"], command):
        return True
    return "cwd_if" in guard and isinstance(cwd, str) and not re.search(guard["cwd_if"], "/%s/" % cwd)


def start_shell(name, raw):
    stdin, out, err = (tempfile.TemporaryFile() for _ in range(3))
    stdin.write(raw)
    stdin.seek(0)
    proc = subprocess.Popen(["bash", os.path.join(HOOKS, "_run.sh"), name], stdin=stdin, stdout=out,
                            stderr=err, process_group=0)
    return proc, out, err


def finish_shell(job, deadline):
    """(rc, stdout, stderr); rc None on timeout."""
    proc, out, err = job
    try:
        rc = proc.wait(max(0.1, deadline - time.monotonic()))
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
        rc = None
    texts = []
    for fh in (out, err):
        fh.seek(0)
        texts.append(fh.read().decode("utf-8", "replace"))
    return rc, *texts


def run_module(guard, raw):
    """Run a Python guard as `python3 <file> <args>` would, inside this process."""
    path = os.path.join(HOOKS, guard["module"])
    saved = sys.stdin, sys.stdout, sys.stderr, sys.argv, sys.path[:]
    sys.stdin = io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8", errors="surrogateescape")
    sys.stdout, sys.stderr = io.StringIO(), io.StringIO()
    sys.argv = [path, *guard.get("args", [])]
    sys.path.insert(0, os.path.dirname(os.path.realpath(path)))
    out, err = sys.stdout, sys.stderr
    signal.setitimer(signal.ITIMER_REAL, guard.get("timeout", MODULE_TIMEOUT))
    try:
        code = SourceFileLoader("__main__", path).get_code("__main__")
        exec(code, {"__name__": "__main__", "__file__": path, "__builtins__": __builtins__})
        rc = 0
    except GuardTimeout:
        rc = None
    except SystemExit as stop:
        rc = stop.code if isinstance(stop.code, int) else 0 if stop.code is None else 1
    except BaseException as error:
        rc = 1
        err.write("%s: %s" % (type(error).__name__, error))
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        sys.stdin, sys.stdout, sys.stderr, sys.argv, sys.path[:] = saved
    return rc, out.getvalue(), err.getvalue()


def answer(guard, rc, out, err):
    """One guard's result as the hook JSON it means, by the PreToolUse exit-code contract."""
    if rc not in (0, 2, None) and guard.get("fail") == "closed":
        rc, err = 2, (err + "\n" + CLOSED).strip()
    if rc == 2:
        return {"hookSpecificOutput": {"permissionDecision": "deny",
                                       "permissionDecisionReason": err.strip() or "No stderr output"}}
    if rc != 0:
        why = "timed out" if rc is None else "exit %s: %s" % (rc, err.strip()[:200])
        return {"systemMessage": "[hook] %s did not finish (%s); its checks did not run." % (guard["name"], why)}
    try:
        value = json.loads(out)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def merge(answers):
    """What the separate hooks said, as one answer: deny beats ask beats allow; every message is kept."""
    said = [a.get("hookSpecificOutput") or {} for a in answers]
    result, specific = {}, {}
    for decision in ("deny", "ask", "allow"):
        chosen = [s for s in said if s.get("permissionDecision") == decision]
        if chosen:
            specific["permissionDecision"] = decision
            reasons = [s["permissionDecisionReason"] for s in chosen if s.get("permissionDecisionReason")]
            if reasons:
                specific["permissionDecisionReason"] = "\n\n".join(reasons)
            break
    rewrites = [s["updatedInput"] for s in said if "updatedInput" in s]
    if rewrites and specific.get("permissionDecision") != "deny":
        specific["updatedInput"] = rewrites[-1]
    contexts = [s["additionalContext"] for s in said if s.get("additionalContext")]
    if contexts:
        specific["additionalContext"] = "\n\n".join(contexts)
    messages = [a["systemMessage"] for a in answers if a.get("systemMessage")]
    if messages:
        result["systemMessage"] = "\n\n".join(messages)
    if specific:
        result["hookSpecificOutput"] = {"hookEventName": "PreToolUse", **specific}
    return result


def rewritten(guard, result):
    return (answer(guard, *result).get("hookSpecificOutput") or {}).get("updatedInput")


def chain_rewrites(guards, results, event):
    """Two guards rewrote one call. As separate hooks the one that finished last won and the other's fix was
    lost; here the later module guard judges the earlier guard's rewrite, so the answer carries both."""
    current = None
    for i in sorted(results):
        new = rewritten(guards[i], results[i])
        if new and current and "module" in guards[i]:
            results[i] = run_module(guards[i], json.dumps({**event, "tool_input": current}).encode())
            new = rewritten(guards[i], results[i])
        current = new or current


def log_runs(names):
    now = int(time.time())
    try:
        with open(RUN_LOG, "a") as fh:
            fh.write("".join('{"ts":%d,"hook":"%s"}\n' % (now, name) for name in names))
    except OSError:
        pass


def main():
    with open(TABLE, encoding="utf-8") as fh:
        guards = json.load(fh)["guards"]
    if sys.argv[1:] == ["--stale"]:
        stale = [g["name"] for g in guards if not pins_hold(g)]
        print("\n".join(stale) or "all pins current")
        return 1 if stale else 0
    raw = sys.stdin.buffer.read()
    try:
        event = json.loads(raw)
        command, cwd = event["tool_input"]["command"], event.get("cwd")
    except (ValueError, TypeError, KeyError):
        event = command = cwd = None  # not a shape a shortcut was derived for: every guard judges it itself
    signal.signal(signal.SIGALRM, on_alarm)
    begun = time.monotonic()
    shells, modules, ran_here = {}, [], []
    for i, guard in enumerate(guards):
        if not pins_hold(guard):
            shells[i] = start_shell(guard["name"], raw)
        elif silent(guard, command, cwd):
            ran_here.append(guard["name"])
        elif "module" in guard:
            modules.append(i)
            ran_here.append(guard["name"])
        else:
            shells[i] = start_shell(guard["name"], raw)
    results = {i: run_module(guards[i], raw) for i in modules}
    for i, job in shells.items():
        results[i] = finish_shell(job, begun + guards[i].get("timeout", SHELL_TIMEOUT))
    if event:
        chain_rewrites(guards, results, event)
    log_runs(name for name in ran_here if name.endswith(".sh"))
    merged = merge([answer(guards[i], *results[i]) for i in sorted(results)])
    if merged:
        print(json.dumps(merged))
    return 0


if __name__ == "__main__":
    sys.exit(main())
