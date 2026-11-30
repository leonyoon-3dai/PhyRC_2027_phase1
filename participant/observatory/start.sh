#!/usr/bin/env bash
# Install loopback display services and preserve the machine's existing origin key.
set -euo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
account=$(id -un)
bin_dir="$HOME/.local/bin"
if ! test -x "$root/.runtime/observatory-venv/bin/python"; then
    uv venv --python 3.12 "$root/.runtime/observatory-venv"
fi
uv pip install --python "$root/.runtime/observatory-venv/bin/python" aiohttp==3.13.3
install -d -m 700 "$HOME/.config/phyrc"
if ! test -s "$HOME/.config/phyrc/origin-key"; then
    (umask 077; openssl rand -hex 32 > "$HOME/.config/phyrc/origin-key")
fi
if ! test -x "$bin_dir/cloudflared"; then
    install -d "$bin_dir"
    tmp=$(mktemp)
    trap 'rm -f "$tmp"' EXIT
    curl -fLsS --retry 3 https://github.com/cloudflare/cloudflared/releases/download/2026.11.2/cloudflared-linux-amd64 -o "$tmp"
    echo "56f13335143ec0e22772963290683a84a04114a35ec64cbc794a4d39ff9bb8cf  $tmp" | sha256sum -c -
    install -m 755 "$tmp" "$bin_dir/cloudflared"
fi
sudo tee /etc/systemd/system/phyrc-atlas-origin.service >/dev/null <<UNIT
[Unit]
Description=PhyRC read-only display origin
After=network-online.target
[Service]
User=$account
WorkingDirectory=$root
Environment=HOME=$HOME
ExecStart="$root/.runtime/observatory-venv/bin/python" "$root/participant/observatory/server.py"
Restart=always
RestartSec=3
UMask=0077
[Install]
WantedBy=multi-user.target
UNIT
sudo tee /etc/systemd/system/phyrc-atlas-tunnel.service >/dev/null <<UNIT
[Unit]
Description=PhyRC HTTPS transport for the read-only display
After=network-online.target phyrc-atlas-origin.service
Wants=network-online.target phyrc-atlas-origin.service
[Service]
User=$account
Environment=HOME=$HOME
ExecStart="$bin_dir/cloudflared" tunnel --no-autoupdate --protocol http2 --url http://127.0.0.1:8775
Restart=always
RestartSec=3
[Install]
WantedBy=multi-user.target
UNIT
sudo systemctl daemon-reload
sudo systemctl enable /etc/systemd/system/phyrc-atlas-origin.service /etc/systemd/system/phyrc-atlas-tunnel.service
sudo systemctl start phyrc-atlas-origin.service phyrc-atlas-tunnel.service
