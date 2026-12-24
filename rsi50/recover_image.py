"""Reassemble the CP3 simulator image on the recovery server (Python 3.10+).

The public delta contains the exact final image config and five new filesystem
layers. Obtain NVIDIA Isaac Sim 6.0.1 directly from nvcr.io under its terms.
Supply --pull to fetch the pinned linux/amd64 base with your local Docker CLI,
or --base PATH to use 'docker image save' for that official image offline.
No simulator starts here. Only Docker CLI's --pull path contacts the registry.

  python3 rsi50/recover_image.py --delta phyrc-image-delta.tar.gz --pull --output phyrc-2027.tar
  docker image load -i phyrc-2027.tar
  docker image inspect --format '{{.Id}}' phyrc-2027:isaac-6.0.1

For offline use replace --pull with --base isaac.tar. A .tar.zst base also
requires zstd. Allow space for the base, about 22 GB for the output archive
and temporary room for one decompressed layer if the supplied layers are
compressed. Keep the assembled image local. A new Dockerfile build may produce
a different image ID even with the same tag.
"""
import argparse
from contextlib import contextmanager
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile

BASE = "nvcr.io/nvidia/isaac-sim:6.0.1@sha256:783444c706538aa76cf5126e911ddc5e618779e6105305ad4af4260362a30aa9"
ID = "e29bb5bd2a8b9ea2cdda31597ae8bb1a03f79f599dc67b35c285079535a69051"
TAG = "phyrc-2027:isaac-6.0.1"
PREFIX = "blobs/sha256/"
CHUNK = 1024 * 1024
EMPTY = bytes(1024)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_delta(path):
    # Read files by value only. The public layer names are never extracted.
    data = {}
    with tarfile.open(path, "r|gz") as source:
        for entry in source:
            require(entry.isfile() and entry.size <= 16 * CHUNK and entry.name not in data
                    and len(data) < 6, "Unexpected delta member")
            data[entry.name] = source.extractfile(entry).read()
    raw = data.pop("config.json", b"")
    require(digest(raw) == ID, "Wrong CP3 image config")
    config = json.loads(raw)
    ids = [v.removeprefix("sha256:") for v in config["rootfs"]["diff_ids"]]
    require(len(ids) == 25 and ids[-1] == digest(EMPTY), "Wrong image layer layout")
    extra = {digest(b): b for b in data.values()}
    require(set(extra) == set(ids[19:24]) and all(data[k + ".tar"] == v for k, v in extra.items()),
            "CP3 layer digest mismatch")
    return raw, ids, extra


@contextmanager
def pipe(args, **kw):
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, **kw)
    try:
        yield proc.stdout
        while proc.stdout.read(CHUNK):
            pass
        require(proc.wait() == 0, f"{args[0]} did not finish successfully")
    finally:
        proc.stdout.close()
        if proc.poll() is None:
            proc.terminate()
            proc.wait()


@contextmanager
def archive(path, base_ids):
    if path is not None:
        if path.suffix == ".zst":
            with pipe(["zstd", "-dqc", "--", str(path)]) as stream:
                yield stream
        else:
            with path.open("rb") as stream:
                yield stream
        return
    subprocess.run(["docker", "image", "pull", "--platform", "linux/amd64", BASE], check=True)
    image = json.loads(subprocess.check_output(["docker", "image", "inspect", BASE]))[0]
    require(image["RootFS"]["Layers"] == ["sha256:" + k for k in base_ids],
            "Official base differs from the recorded parent")
    with pipe(["docker", "image", "save", image["Id"]]) as stream:
        yield stream


class Reader:
    def __init__(self, stream):
        self.stream = stream
        self.h = hashlib.sha256()

    def read(self, n):
        b = self.stream.read(n)
        self.h.update(b)
        return b


def add(out, name, stream, size):
    entry = tarfile.TarInfo(name)
    entry.size = size
    out.addfile(entry, stream)


def put(out, name, data):
    add(out, name, io.BytesIO(data), len(data))


