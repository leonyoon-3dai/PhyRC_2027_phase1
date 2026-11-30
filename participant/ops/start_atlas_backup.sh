#!/usr/bin/env bash
# Periodically publish private snapshots while the campaign runs or is paused.
set -euo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
test -x "$root/.venv/bin/python"
"$root/.venv/bin/python" -c 'import huggingface_hub'
hf auth whoami >/dev/null
sudo tee /etc/systemd/system/phyrc-atlas-backup.service >/dev/null <<UNIT
[Unit]
Description=PhyRC Atlas private dataset backup
After=network-online.target
Wants=network-online.target

[Service]
User=$(id -un)
WorkingDirectory=$root
Environment=HOME=$HOME
Environment=PATH=$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin
ExecStart="$root/.venv/bin/python" -u "$root/scripts/atlas_backup.py" watch
Restart=always
RestartSec=30
TimeoutStopSec=180
Nice=10
IOSchedulingClass=best-effort
IOSchedulingPriority=7
UMask=0077

[Install]
WantedBy=multi-user.target
UNIT
sudo systemctl daemon-reload
sudo systemctl enable --now phyrc-atlas-backup.service
