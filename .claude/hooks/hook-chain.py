#!/usr/bin/env python3
"""Several Python hooks of one event, run one after the other in ONE process, answering as one hook.

WHY: every registered hook is a process tree of its own. Measured 2026-12-23: the eight Stop hooks of one machine
cost 41 process starts per turn end, nearly all of it shells, `cat` and interpreters around Python files.

  hook-chain.py stop-a.py=30 ../scripts/stop-b.py=10     paths are relative to ~/.claude/hooks; `=` is seconds

The registration is the whole list: there is no table to keep in step. Each hook file stays the owner of its rule and
runs unchanged, as `python3 <file>` would, from its real file (`run_module` in bash-guards.py). PreToolUse(Bash)
guards belong in bash-guards.py, which adds pins, shortcuts and fail-closed guards.

ANSWER: one hook that speaks is passed through as it is. Several are joined: any `decision: block` blocks with every
reason, every additionalContext and systemMessage is kept, and `continue: false` wins. A block never travels with
additionalContext: the context is added to the reason. Exit code 2 keeps its meaning in every event: this process
exits 2 too, with all the texts on stderr. Plain text is context where the runtime reads it so (PLAIN_TEXT).
Events whose answer is a permission decision are never joined (PERMISSION): one hook per registration.

FAILURE: a hook that crashes, does not parse, answers in the wrong shape, tries to end the process or outlives its
seconds is that hook's alone. The others still answer, and a systemMessage names the dark one. A hook is never run
twice: they write logs and once-per-turn stamps. The deadline is raised again every second, for a hook that swallows
it. After `--within` seconds (default 220, keep it under the registration's timeout) the hooks still waiting are
skipped and named, and a hook that will not stop is abandoned with everything already answered printed.
NOT COVERED: a hook stuck inside one C call (a runaway regex) sees no signal; the registration's timeout ends it.
"""
import json
import os
import signal
import sys
import time
from importlib.util import module_from_spec, spec_from_file_location

HERE = os.path.dirname(os.path.realpath(__file__))
HOOKS = os.path.expanduser("~/.claude/hooks")
DEFAULT_SECONDS = 30
WITHIN = 220
REPEAT = 1       # seconds between deadline signals once a hook's own time is up
GRACE = 2        # past the chain's end, how long a hook may keep swallowing them
PERMISSION = ("PreToolUse", "PermissionRequest")
PLAIN_TEXT = ("UserPromptSubmit", "SessionStart")
SHAPE = {"continue": bool, "decision": str, "reason": str, "stopReason": str, "systemMessage": str,
         "hookSpecificOutput": dict}
ENDS_PROCESS = ("_exit", "abort", "execv", "execve")  # every other os.exec* goes through the last two


class HookEndedProcess(BaseException):
    """BaseException: a hook's own `except Exception` must not swallow it."""


def load_dispatcher():
    """bash-guards.py owns running a Python hook in-process; its name has a dash, so it is loaded by path."""
    spec = spec_from_file_location("bash_guards", os.path.join(HERE, "bash-guards.py"))
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def parse(arg):
    path, _, seconds = arg.partition("=")
    return os.path.normpath(os.path.join(HOOKS, os.path.expanduser(path))), float(seconds or DEFAULT_SECONDS)


def failed(name, why):
    return {"systemMessage": "[hook] %s did not finish (%s); its checks did not run." % (name, why)}


def wrong_shape(value):
    """The first field the runtime could not read, or None."""
    for key, kind in SHAPE.items():
        if key in value and not isinstance(value[key], kind):
            return key
    context = value.get("hookSpecificOutput", {}).get("additionalContext")
    return None if context is None or isinstance(context, str) else "additionalContext"


def answer(name, rc, out, err, event):
    """(the hook's JSON answer, the text of an exit-2 block or None)"""
    if rc == 2:
        return {}, err.strip() or "No stderr output"
    if rc != 0:
        return failed(name, "timed out" if rc is None else "exit %s: %s" % (rc, err.strip()[:200])), None
    try:
        value = json.loads(out)
    except (ValueError, RecursionError):
        value = None
    if not isinstance(value, dict):
        if event in PLAIN_TEXT and out.strip():
            return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": out.strip()}}, None
        return {}, None
    value = {k: v for k, v in value.items() if v is not None}
    bad = wrong_shape(value)
    if bad:
        return failed(name, "its answer has a malformed %s" % bad), None
    if value.get("decision") == "block" and not value.get("reason"):
        value["reason"] = "%s blocked and gave no reason" % name
    return value, None


