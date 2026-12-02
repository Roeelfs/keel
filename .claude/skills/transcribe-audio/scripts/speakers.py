#!/usr/bin/env python3
"""On-device speaker identification for transcribe-audio (SpeechBrain ECAPA-TDNN).

Run through run_speakers.sh (uv-isolated env); never import into the system Python.

  enroll   --name NAME (--clip AUDIO... | --auto DIR...)   build the owner's voiceprint
  identify --scribe scribe_full.json --audio AUDIO [--out speakers.json]
           match each diarized Scribe speaker against the voiceprint
  diarize-local --audio WAV --srt SRT [--out speakers.json]
           cluster whisper.cpp cues by voice (local path has no diarizer) + identify
  analyze  DIR...                                          print the cross-file score matrix

The voiceprint is biometric data: it lives at $TRANSCRIBE_VOICEPRINT
(default ~/.config/transcribe-audio/voiceprint.npz), dir 0700, file 0600, never synced.
"""
import argparse
import json
import os
import re
import subprocess
import sys

import numpy as np

SR = 16000
MODEL_ID = "speechbrain/spkrec-ecapa-voxceleb"
PREPROC = "ecapa-v1:16k-mono:win3-8s"
CACHE = os.path.expanduser("~/.cache/transcribe-audio/ecapa")
VOICEPRINT = os.environ.get(
    "TRANSCRIBE_VOICEPRINT", os.path.expanduser("~/.config/transcribe-audio/voiceprint.npz")
)
# Open-set decision gates — calibrated 2026-12-02 on 10 of the owner's Hebrew calls
# (see SKILL.md "Calibration"). Owner match needs ALL of: centroid cosine >= MATCH,
# lead over the runner-up >= MARGIN, >= MIN_WINDOWS windows each >= WINDOW_MATCH.
MATCH = float(os.environ.get("TRANSCRIBE_MATCH", "0.45"))
MARGIN = float(os.environ.get("TRANSCRIBE_MARGIN", "0.10"))
WINDOW_MATCH = 0.30
MIN_WINDOWS = 2
MIN_SPEECH_S = 6.0
WIN_MIN, WIN_MAX, GAP = 3.0, 8.0, 0.6
MAX_WINDOWS = 40
FRAGMENT_SHARE = 0.05  # local clustering: a voice under 5% of the talk time is a fragment
# Per-turn fallback: owner present (>= SMEAR_WINDOWS windows >= TURN_MATCH somewhere) but no
# cluster passes the centroid gate => diarization mixed voices; match each turn on its own.
TURN_MATCH = 0.55
TURN_MIN_S = 1.5
SMEAR_WINDOWS = 4


def log(msg):
    print(msg, file=sys.stderr)


def load_audio(path):
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
        check=True, capture_output=True,
    ).stdout
    return np.frombuffer(raw, dtype=np.float32)


_model = None


def model():
    global _model
    if _model is None:
        import logging
        import warnings

        warnings.filterwarnings("ignore")
        logging.disable(logging.WARNING)
        from speechbrain.inference.speaker import EncoderClassifier

        _model = EncoderClassifier.from_hparams(
            source=MODEL_ID, savedir=CACHE, run_opts={"device": "cpu"}
        )
    return _model


def embed(audio, spans):
    """L2-normalized embedding per (start, end) span, in seconds."""
    import torch

    out = []
    for st, en in spans:
        seg = audio[int(st * SR): int(en * SR)]
        if len(seg) < SR:  # <1 s yields a vector but no identity
            continue
        with torch.no_grad():
            v = model().encode_batch(torch.from_numpy(seg.copy()).unsqueeze(0)).squeeze().numpy()
        out.append(v / (np.linalg.norm(v) + 1e-9))
    return np.array(out)


def unit(v):
    return v / (np.linalg.norm(v) + 1e-9)


