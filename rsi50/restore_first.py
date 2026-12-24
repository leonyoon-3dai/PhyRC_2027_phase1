"""Recover the 2026-12-24 base into an empty location. Never start services."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile

REPO = "leonayoon/phyrc-2027-rsi-recovery-20261224"
PIN = "e69d7bf3b93b5ebd8f7c47f5886ccd537b9b22b252f78ea77331976507584278"


def require(ok, why):
    if not ok:
        raise ValueError(why)


def unpack(volume, dest):
    # Only regular files are present in the signed-off inventory.
    count = 0
    # Hub snapshots normally link to a cache blob. zstd skips symlinks passed
    # by name, so read the verified volume through a file descriptor instead.
    with volume.open("rb") as source, subprocess.Popen(
            ["zstd", "-dc"], stdin=source, stdout=subprocess.PIPE) as proc:
        with proc.stdout as raw, tarfile.open(fileobj=raw, mode="r|", bufsize=1024*1024) as archive:
            for info in archive:
                name = Path(info.name)
                require(info.isfile() and not name.is_absolute() and ".." not in name.parts,
                        f"Unsafe archive member {name}")
                target = dest / name
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.extractfile(info) as src, target.open("xb") as out:
                    shutil.copyfileobj(src, out, length=1024*1024)
                target.chmod(info.mode & 0o750)
                count += 1
            while raw.read(1024*1024):
                pass
        require(proc.wait() == 0, f"Decompression failed {volume}")
    return count


def fetcher(local):
    if local:
        return lambda name: local / name
    from huggingface_hub import HfApi, hf_hub_download
    rev = HfApi(token=False).dataset_info(REPO).sha
    print("HF revision", rev)
    def fetch(name):
        return Path(hf_hub_download(REPO, name, revision=rev, repo_type="dataset", token=False))
    return fetch


def restore(dest, local=None):
    dest = dest.absolute()
    require(not dest.is_symlink() and (not dest.exists() or (dest.is_dir() and not any(dest.iterdir()))),
            f"Choose an empty destination {dest}")
    dest.parent.mkdir(exist_ok=True, parents=True)
    fetch = fetcher(local)
    raw = fetch("manifest.json").read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PIN, "Wrong first snapshot manifest")
    manifest = json.loads(raw)
    total = 0
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".phyrc-") as tmp:
        root = Path(tmp) / "restore"
        root.mkdir(mode=0o700)
        for i, part in enumerate(manifest["volumes"], 1):
            name = part["path"]
            print(i, "/", len(manifest["volumes"]), name, flush=True)
            path = fetch(name)
            require(path.stat().st_size == part["bytes"], f"Incorrect size {name}")
            with path.open("rb") as f:
                require(hashlib.file_digest(f, "sha256").hexdigest() == part["sha256"],
                        f"Digest mismatch {name}")
            n = unpack(path, root)
            require(n == part["count"], f"Incorrect file count {name}")
            total += n
        require(total == manifest["files"], "Incomplete archive")
        from rsi50.recovery_check import offline_checks
        offline_checks(root)
        root.rename(dest)
    print(f"Restored {total} files to {dest}. No services started.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", required=True, type=Path)
    parser.add_argument("--local", type=Path, help="Local snapshot with manifest.json and baseline/ for offline use")
    args = parser.parse_args()
    os.umask(0o077)
    restore(args.dest, args.local)
