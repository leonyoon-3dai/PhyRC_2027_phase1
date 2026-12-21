#!/usr/bin/env bash
# Run from a checked-out commit. No submission, publishing or automatic retry.
set -euo pipefail
umask 027
cd "$(dirname "$0")/.."
BASE="${BASE:-/data/phyrc-neckline}"
PAIR="${PAIR:-n01}"
PORT="${PORT:-8770}"
PY="$BASE/.venv/bin/python"
case "${1:-prepare}" in
  prepare|run|serial) ;;
  serve) exec "$PY" -m neckline.serve --base "$BASE" --port "$PORT" ;;
  *) echo 'Usage: bash neckline/start.sh [prepare|run|serial|serve]' >&2; exit 2 ;;
esac
case "$BASE" in /*) ;; *) echo 'Use an absolute BASE path' >&2; exit 2 ;; esac
for cmd in git uv ffmpeg ffprobe nvidia-smi docker python3 curl flock; do
  command -v "$cmd" >/dev/null || { echo "Missing $cmd" >&2; exit 1; }
done
mkdir -p "$BASE"
nvidia-smi --query-gpu=name,memory.total,memory.used --format=csv
docker info --format '{{.ServerVersion}}'
df -h "$BASE"
if [[ ! -x "$PY" ]]; then
  uv venv --python 3.12.16 "$BASE/.venv"
fi
uv pip install --python "$PY" -r neckline/requirements.txt
"$PY" -m pytest -q -p no:cacheprovider neckline
if [[ ! -f "$BASE/recovery.json" ]]; then
  "$BASE/.venv/bin/hf" auth whoami || "$BASE/.venv/bin/hf" auth login
fi
"$PY" -m neckline.prepare --base "$BASE"
"$PY" -m neckline.pair --base "$BASE" --init-gallery
flags=()
case "${1:-prepare}" in
  run) flags+=(--run --port "$PORT") ;;
  serial) flags+=(--run --port "$PORT" --serial) ;;
esac
exec "$PY" -m neckline.pair --base "$BASE" --pair "$PAIR" "${flags[@]}"
