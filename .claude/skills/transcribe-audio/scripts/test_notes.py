#!/usr/bin/env python3
"""Stdlib tests for notes.py's evidence gate."""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import notes  # noqa: E402

TRANSCRIPT = """# demo (test)
# Speakers: Alex (me), Speaker 1

[00:00:00] Alex (me):
בואו נחליט על התמחור. אני מציע מאה שקל לחודש.

[00:00:20] Speaker 1:
מסכימה, מאה שקל. אני אשלח את ההצעה עד יום חמישי.
"""

ev = lambda t, q: [{"t": t, "quote": q}]  # noqa: E731
fails = 0


def check(name, cond):
    global fails
    if not cond:
        fails += 1
        print(f"FAIL {name}")


with tempfile.TemporaryDirectory() as d:
    with open(f"{d}/TRANSCRIPT.txt", "w", encoding="utf-8") as f:
        f.write(TRANSCRIPT)
    turns = notes.parse_transcript(f"{d}/TRANSCRIPT.txt")
    check("parses two turns", [t["speaker"] for t in turns] == ["Alex (me)", "Speaker 1"])

    good = {"decisions": [{"text": "Price 100 ILS/month", "evidence": ev("00:00:20", "מסכימה, מאה שקל")}],
            "action_items": [{"text": "Send the offer", "owner": "Speaker 1", "due": "Thursday",
                              "evidence": ev("00:00:20", "אני אשלח את ההצעה")}],
            "summary": [{"text": "Pricing", "evidence": ev("00:00:00", "נחליט על התמחור")}],
            "chapters": [{"title": "Pricing", "start": "00:00:00"}]}
    kept, rej = notes.validate(good, turns)
    check("verbatim quotes kept", not rej and len(kept["decisions"]) == 1 and len(kept["action_items"]) == 1)

    bad = {"decisions": [{"text": "Price 200", "evidence": ev("00:00:20", "מאתיים שקל")},
                         {"text": "No evidence"},
                         {"text": "Wrong time", "evidence": ev("00:00:05", "מסכימה")}],
           "action_items": [{"text": "x", "owner": "Dana", "evidence": ev("00:00:20", "אני אשלח")}],
           "chapters": [{"title": "Ghost", "start": "00:09:00"}]}
    kept, rej = notes.validate(bad, turns)
    whys = " | ".join(r["why"] for r in rej)
    check("fabricated quote rejected", "quote not found" in whys)
    check("missing evidence rejected", "no evidence" in whys)
    check("unknown timestamp rejected", "no turn at [00:00:05]" in whys)
    check("non-speaker owner rejected", "not a speaker label" in whys)
    check("ghost chapter rejected", "no turn at [00:09:00]" in whys)
    check("nothing kept", not any(kept[s] for s in notes.SECTIONS) and not kept["chapters"])
    check("input not mutated", len(bad["decisions"]) == 3)

    with open(f"{d}/notes.json", "w", encoding="utf-8") as f:
        json.dump({**good, "decisions": good["decisions"] + bad["decisions"][:1]}, f, ensure_ascii=False)
    rc = notes.cmd_render(d)
    md = open(f"{d}/NOTES.md", encoding="utf-8").read()
    check("render ok", rc == 0 and "[00:00:20]" in md and "## Rejected (1)" in md and "due Thursday" in md)

print(f"{'PASS' if not fails else 'FAIL'} notes evidence gate (11 cases)")
sys.exit(1 if fails else 0)