def scribe_windows(words):
    """speaker_id -> [(start, end)] windows of contiguous single-speaker speech, 3-8 s."""
    runs, cur = {}, None
    for w in words:
        if w.get("type") != "word" or "start" not in w or "end" not in w:
            continue
        sp = w.get("speaker_id")
        if cur and cur[0] == sp and w["start"] - cur[2] <= GAP:
            cur[2] = w["end"]
        else:
            if cur:
                runs.setdefault(cur[0], []).append((cur[1], cur[2]))
            cur = [sp, w["start"], w["end"]]
    if cur:
        runs.setdefault(cur[0], []).append((cur[1], cur[2]))
    wins = {}
    for sp, rs in runs.items():
        ws = []
        for st, en in rs:
            while en - st >= WIN_MIN:
                ws.append((st, min(en, st + WIN_MAX)))
                st += WIN_MAX
        if ws:  # spread the cap across the whole recording, not just the opening
            step = max(1, len(ws) // MAX_WINDOWS)
            wins[sp] = ws[::step][:MAX_WINDOWS]
        else:
            wins[sp] = []
        wins[sp + "#speech"] = [(0, sum(e - s for s, e in rs))]
    return wins


def owner_turns(words, audio, vp):
    """Per-turn owner match, for when diarization smeared the owner across clusters.
    Returns [(start, end, score)] for turns >= TURN_MIN_S whose own embedding clears TURN_MATCH."""
    runs, cur = [], None
    for w in words:
        if w.get("type") != "word" or "start" not in w:
            continue
        sp = w.get("speaker_id")
        if cur and cur[0] == sp and w["start"] - cur[2] <= GAP:
            cur[2] = w["end"]
        else:
            if cur:
                runs.append(tuple(cur))
            cur = [sp, w["start"], w["end"]]
    if cur:
        runs.append(tuple(cur))
    out = []
    for _, st, en in runs:
        if en - st < TURN_MIN_S:
            continue
        chunks = [(t, min(en, t + WIN_MAX)) for t in np.arange(st, en, WIN_MAX) if min(en, t + WIN_MAX) - t >= 1.0]
        E = embed(audio, chunks)
        if len(E) and float(unit(E.mean(0)) @ vp["vec"]) >= TURN_MATCH:
            out.append((round(st, 2), round(en, 2), round(float(unit(E.mean(0)) @ vp["vec"]), 3)))
    return out


def cluster_embeddings(scribe_json, audio_path):
    words = json.load(open(scribe_json, encoding="utf-8")).get("words", [])
    audio = load_audio(audio_path)
    wins = scribe_windows(words)
    res = {}
    for sp, ws in wins.items():
        if sp.endswith("#speech") or sp is None:
            continue
        E = embed(audio, ws)
        res[sp] = {"emb": E, "speech_s": wins[sp + "#speech"][0][1]}
    return res


def load_voiceprint():
    if not os.path.exists(VOICEPRINT):
        return None
    d = np.load(VOICEPRINT, allow_pickle=False)
    if str(d["model"]) != MODEL_ID or str(d["preproc"]) != PREPROC:
        sys.exit(f"voiceprint at {VOICEPRINT} was built with another model; re-enroll")
    return {"name": str(d["name"]), "vec": d["vec"], "n": int(d["n"])}


def save_voiceprint(name, E, source):
    os.makedirs(os.path.dirname(VOICEPRINT), mode=0o700, exist_ok=True)
    os.chmod(os.path.dirname(VOICEPRINT), 0o700)
    old = os.umask(0o077)
    try:
        tmp = VOICEPRINT + ".tmp.npz"
        np.savez(tmp, name=name, vec=unit(E.mean(0)), n=len(E), model=MODEL_ID,
                 preproc=PREPROC, source=source)
        os.replace(tmp, VOICEPRINT)
        os.chmod(VOICEPRINT, 0o600)
    finally:
        os.umask(old)


def decide(clusters, vp):
    """Open-set owner decision. clusters: id -> {emb, speech_s}. Returns id -> result."""
    scores = {}
    for sp, c in clusters.items():
        if len(c["emb"]) == 0:
            continue
        cen = unit(c["emb"].mean(0))
        win = c["emb"] @ vp["vec"]
        scores[sp] = {"score": float(cen @ vp["vec"]), "windows": len(win),
                      "windows_match": int((win >= WINDOW_MATCH).sum()),
                      "speech_s": round(c["speech_s"], 1)}
    ranked = sorted(scores, key=lambda s: -scores[s]["score"])
    owner = None
    if ranked:
        top = scores[ranked[0]]
        runner = scores[ranked[1]]["score"] if len(ranked) > 1 else -1.0
        top["lead"] = round(top["score"] - runner, 3)
        if (top["score"] >= MATCH and top["score"] - runner >= MARGIN
                and top["windows_match"] >= MIN_WINDOWS and top["speech_s"] >= MIN_SPEECH_S):
            owner = ranked[0]
        elif top["score"] >= MATCH:
            top["review"] = "near-match: failed margin/window/speech gate — check manually"
    for sp, s in scores.items():
        s["score"] = round(s["score"], 3)
        s["is_owner"] = sp == owner
    return scores, owner


def number_labels(order, owner, vp_name):
    labels, n = {}, 0
    for sp in order:
        if sp == owner:
            labels[sp] = f"{vp_name} (me)"
        else:
            n += 1
            labels[sp] = f"Speaker {n}"
    return labels


# ------------------------------------------------------------------ commands
def cmd_enroll(a):
    if a.clip:
        E = np.concatenate([
            embed(au, [(s, min(len(au) / SR, s + WIN_MAX))
                       for s in np.arange(0, max(0.0, len(au) / SR - WIN_MIN), WIN_MAX)])
            for au in (load_audio(p) for p in a.clip)
        ])
        source = "clip:" + ",".join(os.path.basename(p) for p in a.clip)
    else:
        E, picks = auto_enroll(a.auto)
        source = "auto:" + ",".join(picks)
    if len(E) < 4:
        sys.exit(f"only {len(E)} usable windows (need >=4, ~30 s of clean speech)")
    save_voiceprint(a.name, E, source)
    print(json.dumps({"voiceprint": VOICEPRINT, "name": a.name, "windows": int(len(E)),
                      "source": source}, ensure_ascii=False))


def transcript_dirs(dirs):
    out = []
    for d in dirs:
        j, au = os.path.join(d, "scribe_full.json"), os.path.join(d, "audio16k.flac")
        if os.path.exists(j) and os.path.exists(au):
            out.append((d, j, au))
    return out


def auto_enroll(dirs):
    """The owner is the one voice present in every recording: per file, pick the
    cluster whose centroid best matches some cluster in every other file."""
    files = transcript_dirs(dirs)
    if len(files) < 3:
        sys.exit("--auto needs >=3 transcript dirs with scribe_full.json + audio16k.flac")
    cents = []
    for d, j, au in files:
        log(f"  embedding {os.path.basename(os.path.normpath(d))}")
        cl = cluster_embeddings(j, au)
        cents.append({sp: (unit(c["emb"].mean(0)), c["emb"]) for sp, c in cl.items()
                      if len(c["emb"]) >= 3})
    picks, E = [], []
    for i, ci in enumerate(cents):
        best, best_s = None, -9
        for sp, (v, _) in ci.items():
            s = np.mean([max(v @ w for w, _ in cj.values()) for k, cj in enumerate(cents)
                         if k != i and cj])
            if s > best_s:
                best, best_s = sp, s
        if best is None or best_s < MATCH:
            log(f"  skip {os.path.basename(os.path.normpath(files[i][0]))}: no recurring voice (best {best_s:.2f})")
            continue
        picks.append(f"{os.path.basename(os.path.normpath(files[i][0]))}:{best}:{best_s:.2f}")
        E.append(ci[best][1])
    log("  picked " + "; ".join(picks))
    return np.concatenate(E), picks


def cmd_identify(a):
    vp = load_voiceprint()
    data = json.load(open(a.scribe, encoding="utf-8"))
    order = []
    for w in data.get("words", []):
        sp = w.get("speaker_id")
        if sp and sp not in order:
            order.append(sp)
    mode, spans = "cluster", []
    if vp is None:
        log("no voiceprint enrolled — speakers stay anonymous (run: run_speakers.sh enroll ...)")
        scores, owner, name = {}, None, None
    else:
        clusters = cluster_embeddings(a.scribe, a.audio)
        scores, owner = decide(clusters, vp)
        name = vp["name"]
        smeared = sum(int((c["emb"] @ vp["vec"] >= TURN_MATCH).sum())
                      for c in clusters.values() if len(c["emb"]))
        if owner is None and smeared >= SMEAR_WINDOWS:
            spans = owner_turns(data.get("words", []), load_audio(a.audio), vp)
            if spans:
                mode, owner = "per-turn", "owner"
                log(f"diarization mixed the owner into several clusters; matched {len(spans)} turns individually")
    out = {"owner": owner, "owner_name": name, "mode": mode,
           "labels": number_labels(order + (["owner"] if mode == "per-turn" else []), owner, name),
           "scores": scores, "thresholds": {"match": MATCH, "margin": MARGIN, "turn": TURN_MATCH}}
    if spans:
        out["owner_spans"] = spans
    write_json(a.out or os.path.join(os.path.dirname(os.path.abspath(a.scribe)), "speakers.json"), out)


def parse_srt(path):
    cues = []
    for block in re.split(r"\n\s*\n", open(path, encoding="utf-8").read().strip()):
        lines = block.strip().splitlines()
        if len(lines) < 3 or "-->" not in lines[1]:
            continue
        st, en = (_ts(x) for x in lines[1].split("-->"))
        cues.append({"start": st, "end": en, "text": " ".join(lines[2:]).strip()})
    return cues


def _ts(t):
    h, m, s = t.strip().replace(",", ".").split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def cmd_diarize_local(a):
    """Cue-level local diarization: embed each whisper cue (>=1.5 s), agglomerative
    cosine clustering, then the same open-set owner decision as the cloud path."""
    cues = parse_srt(a.srt)
    audio = load_audio(a.audio)
    idx = [i for i, c in enumerate(cues) if c["end"] - c["start"] >= 1.5]
    E = embed(audio, [(cues[i]["start"], cues[i]["end"]) for i in idx])
    idx = idx[: len(E)]
    assign = agglomerate(E, a.cluster_threshold)
    assign = absorb_fragments(E, assign, [cues[i]["end"] - cues[i]["start"] for i in idx])
    # short cues inherit the nearest-in-time labelled cue
    lab = {i: f"spk_{assign[k]}" for k, i in enumerate(idx)}
    for i in range(len(cues)):
        if i not in lab and lab:
            lab[i] = lab[min(lab, key=lambda j: abs(j - i))]
    clusters = {}
    for k, i in enumerate(idx):
        sp = lab[i]
        c = clusters.setdefault(sp, {"emb": [], "speech_s": 0.0})
        c["emb"].append(E[k])
        c["speech_s"] += cues[i]["end"] - cues[i]["start"]
    clusters = {k: {"emb": np.array(v["emb"]), "speech_s": v["speech_s"]} for k, v in clusters.items()}
    vp = load_voiceprint()
    scores, owner = decide(clusters, vp) if vp else ({}, None)
    order = []
    for i in range(len(cues)):
        if lab.get(i) and lab[i] not in order:
            order.append(lab[i])
    out = {"owner": owner, "owner_name": vp and vp["name"],
           "labels": number_labels(order, owner, vp and vp["name"]), "scores": scores,
           "thresholds": {"match": MATCH, "margin": MARGIN, "cluster": a.cluster_threshold}}
    outdir = os.path.dirname(os.path.abspath(a.out or a.srt))
    write_json(a.out or os.path.join(outdir, "speakers.json"), out)
    # Scribe-shaped words file so parse_scribe.py renders both engines identically.
    words = []
    for i, c in enumerate(cues):
        if i:
            words.append({"type": "spacing", "text": " ", "start": c["start"], "end": c["start"],
                          "speaker_id": lab.get(i)})
        words.append({"type": "word", "text": c["text"], "start": c["start"], "end": c["end"],
                      "speaker_id": lab.get(i)})
    write_json(os.path.join(outdir, "local_words.json"),
               {"text": " ".join(c["text"] for c in cues), "words": words})


def absorb_fragments(E, assign, durs):
    """Short cues give noisy embeddings that spawn phantom speakers. A cluster holding
    < max(MIN_SPEECH_S, FRAGMENT_SHARE of all speech) joins its nearest real cluster."""
    durs = np.array(durs)
    total = durs.sum()
    while True:
        ids = np.unique(assign)
        speech = {g: durs[assign == g].sum() for g in ids}
        real = [g for g in ids if speech[g] >= max(MIN_SPEECH_S, FRAGMENT_SHARE * total)]
        small = [g for g in ids if g not in real]
        if not small or not real:
            return assign
        g = min(small, key=lambda k: speech[k])
        cen = {r: unit(E[assign == r].mean(0)) for r in real}
        tgt = max(real, key=lambda r: float(unit(E[assign == g].mean(0)) @ cen[r]))
        assign = np.where(assign == g, tgt, assign)


def agglomerate(E, thr):
    """Average-linkage agglomerative clustering on cosine similarity; merge while >= thr."""
    groups = [[i] for i in range(len(E))]
    cents = [E[i].copy() for i in range(len(E))]
    while len(groups) > 1:
        C = np.array([unit(c) for c in cents])
        S = C @ C.T
        np.fill_diagonal(S, -9)
        i, j = np.unravel_index(np.argmax(S), S.shape)
        if S[i, j] < thr:
            break
        groups[i] += groups[j]
        cents[i] = E[groups[i]].mean(0)
        del groups[j], cents[j]
    # largest cluster first => stable numbering by talk-time is handled by first appearance
    assign = np.zeros(len(E), dtype=int)
    for g, members in enumerate(groups):
        assign[members] = g
    return assign


def cmd_analyze(a):
    vp = load_voiceprint()
    for d, j, au in transcript_dirs(a.dirs):
        cl = cluster_embeddings(j, au)
        if vp:
            scores, owner = decide(cl, vp)
            print(os.path.basename(os.path.normpath(d)), "owner=", owner,
                  {k: (v["score"], v["windows_match"], v["windows"], v["speech_s"]) for k, v in scores.items()})
        else:
            print(os.path.basename(os.path.normpath(d)), {k: len(v["emb"]) for k, v in cl.items()})


def write_json(path, obj):
    if os.path.basename(path) == "speakers.json" and os.path.exists(path):
        prev = json.load(open(path, encoding="utf-8"))
        if prev.get("names"):  # context names are curated by hand/agent; keep them on re-identify
            obj["names"] = prev["names"]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    print(path)


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("enroll")
    e.add_argument("--name", required=True)
    g = e.add_mutually_exclusive_group(required=True)
    g.add_argument("--clip", nargs="+")
    g.add_argument("--auto", nargs="+")
    i = sub.add_parser("identify")
    i.add_argument("--scribe", required=True)
    i.add_argument("--audio", required=True)
    i.add_argument("--out")
    dl = sub.add_parser("diarize-local")
    dl.add_argument("--audio", required=True)
    dl.add_argument("--srt", required=True)
    dl.add_argument("--out")
    dl.add_argument("--cluster-threshold", type=float, default=0.45)
    an = sub.add_parser("analyze")
    an.add_argument("dirs", nargs="+")
    a = p.parse_args()
    {"enroll": cmd_enroll, "identify": cmd_identify, "diarize-local": cmd_diarize_local,
     "analyze": cmd_analyze}[a.cmd](a)


if __name__ == "__main__":
    main()
