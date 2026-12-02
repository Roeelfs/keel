#!/usr/bin/env bash
# run_speakers.sh — run speakers.py in a pinned, uv-isolated env (no global installs).
# First run downloads torch + the ECAPA checkpoint (~100 MB model, cached).
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
UV="$(command -v uv || echo /opt/homebrew/bin/uv)"
PY="${TRANSCRIBE_PYTHON:-/opt/homebrew/bin/python3.11}"
[ -x "$UV" ] || { echo "✗ uv not installed (brew install uv)" >&2; exit 1; }
[ -x "$PY" ] || { echo "✗ $PY missing (brew install python@3.11) or set TRANSCRIBE_PYTHON" >&2; exit 1; }
export HF_HUB_DISABLE_TELEMETRY=1 PYTHONWARNINGS=ignore
exec "$UV" run -q --no-project --python "$PY" \
  --with 'speechbrain==1.1.2' --with 'torch==2.8.0' --with 'torchaudio==2.8.0' \
  --with 'numpy<3' \
  python "$DIR/speakers.py" "$@"
