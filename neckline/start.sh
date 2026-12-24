#!/usr/bin/env bash
# One checked-out revision. No publishing, submission, automatic login or host shutdown.
set -euo pipefail
umask 027
cd "$(dirname "$0")/.."
BASE="${BASE:-/data/phyrc-neckline}"
PAIR="${PAIR:-n01}"
PORT="${PORT:-8770}"
HOURS="${HOURS:-8}"
PAIRS="${PAIRS:-12}"
PY="$BASE/.venv/bin/python"
mode="${1:-prepare}"
case "$BASE" in /*) ;; *) echo 'Use an absolute BASE path' >&2; exit 2 ;; esac
case "$mode" in
  continuous) HOURS=0; PAIRS=0; mode=overnight ;;
  prepare|run|serial|rsi|overnight) ;;
  serve) exec "$PY" -m neckline.serve --base "$BASE" --port "$PORT" ;;
  status)
    if [[ -f "$BASE/night.path" ]]; then tail -n 15 "$(cat "$BASE/night.path")"; fi
    if [[ -f "$BASE/rsi/status.json" ]]; then cat "$BASE/rsi/status.json"; fi
    exit 0 ;;
  close)
    touch "$BASE/CLOSE_VIEWER"
    flock -w 5 "$BASE/night.lock" true || { echo 'Busy. The viewer will close after this campaign.'; exit 1; }
    echo 'Viewer closed.'; exit 0 ;;
  stop) touch "$BASE/STOP"; echo 'Stop requested. Remove STOP before a future campaign.'; exit 0 ;;
  *) echo 'Usage: bash neckline/start.sh [continuous|overnight|status|stop|close|rsi|prepare|run|serial|serve]' >&2; exit 2 ;;
esac
for cmd in git uv ffmpeg ffprobe nvidia-smi docker python3 curl flock; do
  command -v "$cmd" >/dev/null || { echo "Missing $cmd" >&2; exit 1; }
done
mkdir -p "$BASE"
BASE="$(cd "$BASE" && pwd -P)"
PY="$BASE/.venv/bin/python"
if [[ "$BASE/" == "$PWD/"* ]]; then echo 'Keep BASE outside the repository.' >&2; exit 2; fi
if [[ "$mode" == overnight || "$mode" == rsi ]]; then
  command -v codex >/dev/null || { echo 'Install Codex CLI first.' >&2; exit 1; }
  [[ ! -e "$BASE/STOP" ]] || { echo "Stop marker exists at $BASE/STOP"; exit 1; }
  python3 - "$PORT" "$HOURS" "$PAIRS" <<'PY'
import sys
port, hours, pairs = sys.argv[1:]
if not (1 <= int(port) <= 65535 and (
        (float(hours) == 0 and int(pairs) == 0) or
        (.01 <= float(hours) <= 24 and 1 <= int(pairs) <= 48))):
    sys.exit("Use a valid PORT, HOURS 0.01..24, PAIRS 1..48")
PY
fi
if [[ "$mode" == overnight ]]; then
  # A new session owns the job even after SSH closes. No secrets on its command line.
  if [[ ! -f "$BASE/recovery.json" ]]; then
    git show HEAD:docs/initial-experiment/cp3-dec14/latest.json >/dev/null
  fi
  export BASE PORT HOURS PAIRS
  exec python3 -m neckline.overnight
fi
exec 8>"$BASE/start.lock"
flock -n 8 || { echo 'Another setup or experiment is active.' >&2; exit 1; }
nvidia-smi --query-gpu=name,memory.total,memory.used --format=csv
docker info --format '{{.ServerVersion}}'
df -h "$BASE"
if [[ ! -x "$PY" ]]; then
  uv venv --python 3.12.16 "$BASE/.venv"
fi
uv pip install --python "$PY" -r neckline/requirements.txt
if [[ "$mode" == rsi ]]; then
  "$PY" -c 'from neckline.astra import preflight; print(preflight())'
fi
if [[ ! -f "$BASE/recovery.json" ]]; then
  "$BASE/.venv/bin/hf" auth whoami >/dev/null || {
    echo 'Private archive unavailable. Authenticate hf before launch.' >&2; exit 1; }
fi
"$PY" -m pytest -q -p no:cacheprovider neckline
"$PY" -m neckline.prepare --base "$BASE"
if [[ "$mode" == rsi ]]; then
  exec "$PY" -u -m neckline.rsi --base "$BASE" --port "$PORT" --hours "$HOURS" --pairs "$PAIRS"
fi
"$PY" -m neckline.pair --base "$BASE" --init-gallery
flags=()
case "$mode" in
  run) flags+=(--run --port "$PORT") ;;
  serial) flags+=(--run --port "$PORT" --serial) ;;
esac
exec "$PY" -m neckline.pair --base "$BASE" --pair "$PAIR" "${flags[@]}"
