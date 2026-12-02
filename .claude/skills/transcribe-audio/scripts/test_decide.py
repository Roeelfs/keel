#!/usr/bin/env python3
"""Open-set owner gate for speakers.py (needs numpy; run via: uv run --with numpy)."""
import os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import speakers as S

rng = np.random.default_rng(0)
me = S.unit(rng.normal(size=192))
vp = {"vec": me, "name": "Alex"}


def voice(base, n, noise=0.6):
    return np.array([S.unit(base + noise * S.unit(rng.normal(size=192))) for _ in range(n)])


other = S.unit(rng.normal(size=192))
cases = {
    "owner present": ({"a": {"emb": voice(me, 10), "speech_s": 60}, "b": {"emb": voice(other, 10), "speech_s": 60}}, "a"),
    "owner absent": ({"a": {"emb": voice(other, 10), "speech_s": 60}, "b": {"emb": voice(S.unit(rng.normal(size=192)), 10), "speech_s": 60}}, None),
    "single speaker = owner": ({"a": {"emb": voice(me, 10), "speech_s": 60}}, "a"),
    "too little speech": ({"a": {"emb": voice(me, 1), "speech_s": 3}}, None),
    "split owner (no margin)": ({"a": {"emb": voice(me, 10), "speech_s": 60}, "b": {"emb": voice(me, 10), "speech_s": 60}}, None),
}
for name, (clusters, want) in cases.items():
    _, got = S.decide(clusters, vp)
    if got != want:
        sys.exit(f"FAIL {name}: owner={got}, want {want}")
print(f"PASS owner gate ({len(cases)} cases)")

# Local clustering: a 2-cue fragment cluster is absorbed into its nearest real voice.
E = np.vstack([voice(me, 20), voice(other, 20), voice(other, 2, noise=1.5)])
assign = np.array([0] * 20 + [1] * 20 + [2] * 2)
out = S.absorb_fragments(E, assign, [5.0] * 40 + [1.5] * 2)
if len(set(out.tolist())) != 2 or set(out[40:].tolist()) - {0, 1}:
    sys.exit(f"FAIL fragment absorb: {sorted(set(out.tolist()))}")
print("PASS fragment absorb (1 case)")
