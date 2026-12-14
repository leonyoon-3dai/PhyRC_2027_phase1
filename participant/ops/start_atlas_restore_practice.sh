#!/usr/bin/env bash
# Install a single-flight, unscored checkpoint verification timer on the GPU host.
set -euo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
test -x "$root/.venv/bin/python"
test -x "$root/.runtime/codex-0.177.4/node_modules/.bin/codex"
test -r "$HOME/.codex/auth.json"
sudo tee /etc/systemd/system/phyrc-atlas-restore-practice.service >/dev/null <<UNIT
[Unit]
Description=Verify one unscored PhyRC Atlas milestone in an isolated GPU lane
Requires=docker.service
After=docker.service network-online.target
Wants=network-online.target

[Service]
Type=oneshot
User=$(id -un)
WorkingDirectory=$root
Environment=HOME=$HOME
Environment=PATH=$root/.runtime/codex-0.177.4/node_modules/.bin:$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin
Environment=PYTHONPATH=.:src/PhyRC_Sim
ExecStart="$root/.venv/bin/python" -u -m participant.ops.atlas_restore_practice --next
Nice=10
IOSchedulingClass=best-effort
IOSchedulingPriority=7
TimeoutStartSec=35min
TimeoutStopSec=180
UMask=0027
UNIT
sudo tee /etc/systemd/system/phyrc-atlas-restore-practice.timer >/dev/null <<'UNIT'
[Unit]
Description=Check for new PhyRC Atlas practice slots

[Timer]
OnBootSec=2min
OnUnitInactiveSec=2min
AccuracySec=10s

[Install]
WantedBy=timers.target
UNIT
sudo systemctl daemon-reload
sudo systemctl enable --now phyrc-atlas-restore-practice.timer
