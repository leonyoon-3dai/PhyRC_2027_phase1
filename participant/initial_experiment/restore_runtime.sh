#!/usr/bin/env bash
# Prepare pinned dependencies after materializing a verified private snapshot under /data.
set -euo pipefail
repo=/home/shadeform/PhyRC_2027_phase1
run=/data/phyrc-initial
locks="$run/continuity-runtime"
cd "$repo"
python3 - "$locks" <<'PY'
import hashlib, json, pathlib, sys
d=pathlib.Path(sys.argv[1])
runtime=json.loads((d/'runtime.json').read_bytes())
boot=hashlib.sha256(pathlib.Path('/proc/sys/kernel/random/boot_id').read_bytes().strip()).hexdigest()
source=pathlib.Path('/data/runtime/state.json')
source_boot=json.loads(source.read_bytes())['boot_id_sha256'] if source.is_file() else runtime['source_boot_sha256']
if source_boot == boot:
    sys.exit('This is the source boot. Runtime restoration is for a fresh host.')
for name,v in runtime['python'].items():
    if hashlib.sha256((d/f'{name}.requirements.txt').read_bytes()).hexdigest()!=v['sha256']:
        sys.exit(f'Changed environment lock: {name}')
PY
if pgrep -f '[p]articipant.initial_experiment.trial|[r]un-A-stages.sh|[r]ound-transition/advance.py|[r]esume-A-pi05-9600/resume.py' >/dev/null; then
  echo 'Experiment processes are running on this host; use clean_host status.' >&2
  exit 1
fi
# The video publishers open this exact Korean font by path. Older snapshots
# predate the two-file asset and can fetch the same licensed upstream revision.
python3 - "$locks/presentation-font.zip" "$HOME/.local/share/fonts" <<'MEDIA_FONT'
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen
from zipfile import ZipFile
import sys

archive, dest = map(Path, sys.argv[1:])
upstream = "https://raw.githubusercontent.com/notofonts/noto-cjk/f8d157532fbfaeda587e826d4cd5b21a49186f7c/Sans/"
members = [
    ("NotoSansKR.ttf", "phyrc-NotoSansKR.ttf", "Variable/TTF/Subset/NotoSansKR-VF.ttf",
     "9e1d729e7e2b36f9ef439da102f8c134c10aabe46f1c843bf0aca5c043b86f76"),
    ("OFL.txt", "phyrc-NotoSansKR-OFL.txt", "LICENSE",
     "6a73f9541c2de74158c0e7cf6b0a58ef774f5a780bf191f2d7ec9cc53efe2bf2"),
]
assets = {}
if archive.is_file():
    with ZipFile(archive) as z:
        for name, _, _, _ in members:
            assets[name] = z.read(name)
dest.mkdir(parents=True, exist_ok=True)
for name, installed, source, expected in members:
    target = dest / installed
    if target.is_file() and sha256(target.read_bytes()).hexdigest() == expected:
        continue
    if name in assets:
        data = assets[name]
    else:
        with urlopen(upstream + source, timeout=45) as response:
            data = response.read()
    if sha256(data).hexdigest() != expected:
        sys.exit(f"Changed media asset: {name}")
    with NamedTemporaryFile(dir=dest, delete=False) as f:
        f.write(data)
    tmp = Path(f.name)
    tmp.chmod(0o644)
    tmp.replace(target)
MEDIA_FONT
# Keep the installed recovery CLI and its Git branch intact. Read scientific
# file contents from their immutable Git objects, then install the private overlay.
python3 - <<'PIN_PROJECT'
import hashlib, json, os, pathlib, stat, subprocess, tempfile
root=pathlib.Path.cwd()
data=pathlib.Path('/data')
state=json.loads((data/'runtime/state.json').read_bytes())
revision=state['project_commit']
def git(*args,check=True):
    return subprocess.run(['git',*args],capture_output=True,check=check)
def content(path):
    return path.read_bytes() if path.is_file() else None
if git('remote','get-url','origin').stdout.strip()!=b'https://github.com/leonyoon-3dai/PhyRC_2027_phase1.git':
    raise SystemExit('Unexpected project checkout')
if git('cat-file','-e',revision+'^{commit}',check=False).returncode:
    git('fetch','--quiet','origin',revision)
tooling=git('rev-parse','HEAD').stdout.decode().strip()
base='participant/initial_experiment/'
tools={base+s for s in ('continuity.py','continuity_snapshot.py','freeze_model.py','clean_host.py','restore_runtime.sh','backup_timer.sh')}
# This downloader can accept the backup's pinned inventory on the restored host.
tools.add('participant/table_pickup_pilot/vla_assets.py')
allowed={base+'trial.py',base+'late_start.py','participant/table_pickup_pilot/eval_isaac.py'}
overlay=data/'project-overlay'
private={str(f.relative_to(overlay)):f for f in overlay.rglob('*') if f.is_file()}
if set(private)!=allowed:
    raise SystemExit('Unexpected project overlay file set')
expected_overlay=state.get('project_overlay_sha256')
if expected_overlay is not None and {k:hashlib.sha256(p.read_bytes()).hexdigest() for k,p in private.items()}!=expected_overlay:
    raise SystemExit('Restored project overlay differs from the frozen snapshot manifest')
