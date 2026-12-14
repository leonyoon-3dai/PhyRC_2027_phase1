"""Publish and restore immutable recovery snapshots in an existing private HF dataset.

Only pass a separately prepared, reviewed staging tree to backup. No credentials,
process state, source directories or tar members are discovered on the live host.
Files below 8 MiB share bounded content-addressed objects to reduce Hub requests.
"""

import argparse
import hashlib
import json
import os
import re
import stat
import tempfile
import time
from collections import defaultdict
from contextlib import nullcontext
from datetime import UTC, datetime, timezone
from pathlib import Path, PurePosixPath

from huggingface_hub import CommitOperationAdd, HfApi
from huggingface_hub.errors import HfHubHTTPError

PREFIX = "continuity/v1"
LATEST = f"{PREFIX}/latest.json"
SCHEMA = "phyrc-clean-server-snapshot-v1"
WITHIN_PACK = 8 * 1024**2
PACK_LIMIT = 64 * 1024**2
CHUNK = 4 * 1024**2
HEX = re.compile(r"[0-9a-f]{64}\Z")
TAG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,119}\Z")
FORBIDDEN = {
    ".git",
    ".ssh",
    ".aws",
    ".gnupg",
    ".codex",
    ".netrc",
    ".env",
    "stored_tokens",
    ".git-credentials",
    ".docker",
    "auth.json",
    "credentials.json",
}


