#!/usr/bin/env python3
"""Turn a Scribe-shaped JSON result into a speaker-labelled TXT + SRT.

Usage: python3 parse_scribe.py <scribe.json> [title] [lang] [engine-label]
Outputs (next to the JSON): TRANSCRIPT.txt, TRANSCRIPT_plain.txt, <title>.srt

Speaker labels come from speakers.json next to the JSON when present (written by
run_speakers.sh): the owner's voiceprint match becomes "<Name> (me)", everyone else
"Speaker N", and an evidence-backed entry in its "names" map renames a non-owner
speaker. Without speakers.json every speaker is "Speaker N". Every turn and every
SRT cue carries a label, single-speaker recordings included.
"""
import json
import os
import sys

src = sys.argv[1] if len(sys.argv) > 1 else "scribe_full.json"
title = sys.argv[2] if len(sys.argv) > 2 else os.path.splitext(os.path.basename(src))[0]
data = json.load(open(src, encoding="utf-8"))
items = data.get("words", [])
outdir = os.path.dirname(os.path.abspath(src))
srt_name = (sys.argv[2] if len(sys.argv) > 2 else "transcript") + ".srt"
engine = sys.argv[4] if len(sys.argv) > 4 else "ElevenLabs Scribe"


def hms(seconds, srt=False):
    h, rem = divmod(int(seconds), 3600)
    m, s = divmod(rem, 60)
    if srt:
        ms = int((seconds - int(seconds)) * 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
    return f"{h:02d}:{m:02d}:{s:02d}"


# Identity overlay: voiceprint owner + evidence-gated context names.
spk_path = os.path.join(outdir, "speakers.json")
spk = json.load(open(spk_path, encoding="utf-8")) if os.path.exists(spk_path) else {}
owner, owner_name = spk.get("owner"), spk.get("owner_name")

# Per-turn mode: diarization mixed the owner into other clusters, so the owner's
# matched turns are re-attributed by time before any labelling.
spans = spk.get("owner_spans") or []
if spans:
    items = [dict(it, speaker_id=owner)
             if any(s <= (it.get("start", -1) + it.get("end", -1)) / 2 <= e for s, e, *_ in spans)
             else it for it in items]

# Stable labels in order of first appearance: owner -> "<Name> (me)", others "Speaker N".
order, label = [], {}
for it in items:
    sp = it.get("speaker_id")
    if sp and sp not in label:
        order.append(sp)
        label[sp] = None
n = 0
for sp in order:
    if sp == owner and owner_name:
        label[sp] = f"{owner_name} (me)"
    else:
        n += 1
        label[sp] = f"Speaker {n}"
legend = []
for sp, entry in (spk.get("names") or {}).items():
    name = (entry or {}).get("name") if isinstance(entry, dict) else None
    evidence = (entry or {}).get("evidence") if isinstance(entry, dict) else None
    if sp not in label or not name:
        continue
    if sp == owner or (owner_name and name.strip().lower() == owner_name.strip().lower()):
        print(f"! ignored context name {name!r} for {sp}: the owner is assigned by voiceprint only",
              file=sys.stderr)
        continue
    if not evidence:
        print(f"! ignored context name {name!r} for {sp}: no quoted evidence", file=sys.stderr)
        continue
    legend.append(f"#   {name} = {label[sp]} — evidence: {evidence}")
    label[sp] = name
if owner in label:
    sc = (spk.get("scores") or {}).get(owner, {})
    legend.insert(0, f"#   {label[owner]} = voiceprint matched per turn ({len(spans)} turns; "
                     "diarization had mixed voices, so other labels are approximate)" if spans else
                     f"#   {label[owner]} = voiceprint match (cosine {sc.get('score')}, "
                     f"lead {sc.get('lead')})")
elif spk.get("owner_name"):
    legend.insert(0, f"#   {spk['owner_name']} not recognised in this recording "
                     "(no speaker cleared the voiceprint gate)")
elif not spk:
    legend.insert(0, "#   no speakers.json — voices not identified")

dur = hms(max((i.get("end", 0) for i in items), default=0))

# --- diarized turns: group consecutive items by speaker ---
turns, run, cur = [], [], None
for it in items:
    sp = it.get("speaker_id")
    if sp != cur and run:
        turns.append((cur, run))
        run = []
    cur = sp
    run.append(it)
if run:
    turns.append((cur, run))

txt = [
    f"# {title} ({engine}, diarized)",
    f"# Speakers detected: {len(order)}   ·   Duration: {dur}",
    "# Speakers: " + ", ".join(label[s] for s in order),
    *legend,
    "",
]
for sp, run in turns:
    words = [x for x in run if x.get("type") == "word"]
    body = "".join(x.get("text", "") for x in run).strip()
    if not words or not body:
        continue
    txt.append(f"[{hms(words[0]['start'])}] {label.get(sp, sp or '?')}:")
    txt.append(body)
    txt.append("")

open(os.path.join(outdir, "TRANSCRIPT.txt"), "w", encoding="utf-8").write("\n".join(txt))
open(os.path.join(outdir, "TRANSCRIPT_plain.txt"), "w", encoding="utf-8").write(data.get("text", ""))

# --- SRT over ALL items (keeps source spacing); breaks driven by word items ---
cues, buf, cspk = [], [], None


def flush():
    if not buf:
        return
    wds = [x for x in buf if x.get("type") == "word"]
    body = "".join(x.get("text", "") for x in buf).strip()
    if wds and body:
        cues.append((wds[0]["start"], wds[-1]["end"], cspk, body))


for it in items:
    is_word = it.get("type") == "word"
    sp = it.get("speaker_id")
    if is_word and cspk is not None and sp != cspk:
        flush()
        buf, cspk = [], None
    if is_word and cspk is None:
        cspk = sp
    buf.append(it)
    if is_word:
        wcount = sum(1 for x in buf if x.get("type") == "word")
        span = it["end"] - next(x["start"] for x in buf if x.get("type") == "word")
        ends_sentence = it["text"].strip().endswith((".", "?", "!", "…"))
        if (ends_sentence and span >= 2.5) or span >= 6 or wcount >= 14:
            flush()
            buf, cspk = [], None
flush()

srt = []
for i, (st, en, sp, body) in enumerate(cues, 1):
    tag = (label.get(sp, sp) + ": ") if sp else ""
    srt += [str(i), f"{hms(st, srt=True)} --> {hms(en, srt=True)}", f"{tag}{body}", ""]
open(os.path.join(outdir, srt_name), "w", encoding="utf-8").write("\n".join(srt))

nwords = sum(1 for x in items if x.get("type") == "word")
print(f"speakers={len(order)} turns={len(turns)} cues={len(cues)} words={nwords} dur={dur}")
print(f"wrote: TRANSCRIPT.txt, TRANSCRIPT_plain.txt, {srt_name}")