def merge(answers, event):
    answers = [a for a in answers if a]
    result, specific = {}, {}
    for a in answers:
        result.update({k: v for k, v in a.items() if k not in ("continue", "stopReason")})
        specific.update(a.get("hookSpecificOutput", {}))
    stops = [a for a in answers if a.get("continue") is False]
    for a in stops[:1] or answers[:1]:
        result.update({k: a[k] for k in ("continue", "stopReason") if k in a})
    reasons = [a["reason"] for a in answers if a.get("decision") == "block"]
    contexts = [c for c in (a.get("hookSpecificOutput", {}).get("additionalContext") for a in answers) if c]
    messages = [a["systemMessage"] for a in answers if a.get("systemMessage")]
    if messages:
        result["systemMessage"] = "\n\n".join(messages)
    if reasons:
        result.update({"decision": "block", "reason": "\n\n".join(reasons + contexts)})
        specific.pop("additionalContext", None)
        if set(specific) <= {"hookEventName"}:
            specific = {}
    elif contexts:
        specific.update({"hookEventName": event, "additionalContext": "\n\n".join(contexts)})
    result.pop("hookSpecificOutput", None)
    if specific:
        result["hookSpecificOutput"] = specific
    return result


def write_all(fd, text):
    data = text.encode("utf-8", "replace")
    while data:
        data = data[os.write(fd, data):]


class Chain:
    def __init__(self, hooks, raw, event, within):
        self.hooks, self.raw, self.event = hooks, raw, event
        self.end = time.monotonic() + within
        self.answers, self.refusals, self.ran = [], [], []
        self.real = {name: getattr(os, name) for name in ENDS_PROCESS}
        self.pid = os.getpid()
        self.dispatcher = load_dispatcher()

    def on_alarm(self, _signal, _frame):
        if time.monotonic() < self.end + GRACE:
            raise self.dispatcher.GuardTimeout
        signal.setitimer(signal.ITIMER_REAL, 0)
        self.answers.append(failed(self.ran[-1], "timed out and would not stop"))
        self.real["_exit"](self.finish())

    def ends_process(self, name):
        def stand_in(*args):
            if os.getpid() != self.pid:
                return self.real[name](*args)  # a child the hook forked may end itself
            raise HookEndedProcess("it called os.%s" % name)
        return stand_in

    def run_hook(self, path, seconds):
        streams = sys.stdin, sys.stdout, sys.stderr
        for name in ENDS_PROCESS:
            setattr(os, name, self.ends_process(name))
        try:
            return self.dispatcher.run_module({"module": path}, self.raw, seconds, REPEAT)
        except self.dispatcher.GuardTimeout:  # a repeat that landed while run_module was handling the first
            return None, "", ""
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            sys.stdin, sys.stdout, sys.stderr = streams
            for name in ENDS_PROCESS:
                setattr(os, name, self.real[name])

    def run(self):
        signal.signal(signal.SIGALRM, self.on_alarm)
        for path, seconds in self.hooks:
            left = self.end - time.monotonic()
            if left <= 0:
                break
            self.ran.append(os.path.basename(path))
            value, refusal = answer(self.ran[-1], *self.run_hook(path, min(seconds, left)), self.event)
            self.answers.append(value)
            if refusal:
                self.refusals.append(refusal)
        return self.finish()

    def finish(self):
        """Print the joined answer of everything that ran; the exit code. Writes to the real descriptors, because a
        hook's captured streams may still be in place."""
        skipped = [os.path.basename(path) for path, _ in self.hooks[len(self.ran):]]
        if skipped:
            self.answers.append(failed(", ".join(skipped), "skipped: the chain's time was used up"))
        self.dispatcher.log_runs(self.ran)
        merged = merge(self.answers, self.event)
        if self.refusals:
            texts = [merged.get("reason"), (merged.get("hookSpecificOutput") or {}).get("additionalContext"),
                     merged.get("systemMessage")]
            write_all(2, "\n\n".join(self.refusals + [t for t in texts if t]) + "\n")
            return 2
        if merged:
            write_all(1, json.dumps(merged) + "\n")
        return 0


def main():
    args, within = sys.argv[1:], WITHIN
    if args and args[0].startswith("--within="):
        within = float(args.pop(0).partition("=")[2])
    hooks = [parse(arg) for arg in args]
    if not hooks:
        print("usage: hook-chain.py [--within=seconds] <hook.py>[=seconds] ...", file=sys.stderr)
        return 1
    raw = sys.stdin.buffer.read()
    try:
        event = json.loads(raw).get("hook_event_name") or ""
    except (ValueError, AttributeError):
        event = ""
    if event in PERMISSION and len(hooks) > 1:
        print("hook-chain.py does not join permission decisions: use bash-guards.py, or one registration per hook",
              file=sys.stderr)
        return 1
    return Chain(hooks, raw, event, within).run()


if __name__ == "__main__":
    sys.exit(main())
