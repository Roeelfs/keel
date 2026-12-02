#!/usr/bin/env bash
# transcribe.sh — extract + transcribe an audio/video file (Hebrew-optimized).
#
#   Cloud (default): ElevenLabs Scribe v2 — best Hebrew WER + native diarization.
#                    API key read from the macOS Keychain (never stored in files).
#   Local:           whisper.cpp + ivrit.ai Hebrew model — private, free, on-device;
#                    cue-level voice clustering stands in for diarization.
#   Both engines:    every turn is speaker-labelled; the enrolled owner voiceprint
#                    (run_speakers.sh enroll) turns the owner's label into "<Name> (me)".
#
# Usage:  transcribe.sh <input.(mp4|m4a|wav|mp3|...)> [options]
#   --engine cloud|local      default: cloud
#   --lang CODE               ISO language, default: he
#   --out DIR                 output dir, default: ~/transcribe-<basename>
#   --keychain-service NAME   Keychain item with the ElevenLabs key, default: ELEVENLABS_API_KEY
#   --model-id ID             Scribe model, default: scribe_v2
#   --no-diarize              disable Scribe diarization (cloud; one speaker label)
#   --speakers N              max speakers hint for Scribe (num_speakers)
#   --no-identify             skip the on-device voiceprint match
#   --no-test                 skip the 60s validation clip (cloud)
#   --model-path FILE         local ggml model (default: ~/.cache/ivrit/ggml-ivrit-v3-turbo.bin)
#   --no-vad                  local: decode silence too (default: Silero VAD skips it, ~40% faster)
#   --prompt TEXT             local: vocabulary hint (names, terms) passed to whisper --prompt
set -euo pipefail

err() { echo "✗ $*" >&2; exit 1; }
need_value() { [ $# -ge 2 ] || err "$1 requires a value"; }
SKILL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# fetch_verified URL DEST SIZE SHA256 — atomic download; installs only a size+hash match.
fetch_verified() {
  mkdir -p "$(dirname "$2")"
  local tmp="$2.partial.$$"
  trap 'rm -f "'"$tmp"'"' EXIT
  curl -L --fail -o "$tmp" "$1" || err "download failed: $1"
  [ "$(stat -f '%z' "$tmp")" = "$3" ] || err "download of $(basename "$2") has unexpected size; refusing to install"
  [ "$(shasum -a 256 "$tmp" | awk '{print $1}')" = "$4" ] \
    || err "download of $(basename "$2") failed its checksum; refusing to install"
  mv "$tmp" "$2"
  trap - EXIT
}
SPEAKERS="${TRANSCRIBE_SPEAKERS_CMD:-$SKILL_DIR/run_speakers.sh}"

[ $# -ge 1 ] || err "no input file. See header for usage."
SRC="$1"; shift
[ -f "$SRC" ] || err "not found: $SRC"

ENGINE=cloud; LANG_CODE=he; OUT=""; SVC=ELEVENLABS_API_KEY; MODEL_ID=scribe_v2
DIARIZE=true; DO_TEST=true; IDENTIFY=true; NUM_SPEAKERS=""
VAD=true; PROMPT=""
MODEL_PATH="$HOME/.cache/ivrit/ggml-ivrit-v3-turbo.bin"
IVRIT_URL="https://huggingface.co/ivrit-ai/whisper-large-v3-turbo-ggml/resolve/2130c78e4a9cb4914cc4df91a1c3031407789705/ggml-model.bin"
IVRIT_SHA256="${TRANSCRIBE_IVRIT_SHA256:-c8090411113357097bfafc2b8e228ec1639fa7f5fe4ecb5d054ac0ccef8641b1}"
IVRIT_SIZE="${TRANSCRIBE_IVRIT_SIZE:-1624555275}"
VAD_PATH="$HOME/.cache/ivrit/ggml-silero-v6.2.0.bin"
VAD_URL="https://huggingface.co/ggml-org/whisper-vad/resolve/9ffd54a1e1ee413ddf265af9913beaf518d1639b/ggml-silero-v6.2.0.bin"
VAD_SHA256="${TRANSCRIBE_VAD_SHA256:-2aa269b785eeb53a82983a20501ddf7c1d9c48e33ab63a41391ac6c9f7fb6987}"
VAD_SIZE="${TRANSCRIBE_VAD_SIZE:-885098}"
CUSTOM_MODEL=false
while [ $# -gt 0 ]; do case "$1" in
  --engine) need_value "$@"; ENGINE="$2"; shift 2;;
  --lang) need_value "$@"; LANG_CODE="$2"; shift 2;;
  --out) need_value "$@"; OUT="$2"; shift 2;;
  --keychain-service) need_value "$@"; SVC="$2"; shift 2;;
  --model-id) need_value "$@"; MODEL_ID="$2"; shift 2;;
  --no-diarize) DIARIZE=false; shift;;
  --speakers) need_value "$@"; NUM_SPEAKERS="$2"; shift 2;;
  --no-identify) IDENTIFY=false; shift;;
  --no-test) DO_TEST=false; shift;;
  --model-path) need_value "$@"; MODEL_PATH="$2"; CUSTOM_MODEL=true; shift 2;;
  --no-vad) VAD=false; shift;;
  --prompt) need_value "$@"; PROMPT="$2"; shift 2;;
  *) err "unknown option: $1";;
