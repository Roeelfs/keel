#!/usr/bin/env bash
set -euo pipefail

err() { echo "ERROR $*" >&2; exit 1; }
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MANIFEST="$SCRIPT_DIR/../benchmarks/hebrew-kan-10.json"
MODEL_PATH="$HOME/.cache/ivrit/ggml-ivrit-v3-turbo.bin"
FETCH_ONLY=false
KEEP=false

while [ $# -gt 0 ]; do
  case "$1" in
    --model-path) [ $# -ge 2 ] || err "--model-path requires a value"; MODEL_PATH="$2"; shift 2;;
    --fetch-only) FETCH_ONLY=true; shift;;
    --keep) KEEP=true; shift;;
    *) err "unknown option: $1";;
  esac
done

for command in curl ffmpeg jq shasum; do
  command -v "$command" >/dev/null || err "$command is required"
done
[ "$FETCH_ONLY" = true ] || command -v whisper-cli >/dev/null || err "whisper-cli is required"
[ "$FETCH_ONLY" = true ] || [ -f "$MODEL_PATH" ] || err "model not found: $MODEL_PATH"

work="$(mktemp -d "${TMPDIR:-/tmp}/whisper-benchmark.XXXXXX")"
cleanup() { [ "$KEEP" = true ] || rm -rf "$work"; }
trap cleanup EXIT

dataset="$(jq -r .dataset "$MANIFEST")"
revision="$(jq -r .revision "$MANIFEST")"
config="$(jq -r .config "$MANIFEST")"
split="$(jq -r .split "$MANIFEST")"
offset="$(jq -r .offset "$MANIFEST")"
length="$(jq -r .length "$MANIFEST")"
api="https://datasets-server.huggingface.co/rows?dataset=$(printf '%s' "$dataset" | sed 's|/|%2F|g')&config=$config&split=$split&offset=$offset&length=$length&revision=$revision"

echo "-> fetching pinned $dataset@$revision rows $offset..$((offset + length - 1))"
curl -fsSL "$api" -o "$work/rows.json"
[ "$(jq '.rows | length' "$work/rows.json")" = "$length" ] || err "dataset API returned the wrong row count"

: > "$work/concat.txt"
: > "$work/reference.txt"
for i in $(seq 0 $((length - 1))); do
  url="$(jq -r --argjson i "$i" '.rows[$i].row.audio[0].src' "$work/rows.json")"
  reference="$(jq -r --argjson i "$i" '.rows[$i].row.sentence' "$work/rows.json")"
  expected_reference="$(jq -r --argjson i "$i" '.rows[$i].reference' "$MANIFEST")"
  expected_sha="$(jq -r --argjson i "$i" '.rows[$i].sha256' "$MANIFEST")"
  [ "$reference" = "$expected_reference" ] || err "reference drift at row $i"
  case "$url" in *"/$revision/"*) ;; *) err "row $i URL is not pinned to the requested revision";; esac
  curl -fsSL "$url" -o "$work/$i.wav"
  actual_sha="$(shasum -a 256 "$work/$i.wav" | awk '{print $1}')"
  [ "$actual_sha" = "$expected_sha" ] || err "audio checksum drift at row $i"
  printf "file '%s/%s.wav'\n" "$work" "$i" >> "$work/concat.txt"
  printf '%s\n' "$reference" >> "$work/reference.txt"
done

ffmpeg -y -hide_banner -loglevel error -f concat -safe 0 -i "$work/concat.txt" \
  -ac 1 -ar 16000 -c:a pcm_s16le "$work/hebrew10.wav"
combined_sha="$(shasum -a 256 "$work/hebrew10.wav" | awk '{print $1}')"
expected_combined="$(jq -r .combined_wav_sha256 "$MANIFEST")"
[ "$combined_sha" = "$expected_combined" ] || err "combined fixture checksum drift"

if [ "$FETCH_ONLY" = true ]; then
  echo "PASS fixture: $combined_sha"
  [ "$KEEP" = true ] && echo "kept: $work"
  exit 0
fi

echo "-> running local Hebrew smoke"
/usr/bin/time -p whisper-cli -m "$MODEL_PATH" -l he -f "$work/hebrew10.wav" \
  -otxt -osrt -of "$work/transcript" -pp 2> "$work/timing-and-runtime.log"
[ -s "$work/transcript.txt" ] || err "benchmark produced no TXT"
[ -s "$work/transcript.srt" ] || err "benchmark produced no SRT"

echo "PASS fixture=$combined_sha"
echo "     txt=$(shasum -a 256 "$work/transcript.txt" | awk '{print $1}')"
echo "     srt=$(shasum -a 256 "$work/transcript.srt" | awk '{print $1}')"
tail -3 "$work/timing-and-runtime.log" | sed 's/^/     /'
if [ "$KEEP" = true ]; then
  echo "kept: $work"
fi