def capture(out, stream, entry, required, sizes, scratch):
    key = entry.name.split("/")[-1]
    if key in required:
        reader = Reader(stream)
        add(out, PREFIX + key, reader, entry.size)
        require(reader.h.hexdigest() == key, "Corrupt base layer " + key)
        sizes[key] = entry.size
        required.remove(key)
        return
    # Legacy layer.tar names or compressed OCI blobs carry no DiffID in
    # their filename. Hash the uncompressed bytes and retain only exact matches.
    if key in sizes or not (key == "layer.tar" or entry.name.startswith(PREFIX)):
        return
    head = stream.peek(4)[:4]
    with tempfile.TemporaryFile(dir=scratch) as plain:
        if head.startswith(b"\x1f\x8b"):
            with gzip.GzipFile(fileobj=stream) as decoded:
                shutil.copyfileobj(decoded, plain, CHUNK)
        elif head == b"\x28\xb5\x2f\xfd":
            with tempfile.TemporaryFile(dir=scratch) as compressed:
                shutil.copyfileobj(stream, compressed, CHUNK)
                compressed.seek(0)
                subprocess.run(["zstd", "-dqc"], stdin=compressed, stdout=plain, check=True)
        elif key == "layer.tar":
            shutil.copyfileobj(stream, plain, CHUNK)
        else:
            return
        size = plain.tell()
        plain.seek(0)
        h = hashlib.sha256()
        while chunk := plain.read(CHUNK):
            h.update(chunk)
        key = h.hexdigest()
        if key in required:
            plain.seek(0)
            add(out, PREFIX + key, plain, size)
            sizes[key] = size
            required.remove(key)


def metadata(out, raw, ids, sizes):
    """Describe the same verified blobs in OCI and Docker save formats."""
    def encode(obj):
        return json.dumps(obj, separators=(",", ":")).encode("ascii")

    def descriptor(kind, key, size):
        return {"mediaType": "application/vnd.oci.image." + kind,
                "size": size, "digest": "sha256:" + key}

    put(out, PREFIX + ID, raw)
    manifest = encode({"schemaVersion": 2, "mediaType": "application/vnd.oci.image.manifest.v1+json",
                       "config": descriptor("config.v1+json", ID, len(raw)),
                       "layers": [descriptor("layer.v1.tar", k, sizes[k]) for k in ids]})
    key = digest(manifest)
    put(out, PREFIX + key, manifest)
    item = descriptor("manifest.v1+json", key, len(manifest))
    item["annotations"] = {"org.opencontainers.image.ref.name": TAG,
                           "io.containerd.image.name": "docker.io/library/" + TAG}
    put(out, "index.json", encode({"schemaVersion": 2, "manifests": [item]}))
    put(out, "oci-layout", encode({"imageLayoutVersion": "1.0.0"}))
    put(out, "manifest.json", encode([{"Config": PREFIX + ID, "RepoTags": [TAG],
                                      "Layers": [PREFIX + k for k in ids]}]))


def combine(base, target, delta, scratch):
    raw, ids, extra = delta
    extra = dict(extra)
    extra[digest(EMPTY)] = EMPTY
    required = set(ids[:19]) - extra.keys()
    sizes = {}
    with tarfile.open(mode="w|", fileobj=target, bufsize=128 * 1024) as out:
        out.copybufsize = CHUNK
        with tarfile.open(fileobj=base, mode="r|*", bufsize=128 * 1024) as source:
            for entry in source:
                if not required:
                    break
                if entry.isfile() and entry.size:
                    capture(out, source.extractfile(entry), entry, required, sizes, scratch)
        require(not required, f"Missing {len(required)} official base layers. Use the exact linux/amd64 digest.")
        for key, blob in extra.items():
            put(out, PREFIX + key, blob)
            sizes[key] = len(blob)
        metadata(out, raw, ids, sizes)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--delta", type=Path, required=True, help="Public CP3 delta tar.gz")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--pull", action="store_true", help="Fetch the official image on this server")
    source.add_argument("--base", type=Path, help="Official base docker save archive, no network")
    parser.add_argument("--output", type=Path, required=True, help="New, private Docker archive path")
    args = parser.parse_args()
    delta = read_delta(args.delta)
    require(not os.path.lexists(args.output), "Output already exists")
    folder = args.output.parent
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        staging = Path(tmp) / "image.tar"
        with staging.open("xb") as target, archive(args.base, delta[1][:19]) as stream:
            combine(stream, target, delta, tmp)
        staging.chmod(0o600)
        os.link(staging, args.output)
    print(f"Verified 25 layer references and image sha256:{ID}")
    print(f"Private Docker archive created at {args.output}. It has not been loaded.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, EOFError, tarfile.TarError, subprocess.SubprocessError) as exc:
        sys.exit(f"Image recovery failed  {exc}")