def encode(data):
    return (
        json.dumps(
            data,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        + "\n"
    ).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def safe_name(name):
    if (
        not isinstance(name, str)
        or not name
        or "\\" in name
        or any(ord(c) < 32 for c in name)
    ):
        raise ValueError("Invalid relative recovery path")
    bits = name.split("/")
    if (
        any(
            bit in {"", ".", ".."}
            or bit.lower() in FORBIDDEN
            or bit.lower().startswith(".env.")
            for bit in bits
        )
        or ":" in bits[0]
    ):
        raise ValueError(f"Disallowed recovery path {name!r}")
    return name


def validate_tag(tag):
    if not TAG.fullmatch(tag) or tag == "latest":
        raise ValueError(
            "Use a unique snapshot ID containing letters, digits, dots, dashes or underscores"
        )
    return tag


def manifest_path(tag):
    return f"{PREFIX}/snapshots/{validate_tag(tag)}.json"


def object_path(digest):
    return f"{PREFIX}/objects/{digest[:2]}/{digest}.bin"


def tree_files(root, directories=None):
    def fail(error):
        raise error

    for parent, dirs, files in os.walk(root, onerror=fail):
        dirs.sort()
        for name in dirs + sorted(files):
            p = Path(parent) / name
            rel = safe_name(p.relative_to(root).as_posix())
            st = p.lstat()
            if stat.S_ISREG(st.st_mode):
                yield rel, p, st
            elif stat.S_ISDIR(st.st_mode):
                if directories is not None:
                    directories[rel] = stat.S_IMODE(st.st_mode) & 0o777
            else:
                raise ValueError(
                    f"Recovery staging requires regular files and directories: {rel}"
                )


def fingerprint(st):
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, stat.S_IMODE(st.st_mode)


def copy_file(path, previous, out, aggregate):
    one = hashlib.sha256()
    total = 0
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as src:
        opened = os.fstat(src.fileno())
        if fingerprint(opened) != fingerprint(previous):
            raise RuntimeError(f"Changed before snapshot: {path.name}")
        while block := src.read(CHUNK):
            one.update(block)
            aggregate.update(block)
            if out is not None:
                out.write(block)
            total += len(block)
        closed = os.fstat(src.fileno())
        if total != previous.st_size or fingerprint(closed) != fingerprint(previous):
            raise RuntimeError(f"Changed during snapshot: {path.name}")
        if closed.st_ctime_ns != opened.st_ctime_ns:
            # Another backup may link/unlink this same immutable inode. Re-read
            # its contents when ctime changes to distinguish that from a rewrite.
            src.seek(0)
            repeated = hashlib.file_digest(src, "sha256").hexdigest()
            if repeated != one.hexdigest() or fingerprint(
                os.fstat(src.fileno())
            ) != fingerprint(closed):
                raise RuntimeError(f"Changed during snapshot verification: {path.name}")
    return one.hexdigest()


def stage(source, scratch):
    rows = []
    objects = {}
    directories = {}
    # Keep the small public/runtime metadata farm apart from large checkpoint shards.
    groups = defaultdict(list)
    for name, path, st in tree_files(source, directories):
        groups[tuple(PurePosixPath(name).parts[:2])].append((name, path, st))

    for candidates in groups.values():
        batch, size = [], 0
        batches = []
        for item in sorted(candidates):
            length = item[2].st_size
            if length >= WITHIN_PACK:
                batches.append([item])
            else:
                if size + length > PACK_LIMIT:
                    batches.append(batch)
                    batch, size = [], 0
                batch.append(item)
                size += length
        if batch:
            batches.append(batch)
        for batch in batches:
            aggregate = hashlib.sha256()
            temp = scratch / "building"
            inside = []
            with temp.open("xb") as output:
                for name, path, st in batch:
                    offset = output.tell()
                    digest = copy_file(path, st, output, aggregate)
                    inside.append(
                        {
                            "path": name,
                            "sha256": digest,
                            "size": st.st_size,
                            "mode": stat.S_IMODE(st.st_mode) & 0o777,
                            "offset": offset,
                        }
                    )
            digest = aggregate.hexdigest()
            obj = scratch / digest
            if obj.exists():
                temp.unlink()
            else:
                temp.rename(obj)
                objects[digest] = obj.stat().st_size
            rows.extend(dict(row, object=digest) for row in inside)
    if not rows:
        raise ValueError("Staging contains no regular files")
    return sorted(rows, key=lambda row: row["path"]), objects, directories


def contents(manifest, tag):
    if manifest.get("schema") != SCHEMA or manifest.get("snapshot") != validate_tag(
        tag
    ):
        raise ValueError("Snapshot identity or format mismatch")
    objects, groups, seen = manifest["objects"], defaultdict(list), set()
    for digest, size in objects.items():
        if not HEX.fullmatch(digest) or type(size) is not int or size < 0:
            raise ValueError("Invalid recovery object")
    for row in manifest["files"]:
        name = safe_name(row["path"])
        if (
            name in seen
            or row["object"] not in objects
            or not HEX.fullmatch(row["sha256"])
            or type(row["mode"]) is not int
            or not 0 <= row["mode"] <= 0o777
            or any(type(row[k]) is not int or row[k] < 0 for k in ("offset", "size"))
        ):
            raise ValueError("Invalid manifest file entry")
        seen.add(name)
        groups[row["object"]].append(row)
    directories = manifest.get("directories", {})
    for name, mode in directories.items():
        safe_name(name)
        if type(mode) is not int or not 0 <= mode <= 0o777 or name in seen:
            raise ValueError("Invalid recovery directory")
    if any(
        str(parent) in seen
        for name in directories
        for parent in PurePosixPath(name).parents
    ):
        raise ValueError("Directory conflicts with a recovery file")
    if (
        not seen
        or groups.keys() != objects.keys()
        or any(
            str(parent) in seen
            for name in seen
            for parent in PurePosixPath(name).parents
        )
    ):
        raise ValueError("Missing, unused or conflicting recovery paths")
    for digest, rows in groups.items():
        # Identical packed bytes can contain different file boundaries in other
        # groups. Validate the union of ranges and hash each logical file.
        spans = {(r["offset"], r["size"], r["sha256"]) for r in rows if r["size"]}
        end = 0
        for offset, size, _ in sorted(spans):
            if offset > end:
                raise ValueError("Unexpected gap in recovery object")
            end = max(end, offset + size)
        if end != objects[digest] or any(r["offset"] > end for r in rows):
            raise ValueError("Recovery object length mismatch")
    return groups


class Store:
    def __init__(self, repo):
        self.repo = repo
        self.api = HfApi(token=True)
        self.repo_args = {"repo_id": repo, "repo_type": "dataset"}

    def head(self, revision=None):
        info = self.api.repo_info(**self.repo_args, revision=revision)
        if info.private is not True or not info.sha:
            raise ValueError(
                "Recovery requires an existing private dataset and immutable revision"
            )
        return info.sha

    def paths(self, paths, revision):
        infos = {}
        for i in range(0, len(paths), 75):
            batch = self.api.get_paths_info(
                **self.repo_args, paths=paths[i : i + 75], revision=revision
            )
            infos.update({f.path: f for f in batch})
        return infos

    def download(self, path, revision, cache):
        return Path(
            self.api.hf_hub_download(
                **self.repo_args, filename=path, revision=revision, cache_dir=cache
            )
        )

    def commit(self, items, msg, parent=None):
        ops = [
            CommitOperationAdd(path_in_repo=key, path_or_fileobj=value)
            for key, value in items
        ]
        return self.api.create_commit(
            **self.repo_args,
            operations=ops,
            commit_message=msg,
            parent_commit=parent,
            num_threads=3,
        ).oid


def matches_remote(info, size, digest):
    if info is None:
        return False
    if info.size != size:
        raise ValueError(f"Unexpected Hub object length: {digest}")
    if info.lfs:
        if info.lfs.sha256 != digest:
            raise ValueError(f"Unexpected Hub LFS digest: {digest}")
        return True
    return False


def local_hash(path):
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def consume(store, manifest, rev, work, dest=None, selected=None):
    groups = contents(manifest, manifest["snapshot"])
    for digest, rows in groups.items():
        if selected is not None and digest not in selected:
            continue
        with tempfile.TemporaryDirectory(prefix="read-", dir=work) as cache:
            path = store.download(object_path(digest), rev, cache)
            if (
                path.stat().st_size != manifest["objects"][digest]
                or local_hash(path) != digest
            ):
                raise ValueError(f"Downloaded recovery object hash mismatch: {digest}")
            with path.open("rb") as src:
                for row in rows:
                    src.seek(row["offset"])
                    target = None
                    if dest is not None:
                        target = dest / row["path"]
                        target.parent.mkdir(parents=True, exist_ok=True)
                    remaining = row["size"]
                    check = hashlib.sha256()
                    with target.open("xb") if target else nullcontext(None) as out:
                        while remaining:
                            block = src.read(min(CHUNK, remaining))
                            if not block:
                                raise EOFError(row["path"])
                            check.update(block)
                            if out is not None:
                                out.write(block)
                            remaining -= len(block)
                    if check.hexdigest() != row["sha256"]:
                        raise ValueError(
                            f"Recovered member hash mismatch: {row['path']}"
                        )
                    if target is not None:
                        target.chmod(row["mode"])


def freeze_time(metadata, fallback):
    value = metadata.get("staged_utc", metadata.get("started_utc", fallback))
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Snapshot timestamps must include a UTC offset")
    return parsed.astimezone(UTC).isoformat(timespec="microseconds")


def previous_freeze(store, pointer, rev, work):
    if "staged_utc" in pointer:
        return freeze_time(pointer, pointer["started_utc"])
    # Old pointers recorded transfer start, including transfers of older frozen
    # payloads. Recover the actual data capture time from their hash-verified manifest.
    data = store.download(manifest_path(pointer["snapshot"]), rev, work).read_bytes()
    if sha(data) != pointer["manifest_sha256"]:
        raise ValueError("Existing latest pointer does not match its manifest")
    return freeze_time(json.loads(data)["metadata"], pointer["started_utc"])


def publish(store, manifest, work, started, verified_revision, *, update_latest=True):
    tag = manifest["snapshot"]
    path = manifest_path(tag)
    data = encode(manifest)
    staged = freeze_time(manifest["metadata"], started)
    latest = encode(
        {
            "snapshot": tag,
            "manifest_sha256": sha(data),
            "started_utc": started,
            "staged_utc": staged,
        }
    )
    names = [object_path(digest) for digest in manifest["objects"]]
    verified = store.paths(names, verified_revision)
    if len(verified) != len(names):
        raise ValueError("A recovery object is missing at the verified commit")
    for _ in range(5):
        rev = store.head()
        existing = store.paths([path, LATEST], rev)
        if rev != verified_revision:
            current = store.paths(names, rev)
            if current.keys() != verified.keys() or any(
                current[name].blob_id != original.blob_id
                for name, original in verified.items()
            ):
                raise ValueError("Recovery objects changed before manifest publication")
        if path in existing:
            if store.download(path, rev, work).read_bytes() != data:
                raise ValueError("Snapshot ID already exists with different contents")
            return rev
        # An older, larger snapshot may finish after a newer one.
        write_latest = update_latest
        if update_latest and LATEST in existing:
            pointer = json.loads(store.download(LATEST, rev, work).read_bytes())
            write_latest = (staged, tag) >= (
                previous_freeze(store, pointer, rev, work),
                pointer["snapshot"],
            )
        items = [(path, data)] + ([(LATEST, latest)] if write_latest else [])
        try:
            result = store.commit(
                items, f"Publish verified recovery snapshot {tag}", parent=rev
            )
        except HfHubHTTPError as exc:
            if exc.response.status_code not in (409, 412):
                raise
            time.sleep(1)
            continue
        if store.download(path, result, work).read_bytes() != data:
            raise ValueError("Published recovery manifest readback failed")
        return result
    raise RuntimeError(
        "Concurrent snapshot updates; retry with the same immutable staging and ID"
    )


def backup(store, args, work):
    source = args.source.resolve(strict=True)
    if (
        not source.is_dir()
        or source in (Path("/"), Path("/data"), Path.home())
        or work.is_relative_to(source)
    ):
        raise ValueError(
            "Please provide a dedicated approved staging directory and an external scratch path"
        )
    store.head()
    started = datetime.now(UTC).isoformat()
    rows, objects, directories = stage(source, work)
    manifest = {
        "schema": SCHEMA,
        "snapshot": validate_tag(args.snapshot),
        "files": rows,
        "objects": objects,
        "directories": directories,
        "metadata": json.loads(args.metadata.read_text()) if args.metadata else {},
    }
    if not isinstance(manifest["metadata"], dict):
        raise ValueError("Snapshot metadata must be a JSON object")
    freeze_time(manifest["metadata"], started)
    contents(manifest, args.snapshot)
    first = store.head()
    path = manifest_path(args.snapshot)
    infos = store.paths([path, *(object_path(d) for d in objects)], first)
    if path in infos and store.download(path, first, work).read_bytes() != encode(
        manifest
    ):
        raise ValueError("Snapshot ID already exists with different contents")
    pending = [d for d in objects if object_path(d) not in infos]
    # Matching LFS SHA-256 and object size are an integrity check on reused bytes.
    # Plain Git blobs and all newly uploaded blobs are downloaded and hashed.
    needs_readback = {
        d
        for d in objects
        if not matches_remote(infos.get(object_path(d)), objects[d], d)
    }
    pinned = first
    for i in range(0, len(pending), 40):
        batch = pending[i : i + 40]
        pinned = store.commit(
            [(object_path(d), work / d) for d in batch],
            f"Store immutable recovery objects for {args.snapshot}",
        )
    consume(store, manifest, pinned, work, selected=needs_readback)
    rev = publish(store, manifest, work, started, pinned,
                  update_latest=not getattr(args, "no_latest", False))
    return (
        manifest,
        rev,
        {
            "uploaded_objects": len(pending),
            "readback_objects": len(needs_readback),
            "readback_bytes": sum(objects[d] for d in needs_readback),
        },
    )


def verify_existing(dest, manifest):
    expected = {r["path"]: r for r in manifest["files"]}
    found = set()
    directories = {}
    for name, p, st in tree_files(dest, directories):
        row = expected.get(name)
        if (
            not row
            or st.st_size != row["size"]
            or stat.S_IMODE(st.st_mode) != row["mode"]
            or local_hash(p) != row["sha256"]
        ):
            raise ValueError(f"Restore destination already contains other data: {name}")
        found.add(name)
    if found != expected.keys() or (
        "directories" in manifest and directories != manifest["directories"]
    ):
        raise ValueError(
            "Use a new destination or a complete, already verified restoration"
        )


def retrieve(store, args, work):
    rev = store.head(args.revision)
    tag = args.snapshot
    pointer = None
    if tag == "latest":
        pointer = json.loads(store.download(LATEST, rev, work).read_bytes())
        tag = pointer["snapshot"]
    raw = store.download(manifest_path(tag), rev, work).read_bytes()
    if pointer and pointer["manifest_sha256"] != sha(raw):
        raise ValueError("Latest pointer does not match pinned recovery manifest")
    manifest = json.loads(raw)
    contents(manifest, tag)
    if args.command == "verify":
        consume(store, manifest, rev, work)
    else:
        dest = args.dest.absolute()
        if dest.is_symlink() or dest.parent.resolve() != dest.parent:
            raise ValueError("Use a restore destination without symlink ancestors")
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.is_dir() and any(dest.iterdir()):
            verify_existing(dest, manifest)
            consume(store, manifest, rev, work)
        else:
            with tempfile.TemporaryDirectory(
                prefix=".phyrc-restore-", dir=dest.parent
            ) as temporary:
                new = Path(temporary) / "payload"
                new.mkdir(mode=0o700)
                for name in manifest.get("directories", {}):
                    (new / name).mkdir(parents=True, exist_ok=True)
                consume(store, manifest, rev, work, new)
                for name, mode in sorted(
                    manifest.get("directories", {}).items(), reverse=True
                ):
                    (new / name).chmod(mode)
                new.rename(
                    dest
                )  # atomic on same volume; can replace an empty directory only
    return (
        manifest,
        rev,
        {
            "readback_objects": len(manifest["objects"]),
            "readback_bytes": sum(manifest["objects"].values()),
        },
    )


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    modes = cli.add_subparsers(dest="command", required=True)
    for name in ("backup", "verify", "restore"):
        sub = modes.add_parser(name)
        sub.add_argument(
            "--repo", required=True, help="Existing private HF dataset, e.g. owner/name"
        )
        sub.add_argument("--snapshot", required=name == "backup", default="latest")
        sub.add_argument(
            "--receipt",
            type=Path,
            help="Write the successful publication/verification receipt",
        )
        sub.add_argument(
            "--scratch",
            type=Path,
            help="Parent of temporary local objects and readback cache",
        )
        if name == "backup":
            sub.add_argument("--source", type=Path, required=True)
            sub.add_argument("--no-latest", action="store_true",
                             help="Keep the current full recovery pointer when backing up a partial tree")
            sub.add_argument("--metadata", type=Path)
        else:
            sub.add_argument(
                "--revision",
                help="Pin the Hub dataset commit; default resolves current HEAD once",
            )
            if name == "restore":
                sub.add_argument("--dest", type=Path, required=True)
    args = cli.parse_args(argv)
    if args.scratch:
        args.scratch.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="phyrc-continuity-", dir=args.scratch
    ) as folder:
        work = Path(folder).resolve()
        store = Store(args.repo)
        operation = backup if args.command == "backup" else retrieve
        manifest, rev, detail = operation(store, args, work)
    result = {
        "operation": args.command,
        "repo": args.repo,
        "revision": rev,
        "snapshot": manifest["snapshot"],
        "manifest_path": manifest_path(manifest["snapshot"]),
        "manifest_sha256": sha(encode(manifest)),
        "files": len(manifest["files"]),
        "objects": len(manifest["objects"]),
        "bytes": sum(x["size"] for x in manifest["files"]),
        **detail,
    }
    if args.receipt:
        args.receipt.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            dir=args.receipt.parent, delete=False
        ) as temporary:
            temporary.write(encode(result))
        os.replace(temporary.name, args.receipt)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
