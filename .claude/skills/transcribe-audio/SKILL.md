---
name: transcribe-audio
description: Use when transcribing speech from an audio or video recording into text or subtitles — especially Hebrew (עברית) meetings, interviews, calls, or Google Meet/Zoom recordings — always with speaker labels; the owner's voice is recognised from an on-device voiceprint and other speakers are named from conversational context. Triggers include mp4/m4a/mp3/wav files, "transcribe this recording", needing an SRT/VTT, or wanting who-said-what. Keywords: transcribe, transcription, Hebrew, עברית, diarization, speaker labels, speaker identification, voiceprint, subtitles, SRT, Whisper, ivrit.ai, ElevenLabs Scribe, meeting recording.
---

# Transcribe Audio

## Overview

Transcribe a recording into a speaker-labeled `TRANSCRIPT.txt` + `.srt`. **The decision that matters is the model, not local-vs-cloud:** for Hebrew, vanilla Whisper and legacy Google Speech are traps (mediocre→worst). Use a Hebrew-aware engine:

- **Cloud (default) — ElevenLabs Scribe v2:** best Hebrew WER (~3.1% FLEURS) + native diarization, one request, ~$0.22/hr. Audio is uploaded to ElevenLabs.
- **Local — whisper.cpp + ivrit.ai model:** best *open* Hebrew model, free, **on-device** (use this when the audio is sensitive/clinical). Speakers come from cue-level voice clustering (coarser than Scribe's word-level diarization).

**Every transcript is speaker-labelled, on both engines.** Three layers:

1. **Who spoke when** — Scribe diarization (cloud) or ECAPA voice clustering of whisper cues (local).
2. **Is it me?** — an on-device voiceprint (SpeechBrain ECAPA-TDNN) matched with an open-set gate: the owner becomes `Alex (me)`, everyone else `Speaker N`. No match is a valid answer: the header then says the owner was not recognised.
3. **Who are the others?** — you, the agent, name non-owner speakers from the transcript, only with quoted evidence (see *Naming other speakers*).

## When to use

- Any audio/video → text or subtitles, with or without speaker turns.
- **Prefer local** when audio is confidential and must not leave the machine.
- **Prefer cloud** when you need diarization (who-said-what) or top accuracy.
- Not for live/streaming captioning — this is batch, whole-file.

## Quick reference

| Engine | Hebrew | Diarization | On-device | Cost (70 min) | Notes |
|---|---|---|---|---|---|
| **ElevenLabs Scribe v2** (default) | Best | ✅ native | ✗ | ~$0.26 | 5 GB / 10 hr cap, no chunking |
| **whisper.cpp ≥1.9.6 + ivrit.ai Turbo ggml** | Best open | ✅ cue-level clustering | ✅ | $0 | M-series Metal; force `-l he`; Silero VAD; pinned + verified downloads |
| Deepgram Nova-3 | Good | ✅ | ✗ | ~$0.30 | `language=he&diarize=true` |
| ❌ vanilla Whisper / Google legacy STT | Poor→worst | — | — | — | Do not use for Hebrew |
| ❌ Google Meet / Gemini "take notes" | No Hebrew, live-only | — | — | — | Dead end for a recording |

## One-button usage

```bash
SKILL=~/.claude/skills/transcribe-audio/scripts
# Cloud (ElevenLabs Scribe — needs key in Keychain, see below):
"$SKILL/transcribe.sh" "/path/to/recording.mp4"
# Local (private, free, on-device):
"$SKILL/transcribe.sh" "/path/to/recording.mp4" --engine local
```
Outputs land in `~/transcribe-<basename>/`. Both engines write speaker-labelled
`TRANSCRIPT.txt`, `TRANSCRIPT_plain.txt`, `<name>.srt` and `speakers.json` (owner match,
scores, context names). Cloud also keeps re-parseable `scribe_full.json`; local keeps
`whisper_raw.{txt,srt}` and `local_words.json`. Flags: `--lang`, `--speakers N` (Scribe
max-speakers hint), `--no-diarize`, `--no-identify`, `--no-test`, `--out`, ….

Local-only flags:
- **VAD is on by default** (Silero v6.2.0, pinned + SHA-verified, ~0.9 MB). It skips silence: a 4-minute call went from 26 s to 16 s, and owner matching stayed the same (cosine 0.789 vs 0.795). `--no-vad` turns it off if quiet speech goes missing.
- `--prompt "נועה, מוקד, Acme"` passes a vocabulary hint (names, jargon) to whisper. It biases spelling only, so keep it short.

Upgrade whisper.cpp with `brew upgrade whisper.cpp` (the formula was renamed from `whisper-cpp`), then run `benchmark-local.sh`.

## Owner voiceprint — enroll once

```bash
SKILL=~/.claude/skills/transcribe-audio/scripts
# Bootstrap from past transcripts: the owner is the one voice recurring across all of them.
"$SKILL/run_speakers.sh" enroll --name Alex --auto ~/transcribe-*/
# Or from clean solo clips of the owner (>= 30 s total):
"$SKILL/run_speakers.sh" enroll --name Alex --clip me1.m4a me2.m4a
```

- Stored at `~/.config/transcribe-audio/voiceprint.npz` (dir 0700, file 0600). It is **biometric data**: never commit, sync or upload it. Delete it to forget the voice; re-enroll after a model change (the loader refuses a voiceprint built with another model).
- `--auto` prints which cluster it picked per recording and its cross-recording similarity; check that the picks look like the owner before trusting it.
- Runs in a pinned uv env (`speechbrain==1.1.2`, `torch==2.8.0`, Python 3.11) — no global installs; first run downloads ~100 MB. Everything runs on-device, the cloud engine included.

### Calibration (2026-12-02, 10 of the owner's Hebrew calls, held-out)

| Case | Owner cluster | Other clusters | Gate |
|---|---|---|---|
| Owner present, clean diarization (4 calls) | 0.87–0.94 cosine | ≤0.18 | match ≥0.45, lead ≥0.10 |
| Owner absent (1 call) | — | ≤0.07 | correctly no owner |
| Scribe mixed voices (1 call) | every cluster 0.65–0.70, bimodal windows | — | per-turn fallback |

The gap is wide, so the thresholds have slack. Re-run `run_speakers.sh analyze <dirs>` after any model or preprocessing change.

**Per-turn fallback.** When Scribe smears the owner across clusters, no cluster passes the gate but many windows still match. Each turn ≥1.5 s is then matched on its own (cosine ≥0.55) and re-attributed to the owner; `speakers.json` gets `"mode": "per-turn"` and the header warns that the other labels are approximate.

## Naming other speakers (agent step, after every run)

The scripts never guess names. After a run, read `TRANSCRIPT.txt` and, for each non-owner `Speaker N`, look for evidence:

- **Self-identification:** "זאת נועה", "my name is…", "hi, it's Dana from…".
- **Direct address with an answer:** the owner says "נועה, מה דעתך?" and the very next turn, by a single speaker, answers.
- Not evidence: a name mentioned in the third person ("I talked to Dana"), or a guess from role or topic.

Record each evidenced name in `speakers.json` under `names`, then re-render:

```json
"names": {"speaker_0": {"name": "Noa", "evidence": "[00:03:12] Alex: \"נועה, מה דעתך?\" → Speaker 1 answers"}}
```
```bash
python3 "$SKILL/parse_scribe.py" ~/transcribe-X/scribe_full.json <title> he      # cloud
python3 "$SKILL/parse_scribe.py" ~/transcribe-X/local_words.json <title> he     # local
```

The renderer refuses a name without `evidence`, and refuses the owner's name for any non-owner speaker: the owner is assigned by voiceprint only. Evidenced names show up in the header legend with their quote. `names` survives a re-identify. With no evidence, a speaker stays `Speaker N`. Tell the user which names you inferred and from what.

## Meeting notes — summary, decisions, action items, chapters (agent step)

After naming speakers, write `notes.json` in the output dir and render it. Every summary point, decision and action item cites at least one turn `{"t": "HH:MM:SS", "quote": "..."}`, and the quote is copied **verbatim** from that turn. The renderer drops any item whose quote is not in that turn, so the notes cannot claim what nobody said. The shape is in the header of `scripts/notes.py`.

```bash
python3 "$SKILL/notes.py" prompt ~/transcribe-X     # extraction rules + the transcript
python3 "$SKILL/notes.py" render ~/transcribe-X     # notes.json → NOTES.md, prints rejects
```

- A **decision** is only something the speakers explicitly agreed to; a proposal is not one. An action item's `owner` is a speaker label exactly as written, or `null`.
- Write the notes in the transcript's language. Tell the user how many items were rejected and why.
- Notes are written by you, the agent; there is no local-LLM path. The transcript text already reaches Claude when you name speakers, so this adds no new exposure. Only the *audio* is kept on-device by `--engine local`.

The local path fails closed if either TXT or SRT is missing. To run the pinned public
Hebrew smoke before/after a runtime change:

```bash
~/.claude/skills/transcribe-audio/scripts/benchmark-local.sh
```

## API key (cloud) — store once in macOS Keychain

```bash
security add-generic-password -U -a "$USER" -s "ELEVENLABS_API_KEY" -w
# paste the key at the hidden prompt (never in shell history)
```
The script reads it at run time via `security find-generic-password -a "$USER" -s ELEVENLABS_API_KEY -w` — **never written to a file or env.** First read may show a macOS "Allow" prompt; click Allow.

## How it works (if running by hand)

1. **Extract** 16 kHz mono — FLAC for cloud, 16-bit WAV for whisper.cpp. (`ffmpeg -i in.mp4 -vn -ac 1 -ar 16000 -c:a flac out.flac`). 16k mono is what every ASR model wants.
2. **Validate on a 60s clip first** (cloud) — confirms key + language before the full upload.
3. **Cloud:** `POST https://api.elevenlabs.io/v1/speech-to-text` multipart: `model_id=scribe_v2`, `file=@audio.flac`, `language_code=he`, `diarize=true`. Returns JSON with word-level `start/end/speaker_id`.
4. **Local:** `whisper-cli -m <ivrit-ggml> -l he -f audio.wav -otxt -osrt -pp --vad --vad-model <silero> -vt 0.50 -vspd 250 -vsd 100 -vp 30 -vo 0.10`. The Turbo model (revision `2130c78`) and the VAD model are both pinned, downloaded atomically, and SHA-256 verified before installation. SRT cue times stay on the original timeline with VAD; `-ojf` token times do not, so never take word times from there.
5. **Identify** — `run_speakers.sh identify` (cloud) / `diarize-local` (local) embeds 3–8 s single-speaker windows per speaker and writes `speakers.json`. A failure warns loudly and leaves anonymous `Speaker N` labels.
6. **Parse** → speaker-labelled TXT + SRT via `scripts/parse_scribe.py` (one renderer for both engines).

7. **Notes** (optional) — `notes.py` validates every cited quote and renders `NOTES.md`.

Tests: `scripts/transcribe.test.sh` (stubbed contract incl. VAD/prompt, label rendering, notes evidence gate, owner gate).

## Common mistakes

- **Using vanilla Whisper for Hebrew** — the #1 trap; quality is mediocre. Use the ivrit.ai fine-tune (local) or Scribe (cloud).
- **Large-upload stall** — the Scribe call occasionally returns nothing on the first try for big files; just retry (the script retries 3×).
- **SRT words run together** — Scribe puts spaces in separate `spacing` tokens; build cues over *all* tokens, not just `type=="word"` (parse_scribe.py handles this).
- **Forgetting `-l he` locally** — the ivrit.ai fine-tune expects the language forced; auto-detect is unreliable.
- **Assuming the physically larger model is materially better** — ivrit.ai's current five-set mean WER is 8.84% for full Large versus 9.06% for Turbo, while Turbo is slightly better on WhatsApp speech. Keep Turbo as the default; `--model-path` remains available for an explicit model comparison.
- **Expecting nikud** — no ASR engine outputs vowel diacritics; that's a separate post-step (e.g. Dicta/Nakdan).
- **Trusting local labels like Scribe's** — local clustering works per whisper cue, so a cue spanning a speaker change gets one label. Use cloud when exact turn boundaries matter.
- **Naming the owner from context, or anyone from a third-person mention** — the owner comes only from the voiceprint, and other names need self-identification or answered direct address.
- **OpenAI for long multi-speaker files** — 25 MB / 25-min caps force chunking; weakest fit. Skip unless you specifically want it.
