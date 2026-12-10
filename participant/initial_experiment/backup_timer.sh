#!/usr/bin/env bash
# Hourly snapshots while the December 2026 challenge is active. Keep all other cron jobs.
set -euo pipefail
umask 077
project=$(cd "$(dirname "$0")/../.." && pwd)
work=/data/phyrc-continuity
python="$project/.venv/bin/python"
marker='# PhyRC initial experiment recovery snapshots'
model_marker='# PhyRC newly completed model backup'
case "${1:-run}" in
  install)
    mkdir -p "$work"
    table=$(mktemp)
    trap 'rm -f "$table"' EXIT
    crontab -l > "$table" 2>/dev/null || { test ! -s "$table" || exit 1; }
    if ! grep -Fq "$marker" "$table"; then
      echo "21 * * * * /bin/bash $project/participant/initial_experiment/backup_timer.sh run >> $work/hourly.log 2>&1 $marker" >> "$table"
    fi
    if ! grep -Fq "$model_marker" "$table"; then
      echo "*/5 * * * * /bin/bash $project/participant/initial_experiment/backup_timer.sh model >> $work/hourly.log 2>&1 $model_marker" >> "$table"
    fi
    crontab "$table"
    ;;
  run|model)
    day=$(TZ=Asia/Seoul date +%Y%m%d)
    [[ "$day" < 20261210 || "$day" > 20261216 ]] && exit 0
    cd "$project"
    mkdir -p "$work"
    exec 9>"$work/hourly.lock"
    flock -n 9 || exit 0
    if [[ "${1:-run}" == model ]]; then
      # Wait for the initial baseline. The seal check itself reads only small sidecars.
      [[ -f "$work/published-models" ]] || exit 0
      shopt -s nullglob
      marks=(/data/phyrc-initial/bundle-[AB]-*.zip.sha256)
      [[ ${#marks[@]} -gt 0 ]] || exit 0
      if cmp -s "$work/published-models" <(LC_ALL=C cat "${marks[@]}"); then exit 0; fi
      exec nice -n 12 ionice -c2 -n7 "$python" -m participant.initial_experiment.continuity_snapshot backup --work "$work"
    fi
    # A previous verified snapshot stays available until the new readback succeeds.
    exec nice -n 12 ionice -c2 -n7 "$python" -m participant.initial_experiment.continuity_snapshot backup --retry-pending --work "$work"
    ;;
  *) echo 'Use install, run or model' >&2; exit 2 ;;
esac
