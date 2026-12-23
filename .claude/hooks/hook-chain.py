#!/usr/bin/env python3
"""Several Python hooks of one event, run one after the other in ONE process, answering as one hook.

WHY: every registered hook is a process tree of its own. Measured 2026-12-23: the eight Stop hooks of one machine
cost 41 process starts per turn end, nearly all of it shells, `cat` and interpreters around Python files.

  hook-chain.py stop-a.py=30 ../scripts/stop-b.py=10     paths are relative to ~/.claude/hooks; `=` is seconds

The registration is the whole list: there is no table to keep in step. Each hook file stays the owner of its rule and
runs unchanged, as `python3 <file>` would, from its real file (`run_module` in bash-guards.py). PreToolUse(Bash)
guards belong in bash-guards.py, which adds pins, shortcuts and fail-closed guards.

ANSWER: one hook that speaks is passed through as it is. Several are joined: any `decision: block` blocks with every
reason, every additionalContext and systemMessage is kept, and `continue: false` wins. Exit code 2 keeps its meaning
in every event: this process exits 2 too, with all the texts on stderr.

FAILURE: a hook that crashes, does not parse or outlives its seconds is that hook's alone. The others still answer,
and a systemMessage names the dark one. A hook is never run twice: they write logs and once-per-turn stamps.
"""
import json
import os
import signal
import sys
from importlib.util import module_from_spec, spec_from_file_location

HERE = os.path.dirname(os.path.realpath(__file__))
HOOKS = os.path.expanduser("~/.claude/hooks")
DEFAULT_SECONDS = 30


def load_dispatcher():
    """bash-guards.py owns running a Python hook in-process; its name has a dash, so it is loaded by path."""
    spec = spec_from_file_location("bash_guards", os.path.join(HERE, "bash-guards.py"))
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def parse(arg):
    path, _, seconds = arg.partition("=")
    return os.path.normpath(os.path.join(HOOKS, os.path.expanduser(path))), float(seconds or DEFAULT_SECONDS)


def answer(name, rc, out, err):
    """(the hook's JSON answer, the text of an exit-2 block or None)"""
    if rc == 2:
        return {}, err.strip() or "No stderr output"
    if rc != 0:
        why = "timed out" if rc is None else "exit %s: %s" % (rc, err.strip()[:200])
        return {"systemMessage": "[hook] %s did not finish (%s); its checks did not run." % (name, why)}, None
    try:
        value = json.loads(out)
    except ValueError:
        return {}, None
    return value if isinstance(value, dict) else {}, None


def merge(answers, event):
    answers = [a for a in answers if a]
    if len(answers) < 2:
        return answers[0] if answers else {}
    result = {}
    for a in answers:
        result.update({k: v for k, v in a.items() if k not in ("continue", "stopReason")})
    for a in answers:
        if a.get("continue") is False:
            result.update({"continue": False, **({"stopReason": a["stopReason"]} if a.get("stopReason") else {})})
            break
    blocks = [a for a in answers if a.get("decision") == "block"]
    if blocks:
        result["decision"] = "block"
        result["reason"] = "\n\n".join(a["reason"] for a in blocks if a.get("reason"))
    messages = [a["systemMessage"] for a in answers if a.get("systemMessage")]
    if messages:
        result["systemMessage"] = "\n\n".join(messages)
    said = [a["hookSpecificOutput"] for a in answers if a.get("hookSpecificOutput")]
    contexts = [s["additionalContext"] for s in said if s.get("additionalContext")]
    if contexts:
        result["hookSpecificOutput"] = {"hookEventName": event, "additionalContext": "\n\n".join(contexts)}
    return result


def main():
    hooks = [parse(arg) for arg in sys.argv[1:]]
    if not hooks:
        print("usage: hook-chain.py <hook.py>[=seconds] ...", file=sys.stderr)
        return 1
    raw = sys.stdin.buffer.read()
    try:
        event = json.loads(raw).get("hook_event_name") or ""
    except (ValueError, AttributeError):
        event = ""
    if event == "PreToolUse" and len(hooks) > 1:
        print("hook-chain.py does not join permission decisions: use bash-guards.py", file=sys.stderr)
        return 1
    dispatcher = load_dispatcher()
    signal.signal(signal.SIGALRM, dispatcher.on_alarm)
    answers, refusals = [], []
    for path, seconds in hooks:
        name = os.path.basename(path)
        value, refusal = answer(name, *dispatcher.run_module({"module": path}, raw, seconds))
        answers.append(value)
        if refusal:
            refusals.append(refusal)
    dispatcher.log_runs(os.path.basename(path) for path, _ in hooks)
    merged = merge(answers, event)
    if refusals:
        texts = [merged.get("reason"), (merged.get("hookSpecificOutput") or {}).get("additionalContext"),
                 merged.get("systemMessage")]
        print("\n\n".join(refusals + [t for t in texts if t]), file=sys.stderr)
        return 2
    if merged:
        print(json.dumps(merged))
    return 0


if __name__ == "__main__":
    sys.exit(main())
