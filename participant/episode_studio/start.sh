#!/usr/bin/env bash
# Start the independent episode services on a prepared PhyRC host.
set -euo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
account=$(id -un)
python="$root/.venv/bin/python"
test -x "$python"
test -x "$root/.runtime/codex-0.177.4/node_modules/.bin/codex"
test -f "$root/.runtime/PhyRC_Sim/Assets/Garment/Tops/Modelink/t_shirt_short.usd"
if systemctl is-active --quiet phyrc-dressing-atlas.service; then
    printf '%s\n' 'Stop the drained legacy collector before starting Episode Studio.' >&2
    exit 1
fi
if ! "$python" -c 'import aiohttp' 2>/dev/null; then
    uv pip install --python "$python" aiohttp==3.13.3
fi
if ! test -x "$HOME/.local/bin/cloudflared"; then
    staging=$(mktemp)
    trap 'unlink "$staging"' EXIT
    curl -fLsS --retry 3 https://github.com/cloudflare/cloudflared/releases/download/2026.11.2/cloudflared-linux-amd64 -o "$staging"
    printf '%s  %s\n' 56f13335143ec0e22772963290683a84a04114a35ec64cbc794a4d39ff9bb8cf "$staging" | sha256sum -c -
    install -D -m 755 "$staging" "$HOME/.local/bin/cloudflared"
fi
"$python" -c 'import aiohttp, h5py, huggingface_hub; import participant.ops.manual_episodes'
install -d -m 700 "$HOME/.config/phyrc"
if ! test -s "$HOME/.config/phyrc/episode-origin-key"; then
    (umask 077; openssl rand -hex 32 > "$HOME/.config/phyrc/episode-origin-key")
fi

write_service() {
    local name="$1"
    local description="$2"
    local command="$3"
    local dependencies="${4:-network-online.target}"
    sudo tee "/etc/systemd/system/phyrc-episode-${name}.service" >/dev/null <<UNIT
[Unit]
Description=$description
After=$dependencies
Wants=$dependencies

[Service]
User=$account
WorkingDirectory=$root
Environment=HOME=$HOME
Environment=PATH=$root/.runtime/codex-0.177.4/node_modules/.bin:$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin
ExecStart=$command
Restart=on-failure
RestartSec=3
TimeoutStopSec=120
UMask=0077

[Install]
WantedBy=multi-user.target
UNIT
}

write_service worker 'PhyRC Episode Studio simulator and command worker' "$python -u -m participant.ops.manual_episodes work" 'network-online.target docker.service'
write_service origin 'PhyRC Episode Studio authenticated HTTP origin' "$python -u -m participant.episode_studio.server"
write_service tunnel 'PhyRC Episode Studio HTTPS tunnel' "$HOME/.local/bin/cloudflared tunnel --no-autoupdate --protocol http2 --url http://127.0.0.1:8785" 'network-online.target phyrc-episode-origin.service'
write_service upload 'PhyRC Episode Studio private completed-episode backup' "$python -u -m participant.episode_studio.upload"
sudo systemctl daemon-reload
sudo systemctl enable --now phyrc-episode-worker.service phyrc-episode-origin.service phyrc-episode-tunnel.service phyrc-episode-upload.service