esac; done
[ "$ENGINE" = local ] || [ "$ENGINE" = cloud ] || err "engine must be 'local' or 'cloud': $ENGINE"

command -v ffmpeg >/dev/null || err "ffmpeg not installed (brew install ffmpeg)"
BASE="$(basename "${SRC%.*}" | tr ' /' '__')"
OUT="${OUT:-$HOME/transcribe-$BASE}"; mkdir -p "$OUT"

# --- 1. extract 16 kHz mono (FLAC for cloud upload, 16-bit WAV for whisper.cpp) ---
echo "→ extracting 16k mono audio from: $SRC"
if [ "$ENGINE" = local ]; then
  AUDIO="$OUT/audio16k.wav"
  ffmpeg -y -hide_banner -loglevel error -i "$SRC" -vn -ac 1 -ar 16000 -c:a pcm_s16le "$AUDIO"
else
  AUDIO="$OUT/audio16k.flac"
  ffmpeg -y -hide_banner -loglevel error -i "$SRC" -vn -ac 1 -ar 16000 -c:a flac "$AUDIO"
fi
echo "  $(du -h "$AUDIO" | awk '{print $1}')  $AUDIO"

# ============================ LOCAL (whisper.cpp + ivrit.ai) ============================
if [ "$ENGINE" = local ]; then
  command -v whisper-cli >/dev/null || err "whisper-cli not installed (brew install whisper-cpp)"
  if [ ! -f "$MODEL_PATH" ]; then
    echo "→ downloading ivrit.ai Hebrew model (~1.6 GB, one-time)…"
    fetch_verified "$IVRIT_URL" "$MODEL_PATH" "$IVRIT_SIZE" "$IVRIT_SHA256"
  elif [ "$CUSTOM_MODEL" = false ] && [ "$(stat -f '%z' "$MODEL_PATH")" != "$IVRIT_SIZE" ]; then
    err "cached ivrit.ai model has unexpected size; move it aside to download a verified copy"
  fi
  WHISPER_OPTS=()
  if [ "$VAD" = true ]; then
    if [ ! -f "$VAD_PATH" ]; then
      echo "→ downloading Silero VAD model (~0.9 MB, one-time)…"
      fetch_verified "$VAD_URL" "$VAD_PATH" "$VAD_SIZE" "$VAD_SHA256"
    fi
    WHISPER_OPTS+=(--vad --vad-model "$VAD_PATH" -vt 0.50 -vspd 250 -vsd 100 -vp 30 -vo 0.10)
  fi
  [ -z "$PROMPT" ] || WHISPER_OPTS+=(--prompt "$PROMPT")
  echo "→ transcribing locally (Metal, -l $LANG_CODE, VAD $VAD)…"
  whisper-cli -m "$MODEL_PATH" -l "$LANG_CODE" -f "$AUDIO" -otxt -osrt -of "$OUT/whisper_raw" -pp \
    ${WHISPER_OPTS[@]+"${WHISPER_OPTS[@]}"}
  [ -s "$OUT/whisper_raw.txt" ] || err "local transcription produced no TXT output"
  [ -s "$OUT/whisper_raw.srt" ] || err "local transcription produced no SRT output"
  echo "→ clustering voices per cue + matching the owner voiceprint…"
  [ "$IDENTIFY" = true ] || export TRANSCRIBE_VOICEPRINT=/nonexistent
  "$SPEAKERS" diarize-local --audio "$AUDIO" --srt "$OUT/whisper_raw.srt" \
    >/dev/null || err "local speaker labelling failed (raw whisper output kept: $OUT/whisper_raw.srt)"
  python3 "$SKILL_DIR/parse_scribe.py" "$OUT/local_words.json" "$BASE" "$LANG_CODE" \
    "whisper.cpp + ivrit.ai, voice-clustered"
  echo "✓ done. Outputs in: $OUT"
  printf '   %s\n' "$OUT/TRANSCRIPT.txt" "$OUT/$BASE.srt"
  exit 0
