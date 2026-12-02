#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TRANSCRIBE="$SCRIPT_DIR/transcribe.sh"
ROOT="$(mktemp -d "${TMPDIR:-/tmp}/transcribe-contract.XXXXXX")"
trap 'rm -rf "$ROOT"' EXIT

BIN="$ROOT/bin"
HOME_DIR="$ROOT/home with spaces"
INPUT="$ROOT/source with spaces.m4a"
CALL_LOG="$ROOT/calls.log"
mkdir -p "$BIN" "$HOME_DIR"
printf 'audio fixture\n' > "$INPUT"
export CALL_LOG

cat > "$BIN/ffmpeg" <<'STUB'
#!/usr/bin/env bash
set -euo pipefail
last=""
for arg in "$@"; do last="$arg"; done
printf 'wav\n' > "$last"
printf 'ffmpeg\t%s\n' "$*" >> "$CALL_LOG"
STUB

cat > "$BIN/whisper-cli" <<'STUB'
#!/usr/bin/env bash
set -euo pipefail
printf 'whisper-cli' >> "$CALL_LOG"
for arg in "$@"; do printf '\t%s' "$arg" >> "$CALL_LOG"; done
printf '\n' >> "$CALL_LOG"
out=""
while [ $# -gt 0 ]; do
  if [ "$1" = -of ]; then out="$2"; shift 2; else shift; fi
done
if [ "${WHISPER_STUB_MODE:-ok}" = ok ]; then
  printf 'שלום עולם\n' > "$out.txt"
  printf '1\n00:00:00,000 --> 00:00:01,000\nשלום עולם\n' > "$out.srt"
fi
STUB

cat > "$BIN/curl" <<'STUB'
#!/usr/bin/env bash
set -euo pipefail
printf 'curl\t%s\n' "$*" >> "$CALL_LOG"
out=""
while [ $# -gt 0 ]; do
  if [ "$1" = -o ]; then out="$2"; shift 2; else shift; fi
done
printf 'test-model\n' > "$out"
[ "${CURL_STUB_MODE:-ok}" = ok ] || exit 22
STUB
cat > "$BIN/speakers-stub" <<'STUB'
#!/usr/bin/env bash
set -euo pipefail
printf 'speakers\t%s\n' "$*" >> "$CALL_LOG"
srt=""
while [ $# -gt 0 ]; do
  if [ "$1" = --srt ]; then srt="$2"; shift 2; else shift; fi
done
dir="$(dirname "$srt")"
printf '{"owner":"spk_0","owner_name":"Alex","labels":{"spk_0":"Alex (me)"},"scores":{}}' > "$dir/speakers.json"
printf '{"text":"שלום עולם","words":[{"type":"word","text":"שלום עולם","start":0,"end":1,"speaker_id":"spk_0"}]}' > "$dir/local_words.json"
STUB
chmod +x "$BIN/ffmpeg" "$BIN/whisper-cli" "$BIN/curl" "$BIN/speakers-stub"

MODEL_CONTENT='test-model'
MODEL_SHA="$(printf '%s\n' "$MODEL_CONTENT" | shasum -a 256 | awk '{print $1}')"
MODEL_SIZE="$(printf '%s\n' "$MODEL_CONTENT" | wc -c | tr -d ' ')"
BASE_ENV=(
  "PATH=$BIN:/usr/bin:/bin"
  "HOME=$HOME_DIR"
  "TRANSCRIBE_IVRIT_SHA256=$MODEL_SHA"
  "TRANSCRIBE_IVRIT_SIZE=$MODEL_SIZE"
  "TRANSCRIBE_VAD_SHA256=$MODEL_SHA"
  "TRANSCRIBE_VAD_SIZE=$MODEL_SIZE"
  "TRANSCRIBE_SPEAKERS_CMD=$BIN/speakers-stub"
)

fail() { printf 'FAIL %s\n' "$*" >&2; exit 1; }
assert_contains() {
  local file="$1" text="$2"
  grep -F -- "$text" "$file" >/dev/null || fail "missing '$text' in $file"
}
run_local() {
  env "${BASE_ENV[@]}" "$TRANSCRIBE" "$INPUT" --engine local "$@"
}

# Default path: download to a temporary file, verify it, install it, and preserve spaces.
OUT1="$ROOT/out one"
run_local --out "$OUT1" >/dev/null
MODEL="$HOME_DIR/.cache/ivrit/ggml-ivrit-v3-turbo.bin"
[ -f "$MODEL" ] || fail "verified model was not installed"
[ -s "$OUT1/TRANSCRIPT.txt" ] || fail "TXT output missing"
[ -s "$OUT1/source_with_spaces.srt" ] || fail "SRT output missing"
assert_contains "$CALL_LOG" $'whisper-cli\t-m\t'"$MODEL"$'\t-l\the\t-f\t'"$OUT1/audio16k.wav"
assert_contains "$CALL_LOG" $'\t-of\t'"$OUT1/whisper_raw"
# VAD is on by default with the verified Silero model.
VAD_MODEL="$HOME_DIR/.cache/ivrit/ggml-silero-v6.2.0.bin"
[ -f "$VAD_MODEL" ] || fail "verified VAD model was not installed"
assert_contains "$CALL_LOG" $'\t--vad\t--vad-model\t'"$VAD_MODEL"
# Local path is speaker-labelled: voice clustering ran and the owner label reached both outputs.
assert_contains "$CALL_LOG" $'speakers\tdiarize-local --audio '"$OUT1/audio16k.wav"
assert_contains "$OUT1/TRANSCRIPT.txt" "Alex (me):"
assert_contains "$OUT1/source_with_spaces.srt" "Alex (me): שלום עולם"

# An installed model is reused without another network call.
: > "$CALL_LOG"
run_local --out "$ROOT/out two" >/dev/null
if grep -F $'curl\t' "$CALL_LOG" >/dev/null; then fail "existing model was downloaded again"; fi

# --no-vad drops VAD; --prompt reaches whisper verbatim.
: > "$CALL_LOG"
run_local --out "$ROOT/out novad" --no-vad --prompt "נועה, מוקד, Acme" >/dev/null
if grep -F -- '--vad' "$CALL_LOG" >/dev/null; then fail "--no-vad still passed --vad"; fi
assert_contains "$CALL_LOG" $'\t--prompt\tנועה, מוקד, Acme'

# Explicit models remain supported and bypass the publisher-specific size contract.
CUSTOM_MODEL="$ROOT/custom large model.bin"
printf 'custom\n' > "$CUSTOM_MODEL"
: > "$CALL_LOG"
run_local --model-path "$CUSTOM_MODEL" --out "$ROOT/out custom" >/dev/null
assert_contains "$CALL_LOG" $'whisper-cli\t-m\t'"$CUSTOM_MODEL"

# A failed/corrupt download never becomes the live model and leaves no partial file.
rm -f "$MODEL"
if CURL_STUB_MODE=fail run_local --out "$ROOT/out failed" >/dev/null 2>&1; then
  fail "failed download returned success"
fi
[ ! -e "$MODEL" ] || fail "failed download became the live model"
if find "$(dirname "$MODEL")" -name '*.partial.*' -print -quit | grep -q .; then
  fail "failed download left a partial model"
fi

BAD_SHA=0000000000000000000000000000000000000000000000000000000000000000
if env "PATH=$BIN:/usr/bin:/bin" "HOME=$HOME_DIR" \
  "TRANSCRIBE_IVRIT_SHA256=$BAD_SHA" "TRANSCRIBE_IVRIT_SIZE=$MODEL_SIZE" \
  "$TRANSCRIBE" "$INPUT" --engine local --out "$ROOT/out corrupt" >/dev/null 2>&1; then
  fail "checksum mismatch returned success"
fi
[ ! -e "$MODEL" ] || fail "checksum mismatch became the live model"

# Exit-zero inference without both deliverables is a hard failure.
printf '%s\n' "$MODEL_CONTENT" > "$MODEL"
if WHISPER_STUB_MODE=no-output run_local --out "$ROOT/out empty" >/dev/null 2>&1; then
  fail "missing transcript outputs returned success"
fi

if env "${BASE_ENV[@]}" "$TRANSCRIBE" "$INPUT" --engine local --out >/dev/null 2>&1; then
  fail "missing option value returned success"
fi
if env "${BASE_ENV[@]}" "$TRANSCRIBE" "$INPUT" --engine mystery >/dev/null 2>&1; then
  fail "unknown engine returned success"
fi

printf 'PASS transcribe local contract (11 cases)\n'
python3 "$SCRIPT_DIR/test_labels.py"
python3 "$SCRIPT_DIR/test_notes.py"
uv run -q --no-project --with "numpy<3" python "$SCRIPT_DIR/test_decide.py"
