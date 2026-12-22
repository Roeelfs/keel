#!/usr/bin/env python3
"""admit_standing.py - the founder's standing admission: while it is on, no request waits for the Overseer's turn.

Owner of `<programs>/standing-admission.json` ({"quote", "since"}): its schema, its one reader and its one writer.
admit.py's `standing` verb calls the writer, and admit.py appends the admit rows this file allows. It covers
admission only: never a ruling row, a review tier, or an id that already has an answer. A file that is there but
malformed admits nothing and is named in one warning line.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import work_state_store as st  # noqa: E402
from admit_schema import CMD, OVERSEER, Refused, _line, _lock, _utc, programs_dir  # noqa: E402

QUOTE_MAX = 1000  # the quote is copied into each admit row's `reason`, which takes 2000


def path(programs=None):
    return os.path.join(programs_dir(programs), "standing-admission.json")


def validate(s):
    st._check_keys(s, {"quote": (str, True), "since": (str, True)}, "standing admission")
    _line(s["quote"], "quote", QUOTE_MAX)
    _utc(s["since"], "since")


def read(programs=None):
    """-> (the ruling | None, a warning line | None). Absent: (None, None)."""
    try:
        with open(path(programs), encoding="utf-8") as fh:
            s = json.load(fh)
        if not isinstance(s, dict):
            raise st.SchemaError("expected an object")
        validate(s)
    except FileNotFoundError:
        return None, None
    except (OSError, ValueError, st.SchemaError) as exc:
        return None, (f"warning: standing admission ignored, {path(programs)} is unusable ({exc}): "
                      f"fix it with {CMD} standing --program {OVERSEER} --set --quote \"…\" (or --clear)")
    return s, None


def note(programs=None):
    """The Overseer's queue views: one line while it is on or broken, else nothing."""
    s, problem = read(programs)
    if s:
        return [f"standing admission ON since {s['since']} (\"{s['quote']}\"): new requests are admitted as filed; "
                f"off: {CMD} standing --program {OVERSEER} --clear"]
    return [problem] if problem else []


def run(now, program=None, set_=False, clear=False, quote=None, programs=None):
    """The `standing` verb: --set and --clear are the Overseer's; alone, it prints the current state."""
    if set_ and clear:
        raise Refused("standing takes --set or --clear, not both")
    if set_ != (quote is not None):
        raise Refused("--set and --quote \"<the founder's words>\" go together")
    if (set_ or clear) and program != OVERSEER:
        raise Refused(f"standing --set and --clear need --program {OVERSEER}")
    if set_ or clear:
        with _lock(programs):
            _set(now, quote, programs) if set_ else _clear(programs)
    return note(programs) or ["standing admission OFF: requests wait for the Overseer's verdict"]


def _set(now, quote, programs):
    s = {"quote": quote, "since": st.now_iso(now.timestamp())}
    try:
        validate(s)
    except st.SchemaError as exc:
        raise Refused(str(exc))
    tmp = f"{path(programs)}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(s, fh, indent=2)
        fh.write("\n")
    os.replace(tmp, path(programs))


def _clear(programs):
    try:
        os.remove(path(programs))
    except FileNotFoundError:
        pass
