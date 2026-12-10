#!/usr/bin/env bash
# Hourly snapshots while the December 2026 challenge is active. Keep all other cron jobs.
set -euo pipefail
umask 077
project=$(cd "$(dirname "$0")/../.." && pwd)
work=/data/phyrc-continuity
python="$project/.venv/bin/python"
marker='# PhyRC initial experiment recovery snapshots'
case "${1:-run}" in
  install)
    mkdir -p "$work"
    table=$(mktemp)
    trap 'rm -f "$table"' EXIT
    crontab -l > "$table" 2>/dev/null || { test ! -s "$table" || exit 1; }
    if ! grep -Fq "$marker" "$table"; then
      echo "21 * * * * /bin/bash $project/participant/initial_experiment/backup_timer.sh run >> $work/hourly.log 2>&1 $marker" >> "$table"
      crontab "$table"
    fi
    ;;
  run)
    day=$(TZ=Asia/Seoul date +%Y%m%d)
    [[ "$day" < 20261210 || "$day" > 20261216 ]] && exit 0
    cd "$project"
    mkdir -p "$work"
    exec 9>"$work/hourly.lock"
    flock -n 9 || exit 0
    # A previous verified snapshot stays available until the new readback succeeds.
    exec nice -n 12 ionice -c2 -n7 "$python" -m participant.initial_experiment.continuity_snapshot backup --retry-pending --work "$work"
    ;;
  *) echo 'Use install or run' >&2; exit 2 ;;
esac
