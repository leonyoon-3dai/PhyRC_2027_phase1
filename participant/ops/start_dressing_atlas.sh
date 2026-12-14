#!/usr/bin/env bash
# Install the collection supervisor on this GPU host and resume its durable ledger.
set -euo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
user=$(id -un)
test -x "$root/.venv/bin/python"
test -x "$root/.runtime/codex-0.177.4/node_modules/.bin/codex"
test -f "$root/.runtime/PhyRC_Sim/Assets/Garment/Tops/Modelink/t_shirt_short.usd"
test -r "$HOME/.codex/auth.json"
sudo tee /etc/systemd/system/phyrc-dressing-atlas.service >/dev/null <<UNIT
[Unit]
Description=PhyRC Dressing Atlas dual-lane collection supervisor
Requires=docker.service
After=docker.service network-online.target
Wants=network-online.target

[Service]
User=$user
WorkingDirectory=$root
Environment=HOME=$HOME
Environment=PATH=$root/.runtime/codex-0.177.4/node_modules/.bin:$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin
ExecStart="$root/.venv/bin/python" -u "$root/participant/ops/dressing_atlas.py"
Restart=on-failure
RestartSec=15
TimeoutStopSec=240
UMask=0027

[Install]
WantedBy=multi-user.target
UNIT
sudo systemctl daemon-reload
sudo systemctl enable --now phyrc-dressing-atlas.service
