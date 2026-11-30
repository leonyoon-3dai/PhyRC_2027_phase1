#!/usr/bin/env bash
# Install the independent closed-run publisher and its owner-only Site credential.
set -euo pipefail
if [[ $# -gt 1 || ${1:-} != "" && ${1:-} != "--set-token" ]]; then
    echo "Usage: $0 [--set-token]" >&2
    exit 2
fi

root=$(cd "$(dirname "$0")/../.." && pwd)
test -x "$root/.venv/bin/python"
test -f "$root/participant/ops/watch_atlas_gallery.py"
command -v ffmpeg >/dev/null
command -v ffprobe >/dev/null
secret=/etc/phyrc-atlas/gallery-site-token
if [[ ${1:-} == --set-token ]] || ! sudo test -s "$secret"; then
    sudo install -d -m 0700 -o root -g root /etc/phyrc-atlas
    sudo /usr/bin/python3 -c '
import getpass, os, sys, tempfile
from pathlib import Path
if not sys.stdin.isatty():
    sys.exit("Open a terminal to enter the owner Site token.")
token = getpass.getpass("Owner Site token: ")
if not token or not all(33 <= ord(c) <= 126 for c in token):
    sys.exit("Invalid token.")
path = Path(sys.argv[1])
with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as out:
    out.write(token + "\n")
    out.flush()
    os.fsync(out.fileno())
os.replace(out.name, path)
' "$secret"
fi

sudo tee /etc/systemd/system/phyrc-atlas-gallery.service >/dev/null <<UNIT
[Unit]
Description=PhyRC Atlas private closed-demonstration gallery
Wants=network-online.target
After=network-online.target

[Service]
User=$(id -un)
WorkingDirectory=$root
LoadCredential=atlas-site-token:$secret
ExecStart="$root/.venv/bin/python" -u "$root/participant/ops/watch_atlas_gallery.py" --token-file "\${CREDENTIALS_DIRECTORY}/atlas-site-token"
Restart=on-failure
RestartSec=15
Nice=10
IOSchedulingClass=best-effort
IOSchedulingPriority=7
UMask=0077

[Install]
WantedBy=multi-user.target
UNIT
sudo systemctl daemon-reload
sudo systemctl enable phyrc-atlas-gallery.service
sudo systemctl restart phyrc-atlas-gallery.service
