#!/usr/bin/env python3
"""Speaker-label contract for parse_scribe.py (stdlib only)."""
import json, os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))


def w(text, st, en, sp):
    return {"type": "word", "text": text, "start": st, "end": en, "speaker_id": sp}


def run(words, speakers=None):
    d = tempfile.mkdtemp(prefix="labels.")
    json.dump({"text": "x", "words": words}, open(f"{d}/scribe_full.json", "w"))
    if speakers is not None:
        json.dump(speakers, open(f"{d}/speakers.json", "w"))
    r = subprocess.run([sys.executable, f"{HERE}/parse_scribe.py", f"{d}/scribe_full.json", "t", "he"],
                       capture_output=True, text=True, check=True)
    return open(f"{d}/TRANSCRIPT.txt").read(), open(f"{d}/t.srt").read(), r.stderr


def check(cond, msg):
    if not cond:
        sys.exit(f"FAIL {msg}")


TWO = [w("שלום", 0, 1, "speaker_0"), w("היי", 2, 3, "speaker_1"), w("מה", 4, 5, "speaker_0")]
ALEX = {"owner": "speaker_1", "owner_name": "Alex", "scores": {"speaker_1": {"score": 0.9, "lead": 0.8}}}

# 1. owner present: owner named, others numbered from 1 skipping the owner
txt, srt, _ = run(TWO, ALEX)
check("Alex (me):" in txt and "Speaker 1:" in txt and "Speaker 2" not in txt, "owner present")
check("Alex (me): היי" in srt, "owner label in SRT")

# 2. owner absent: everyone anonymous, header says so
txt, _, _ = run(TWO, {"owner": None, "owner_name": "Alex", "scores": {}})
check("(me)" not in txt and "Speaker 2:" in txt and "Alex not recognised" in txt, "owner absent")

# 3. single speaker, no speakers.json: still labelled in TXT and SRT
txt, srt, _ = run([w("שלום", 0, 1, "speaker_0")])
check("Speaker 1:" in txt and "Speaker 1: שלום" in srt, "single speaker labelled")

# 4. context names: evidence required; the owner's name is never assigned by context
names = dict(ALEX, names={"speaker_0": {"name": "Noa", "evidence": "\"היי נועה\" — answered"}})
txt, srt, _ = run(TWO, names)
check("Noa:" in txt and "Noa = Speaker 1" in txt and "Noa: שלום" in srt, "evidenced name applied")
txt, _, err = run(TWO, dict(ALEX, names={"speaker_0": {"name": "Noa"}}))
check("Noa" not in txt and "no quoted evidence" in err, "name without evidence rejected")
txt, _, err = run(TWO, dict(ALEX, names={"speaker_0": {"name": "alex", "evidence": "x"}}))
check("alex:" not in txt and "voiceprint only" in err, "owner name via context rejected")

# 5. per-turn mode: owner spans re-attribute words inside mixed clusters
mixed = [w("א", 0, 2, "speaker_0"), w("ב", 3, 5, "speaker_0"), w("ג", 6, 8, "speaker_1")]
spk = {"owner": "owner", "owner_name": "Alex", "mode": "per-turn", "owner_spans": [[2.9, 5.1, 0.8]]}
txt, srt, _ = run(mixed, spk)
check("Alex (me): ב" in srt and "Speaker 1: א" in srt and "Speaker 2: ג" in srt, "per-turn spans")
check("matched per turn" in txt, "per-turn legend")

print("PASS speaker labels (8 cases)")