changed=set(os.fsdecode(p) for p in git('diff','--no-renames','--name-only','-z',revision,tooling,'--','participant','src','config','scripts').stdout.split(b'\0') if p)
plan={}
for rel in sorted((changed-tools)|allowed):
    p=root/rel
    old=git('ls-tree',revision,'--',rel).stdout
    mode=old.split()[0] if old else None
    if p.is_symlink() or (mode and mode not in (b'100644',b'100755')):
        raise SystemExit(f'Unexpected non-file source: {rel}')
    wanted=private[rel].read_bytes() if rel in private else (git('show',revision+':'+rel).stdout if mode else None)
    current=content(p)
    if current!=wanted:
        tracked=git('show','HEAD:'+rel,check=False)
        if current!=(tracked.stdout if tracked.returncode==0 else None):
            raise SystemExit(f'Unexpected local changes at {rel}')
    plan[rel]=(wanted,mode)
for rel,(wanted,mode) in plan.items():
    p=root/rel
    if wanted==content(p):
        continue
    if wanted is None:
        # The current commit still retains the file for the tooling checkout.
        p.unlink()
    else:
        p.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=p.parent,delete=False) as h:
            h.write(wanted)
            name=h.name
        os.chmod(name,0o755 if mode==b'100755' else 0o644)
        os.replace(name,p)
report={'scientific_commit':revision,'tooling_commit':tooling,'applied_sha256':{p:hashlib.sha256(v).hexdigest() if v is not None else None for p,(v,_) in plan.items()}}
out=data/'phyrc-initial/continuity-runtime/project-source.json'
out.write_text(json.dumps(report,indent=2)+'\n')
PIN_PROJECT
command -v uv >/dev/null
command -v docker >/dev/null
command -v npm >/dev/null
cp3=2d949c3addc9c224342bf4b9cafbf164d4dcc4cb
openpi=215abfb217dbac7d5f1273282331b9b1866c0479
image_archive=/data/runtime/cp3-images.tar.zst
if ! python3 - "$locks/runtime.json" <<'PY'
import json, subprocess,sys
for tag,target in json.load(open(sys.argv[1]))['images'].items():
    p=subprocess.run(['docker','image','inspect','--format','{{.Id}}',tag],capture_output=True,text=True)
    if p.stdout.strip()!=target:sys.exit(1)
PY
then
  test -s "$image_archive"
  zstd -dc "$image_archive" | docker load
fi
actor_image='python:3.12-slim@sha256:4840d514c583a4d3d8cad3940e68dee6f0f6f3635c12fcd0a3d74c21a5b93a54'
docker image inspect "$actor_image" >/dev/null 2>&1 || docker pull "$actor_image"
checkout() {
  local dst=$1 url=$2 revision=$3
  mkdir -p "$dst"
  if [[ ! -d "$dst/.git" ]]; then
    git -C "$dst" init -q
    git -C "$dst" remote add origin "$url"
  fi
  test "$(git -C "$dst" remote get-url origin)" = "$url"
  if git -C "$dst" rev-parse --verify HEAD >/dev/null 2>&1; then
    test "$(git -C "$dst" rev-parse HEAD)" = "$revision"
  else
    git -C "$dst" fetch --depth=1 origin "$revision"
    GIT_LFS_SKIP_SMUDGE=1 git -C "$dst" checkout --detach "$revision"
  fi
  test -z "$(git -C "$dst" status --porcelain --untracked-files=no)"
}
for lane in /data/phyrc-cp3 /data/phyrc-cp3-secondary /data/phyrc-cp3-fixtures; do
  checkout "$lane" https://github.com/rirolab/PhyRC_2027_Challenge.git "$cp3"
  # The official container runs as uid 1234 with the host user's primary gid.
  chmod g+rx "$lane"
  for d in "$lane/output" "$lane/participant"; do
    if [[ -d "$d" ]]; then chmod -R g+rwX "$d"; fi
  done
  if [[ -d "$lane/assets/downloads" ]]; then chmod -R g+rX "$lane/assets"; fi
  "$lane/run.sh" prepare
done
checkout "$run/openpi" https://github.com/Physical-Intelligence/openpi.git "$openpi"
uv python install 3.11.18 3.12.16
install_env() {
  local name=$1 dir=$2
  if [[ ! -x "$dir/bin/python" ]]; then uv venv --python 3.12.16 "$dir"; fi
  if [[ "$name" == cache ]]; then
    local pins
    pins=$(mktemp)
    awk '!/^torch==/' "$locks/cache.requirements.txt" > "$pins"
    uv pip install --python "$dir/bin/python" --no-deps -r "$pins"
    rm "$pins"
    uv pip install --python "$dir/bin/python" --no-deps --index-url https://download.pytorch.org/whl/cpu 'torch==2.8.0+cpu'
  else
    uv pip install --python "$dir/bin/python" --no-deps -r "$locks/$name.requirements.txt"
  fi
}
install_env repo "$repo/.venv"
install_env cache "$run/cache-env"
install_env smol "$run/env-smol"
install_env pose "$run/formal-fixtures/pose-env"
(cd "$run/openpi" && GIT_LFS_SKIP_SMUDGE=1 uv sync --frozen --no-dev --python 3.11.18)
uv pip install --python "$run/openpi/.venv/bin/python" --no-deps 'h5py==3.12.1'
(cd "$run/actor" && npm ci --ignore-scripts)
"$run/actor/node_modules/.bin/codex" --version
for db in "$run/publication/git" "$run/paired-publication/git"; do
  if [[ ! -f "$db/HEAD" ]]; then git init --bare -q "$db"; fi
  if ! git --git-dir="$db" remote get-url origin >/dev/null 2>&1; then
    git --git-dir="$db" remote add origin https://github.com/leonyoon-3dai/PhyRC_2027_phase1.git
  fi
  test "$(git --git-dir="$db" remote get-url origin)" = https://github.com/leonyoon-3dai/PhyRC_2027_phase1.git
done
