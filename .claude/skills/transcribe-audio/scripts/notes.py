#!/usr/bin/env python3
"""notes.py — evidence-gated meeting notes for a speaker-labelled TRANSCRIPT.txt.

Notes (summary, decisions, action items, chapters) are written to <dir>/notes.json by
the agent (Claude) after a run, then validated and rendered to <dir>/NOTES.md. Every item
must cite at least one transcript turn by timestamp and quote it verbatim; an item whose
quote is not in that turn is rejected, so a summary cannot claim what nobody said.

  notes.py prompt DIR                 print the extraction instructions + transcript
  notes.py render DIR                 validate notes.json -> NOTES.md

notes.json shape:
  {"summary":      [{"text": "...", "evidence": [{"t": "00:01:02", "quote": "..."}]}],
   "decisions":    [{"text": "...", "evidence": [...]}],
   "action_items": [{"text": "...", "owner": "Alex (me)"|null, "due": null, "evidence": [...]}],
   "chapters":     [{"title": "...", "start": "00:00:00"}]}
"""
import json
import re
import sys

TURN = re.compile(r"^\[(\d\d:\d\d:\d\d)\] (.+?):\s*$")
SECTIONS = ("summary", "decisions", "action_items")

INSTRUCTIONS = """Write meeting notes for the transcript below as JSON (shape in notes.py header).
Rules:
- Write the notes in the transcript's language.
- summary: 3-8 points on what was discussed and concluded.
- decisions: only things the speakers explicitly agreed or decided. A proposal is not a decision.
- action_items: a concrete task someone committed to. owner = the speaker label exactly as
  written (e.g. "Alex (me)", "Speaker 1"), or null if unclear. due = a date/deadline said aloud, else null.
- chapters: topic changes, each with the start timestamp of the turn that opens it.
- EVERY summary/decision/action item needs evidence: the turn's [HH:MM:SS] timestamp and a
  short VERBATIM quote copied from that turn's text. Items without a verbatim quote are rejected.
- Empty lists are fine. Do not invent decisions or owners.
"""


def norm(s):
    return " ".join(str(s).replace("\u200f", "").replace("\u200e", "").split())


def parse_transcript(path):
    """-> list of {t, speaker, text} turns from a parse_scribe.py TRANSCRIPT.txt."""
    turns, cur = [], None
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.rstrip("\n")
            if line.startswith("#"):
                continue
            m = TURN.match(line)
            if m:
                cur = {"t": m.group(1), "speaker": m.group(2), "text": ""}
                turns.append(cur)
            elif cur is not None and line.strip():
                cur["text"] = (cur["text"] + " " + line.strip()).strip()
    return turns


def check_evidence(evidence, by_t):
    if not isinstance(evidence, list) or not evidence:
        return "no evidence"
    for ev in evidence:
        t, quote = (ev or {}).get("t", ""), norm((ev or {}).get("quote", ""))
        if t not in by_t:
            return f"no turn at [{t}]"
        if len(quote) < 3:
            return f"empty quote at [{t}]"
        if quote not in by_t[t]:
            return f"quote not found in turn [{t}]: \"{quote[:60]}\""
    return None


def validate(notes, turns):
    """-> (kept, rejected). Pure: returns new structures, never mutates `notes`."""
    by_t = {}
    for tr in turns:
        by_t[tr["t"]] = norm(by_t.get(tr["t"], "") + " " + tr["text"])
    speakers = {tr["speaker"] for tr in turns}
    kept, rejected = {}, []
    for sec in SECTIONS:
        good = []
        for item in notes.get(sec) or []:
            why = None if norm(item.get("text", "")) else "empty text"
            why = why or check_evidence(item.get("evidence"), by_t)
            owner = item.get("owner")
            if sec == "action_items" and owner and owner not in speakers:
                why = why or f"owner '{owner}' is not a speaker label"
            (rejected.append({"section": sec, "item": item, "why": why}) if why else good.append(item))
        kept[sec] = good
    chapters = []
    for ch in notes.get("chapters") or []:
        if ch.get("start") in by_t and norm(ch.get("title", "")):
            chapters.append(ch)
        else:
            rejected.append({"section": "chapters", "item": ch, "why": f"no turn at [{ch.get('start')}]"})
    kept["chapters"] = sorted(chapters, key=lambda c: c["start"])
    return kept, rejected


def render_md(kept, rejected, title, source):
    def cite(item):
        return " ".join(f"[{t}]" for t in dict.fromkeys(e["t"] for e in item["evidence"]))

    out = [f"# Notes — {title}", f"_Source: {source}. Every point cites the turn it comes from._", ""]
    if kept["chapters"]:
        out += ["## Chapters"] + [f"- [{c['start']}] {c['title']}" for c in kept["chapters"]] + [""]
    out += ["## Summary"] + ([f"- {i['text']} {cite(i)}" for i in kept["summary"]] or ["- (none)"]) + [""]
    out += ["## Decisions"] + ([f"- {i['text']} {cite(i)}" for i in kept["decisions"]] or ["- (none stated)"]) + [""]
    out += ["## Action items"]
    for i in kept["action_items"]:
        meta = ", ".join(x for x in (i.get("owner") or "owner unclear", f"due {i['due']}" if i.get("due") else "") if x)
        out.append(f"- [ ] {i['text']} — {meta} {cite(i)}")
    if not kept["action_items"]:
        out.append("- (none)")
    out.append("")
    if rejected:
        out += [f"## Rejected ({len(rejected)}) — not supported by the transcript"]
        out += [f"- {r['section']}: {norm(r['item'].get('text') or r['item'].get('title'))[:80]} — {r['why']}" for r in rejected]
        out.append("")
    return "\n".join(out)


def transcript_text(turns):
    return "\n".join(f"[{t['t']}] {t['speaker']}: {t['text']}" for t in turns)


def cmd_render(d, source="agent"):
    turns = parse_transcript(f"{d}/TRANSCRIPT.txt")
    with open(f"{d}/notes.json", encoding="utf-8") as f:
        notes = json.load(f)
    source = notes.get("source", source)
    kept, rejected = validate(notes, turns)
    title = d.rstrip("/").split("/")[-1].removeprefix("transcribe-")
    with open(f"{d}/NOTES.md", "w", encoding="utf-8") as f:
        f.write(render_md(kept, rejected, title, source))
    n = sum(len(kept[s]) for s in SECTIONS)
    print(f"✓ NOTES.md: {n} cited items, {len(kept['chapters'])} chapters, {len(rejected)} rejected")
    for r in rejected:
        print(f"  ✗ {r['section']}: {r['why']}", file=sys.stderr)
    return 0 if n or not rejected else 2


def main(argv):
    if len(argv) < 3 or argv[1] not in ("prompt", "render"):
        print(__doc__, file=sys.stderr)
        return 1
    cmd, d = argv[1], argv[2].rstrip("/")
    if cmd == "prompt":
        print(INSTRUCTIONS + "\nTRANSCRIPT:\n" + transcript_text(parse_transcript(f"{d}/TRANSCRIPT.txt")))
        return 0
    return cmd_render(d)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