fi

# ================================ CLOUD (ElevenLabs Scribe) =============================
KEY="$(security find-generic-password -a "$USER" -s "$SVC" -w 2>/dev/null || true)"
[ -n "$KEY" ] || err "no key in Keychain item '$SVC'. Store it once with:
    security add-generic-password -U -a \"\$USER\" -s $SVC -w"

scribe() {  # scribe <infile> <outfile> -> echoes HTTP code, exit nonzero on curl error
  curl -sS --max-time 560 -X POST https://api.elevenlabs.io/v1/speech-to-text \
    -H "xi-api-key: $KEY" \
    -F "model_id=$MODEL_ID" -F "file=@$1" -F "language_code=$LANG_CODE" -F "diarize=$DIARIZE" \
    ${NUM_SPEAKERS:+-F "num_speakers=$NUM_SPEAKERS"} \
    -o "$2" -w '%{http_code}'
}

if [ "$DO_TEST" = true ]; then
  echo "→ validating on a 60s clip first (cheap)…"
  ffmpeg -y -hide_banner -loglevel error -ss 300 -t 60 -i "$AUDIO" -c:a flac "$OUT/_test60.flac" \
    || ffmpeg -y -hide_banner -loglevel error -t 60 -i "$AUDIO" -c:a flac "$OUT/_test60.flac"
  code="$(scribe "$OUT/_test60.flac" "$OUT/_test60.json" || true)"
  [ "$code" = 200 ] || err "test call failed (HTTP $code): $(head -c 300 "$OUT/_test60.json" 2>/dev/null)"
  python3 -c "import json,sys; d=json.load(open('$OUT/_test60.json')); \
    sys.exit(0 if d.get('text','').strip() else 1)" \
    || err "test returned empty text — check language/audio"
  echo "  ✓ test OK (HTTP 200, non-empty $LANG_CODE text)"
fi

echo "→ transcribing full file (large uploads can take a few minutes; retrying on stall)…"
code=""
for attempt in 1 2 3; do
  code="$(scribe "$AUDIO" "$OUT/scribe_full.json" || true)"
  [ "$code" = 200 ] && [ -s "$OUT/scribe_full.json" ] && break
  echo "  attempt $attempt failed (HTTP ${code:-none}); retrying…" >&2
  sleep 3
done
[ "$code" = 200 ] || err "transcription failed after 3 attempts (HTTP ${code:-none})"

if [ "$IDENTIFY" = true ]; then
  echo "→ matching speakers against the owner voiceprint (on-device)…"
  "$SPEAKERS" identify --scribe "$OUT/scribe_full.json" --audio "$AUDIO" >/dev/null \
    || echo "  ⚠ voiceprint match FAILED — speakers stay anonymous (Speaker N)" >&2
fi
echo "→ parsing JSON → speaker-labelled TXT + SRT…"
python3 "$SKILL_DIR/parse_scribe.py" "$OUT/scribe_full.json" "$BASE" "$LANG_CODE" "ElevenLabs $MODEL_ID"
rm -f "$OUT/_test60.flac" "$OUT/_test60.json"
echo "✓ done. Outputs in: $OUT"
printf '   %s\n' "$OUT/TRANSCRIPT.txt" "$OUT/$BASE.srt"
