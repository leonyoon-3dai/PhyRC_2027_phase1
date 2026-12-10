"""Back up the PhyRC experiment while jobs run, and restore into a fresh directory."""

import argparse
import fcntl
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

from participant.initial_experiment import continuity

REPOSITORY = "leonayoon/phyrc-2027-phase1-private-backup"
PROJECT = Path(__file__).resolve().parents[2]
OFFICIAL = "2d949c3addc9c224342bf4b9cafbf164d4dcc4cb"
LANES = ("phyrc-cp3", "phyrc-cp3-secondary", "phyrc-cp3-fixtures")
IMAGES = ("phyrc-2027:isaac-6.0.1", "phyrc-initial-smol:cp3", "phyrc-initial-pi05:cp3")
GROUPS = (
    "actor",
    "queue-A-t1",
    "queue-A-formal",
    "queue-B-formal",
    "round-transition",
    "vla-operations",
    "formal-fixtures",
    "B-review",
    "publication",
    "paired-publication",
    "checkpoint-2305",
    "daily",
    "prefixes",
    "reproduced-prefixes",
    "training-prefixes",
    "training-support",
    "lineage",
    "policy-smoke",
    "build-pi",
    "build-smol",
    "continuity-runtime",
    "backup-index",
    "restored-interruptions",
)
CODE_FILES = (
    "participant/initial_experiment/trial.py",
    "participant/initial_experiment/late_start.py",
    "participant/table_pickup_pilot/eval_isaac.py",
)
SKIP = {
    "node_modules",
    "__pycache__",
    ".cache",
    ".git",
    "git",
    ".runtime",
    "pose-env",
    "codex_home",
    "actor_events",
    "sessions_tmp",
    "auth.json",
    "credentials.json",
    "tmp",
    "bundle",
    ".ssh",
    ".docker",
    ".config",
    "venv",
    ".venv",
}
ALLOWED = {
    ".py",
    ".sh",
    ".json",
    ".jsonl",
    ".tsv",
    ".csv",
    ".txt",
    ".md",
    ".jpg",
    ".jpeg",
    ".png",
    ".npy",
    ".npz",
    ".hdf5",
    ".mp4",
    ".tar",
    ".task",
    ".zip",
    ".sha256",
    ".completed",
    ".ineligible",
    ".started",
    ".technical",
    ".Dockerfile",
    ".yaml",
    ".toml",
    ".lockfile",
}
MARKERS = {
    "initial-reset",
    "secondary-released",
    "stage-gate-integrated",
    "done",
    "SHA256SUMS",
}
# Applied to operational text before it enters a private archive. Raw model session logs are excluded.
SECRET = re.compile(
    rb"(?:hf_[a-zA-Z0-9]{28,}|gh[pousr]_[a-zA-Z0-9]{28,}|github_pat_[A-Za-z0-9_]{45,}|sk-[A-Za-z0-9_-]{35,}|-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----)"
)


def utc():
    return datetime.now(UTC).isoformat()


def command(args, **kwargs):
    return subprocess.check_output(args, text=True, **kwargs).strip()


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
        + "\n"
    )


RUN_POINTER = re.compile(
    rb"/data/phyrc-cp3(?:-secondary|-fixtures)?/output/[a-z0-9_-]+/initial_[AB]_[A-Za-z0-9_-]+"
)
QUEUE_FOLDERS = {
    "A-heldout-t1",
    "queue-A-t1",
    "queue-A-formal",
    "queue-B-formal",
    "jobs",
}


def queue_pointer(p):
    if p.suffix != ".log" or p.parent.name not in QUEUE_FOLDERS:
        return None
    with p.open("rb") as f:
        line = f.readline(512).strip()
    return line + b"\n" if RUN_POINTER.fullmatch(line) else None


def interrupted_checkpoint(path):
    if "restored-interruptions" not in path.parts:
        return False
    return (
        path.name == "best.safetensors"
        and "B-smol" in path.parts
        or "B-pi05" in path.parts
        and "phyrc_pi05_lora" in path.parts
        and "pipeline" in path.parts
    )


def candidates(root):
    for directory, dirs, names in os.walk(root):
        dirs[:] = sorted(
            d
            for d in dirs
            if d not in SKIP
            and not d.startswith(".")
            and not d.endswith(".git")
            and not (Path(directory) / d).is_symlink()
        )
        for name in sorted(names):
            p = Path(directory) / name
            if (
                p.is_symlink()
                or not p.is_file()
                or name.startswith(".")
                or name in SKIP
                or name.endswith((".pid", ".lock", ".tmp", ".part", ".pyc"))
            ):
                continue
            if (
                p.suffix not in ALLOWED
                and name not in MARKERS
                and not re.fullmatch(r"20[0-9-]+-finished", name)
                and not interrupted_checkpoint(p)
                and queue_pointer(p) is None
            ):
                continue
            yield p


def text_bytes(p):
    for _ in range(3):
        try:
            with p.open("rb") as handle:
                before = os.fstat(handle.fileno())
                data = handle.read()
                after = os.fstat(handle.fileno())
            if (len(data), after.st_mtime_ns) != (before.st_size, before.st_mtime_ns):
                time.sleep(0.05)
                continue
            if p.suffix == ".json":
                json.loads(data)
            elif p.suffix == ".jsonl":
                # A writer may be part-way through its last append.
                data = data[: data.rfind(b"\n") + 1]
                for line in data.splitlines():
                    if line.strip():
                        json.loads(line)
            if SECRET.search(data):
                raise ValueError(f"Credential material in operational artifact: {p}")
            return data
        except (FileNotFoundError, json.JSONDecodeError):
            time.sleep(0.05)
    raise RuntimeError(f"Operational artifact changed during the snapshot: {p}")


def archive_group(path, files, root):
    seen = set()
    with tarfile.open(path, mode="w") as archive:
        for p in files:
            rel = p.relative_to(root).as_posix()
            if rel in seen:
                raise ValueError(f"Duplicate source {rel}")
            seen.add(rel)
            info = tarfile.TarInfo(continuity.safe_name(rel))
            mode = p.stat().st_mode
            info.mode = stat.S_IMODE(mode) & 0o777
            info.mtime = 0
            pointer = queue_pointer(p)
            if pointer is not None:
                info.size = len(pointer)
                archive.addfile(info, io.BytesIO(pointer))
            elif p.suffix in {
                ".py",
                ".sh",
                ".json",
                ".jsonl",
                ".tsv",
                ".csv",
                ".txt",
                ".md",
                ".Dockerfile",
                ".yaml",
                ".toml",
            }:
                data = text_bytes(p)
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
            else:
                with p.open("rb") as handle:
                    before = os.fstat(handle.fileno())
                    info.size = before.st_size
                    archive.addfile(info, handle)
                    after = os.fstat(handle.fileno())
                    if (after.st_size, after.st_mtime_ns) != (
                        before.st_size,
                        before.st_mtime_ns,
                    ):
                        raise RuntimeError(f"Binary changed during freeze: {rel}")


def verified_copy(src, dest):
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(src, dest)
    except OSError:
        shutil.copy2(src, dest)


def image_archive(work):
    ids = command(
        ["docker", "image", "inspect", "--format={{.Id}}", *IMAGES]
    ).splitlines()
    key = hashlib.sha256("\n".join(ids).encode()).hexdigest()[:16]
    directory = work / "image-cache" / key
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / "cp3-images.tar.zst"
    if not target.exists():
        tmp = directory / "cp3-images.tar.zst.part"
        with tmp.open("wb") as handle:
            save = subprocess.Popen(["docker", "save", *IMAGES], stdout=subprocess.PIPE)
            try:
                compressed = subprocess.run(
                    ["zstd", "-q", "-T2", "-2"],
                    stdin=save.stdout,
                    stdout=handle,
                    check=False,
                )
            finally:
                save.stdout.close()
                status = save.wait()
        if compressed.returncode or status:
            raise RuntimeError("Docker archive failed")
        subprocess.run(["zstd", "-qt", str(tmp)], check=True)
        os.replace(tmp, target)
    return target, dict(zip(IMAGES, ids, strict=True))


def source_boundary(run):
    frames = [
        int(f.stem) for f in (run / "result/frames").glob("*.jpg") if f.stem.isdigit()
    ]
    reports = list((run / "result/episodes").glob("*/result.json"))
    timing = run / "result/timing.json"
    complete = (
        len(reports) == 1
        and (run / "result/actions.npz").is_file()
        and timing.is_file()
        and json.loads(text_bytes(timing)).get("actions") == 1200
    )
    return {
        "run": run.name,
        "last_camera_boundary": max(frames, default=None),
        "result_and_actions": complete,
        "launch": run.joinpath("launch.json").exists(),
    }


def freeze(data, work, stage, model_snapshot=None):
    start = utc()
    r = data / "phyrc-initial"
    if model_snapshot is None:
        model_snapshot = stage.parent / "model"
        subprocess.run(
            [
                sys.executable,
                "-m",
                "participant.initial_experiment.freeze_model",
                "--root",
                str(r),
                "--output",
                str(model_snapshot),
            ],
            cwd=PROJECT,
            check=True,
        )
    shutil.copytree(
        model_snapshot / "files", stage, dirs_exist_ok=True, copy_function=verified_copy
    )
    shutil.copy2(model_snapshot / "model-state.json", stage / "model-state.json")
    # Original immutable upstream parameters. These can be needed to resume before a final policy exists.
    for base in (r / "pi-assets", r / "smol-assets"):
        for directory, dirs, names in os.walk(base):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            for name in sorted(names):
                f = Path(directory) / name
                if name.startswith(".") or f.is_symlink() or not f.is_file():
                    continue
                dest = stage / f.relative_to(data)
                if not dest.exists():
                    verified_copy(f, dest)
    image, ids = image_archive(work)
    runtime = stage / "runtime"
    runtime.mkdir()
    verified_copy(image, runtime / image.name)
    (runtime / "image-ids").write_text("\n".join(ids.values()) + "\n")
    dump(runtime / "images.json", ids)
    overlay = stage / "project-overlay"
    for rel in CODE_FILES:
        p = PROJECT / rel
        if p.is_file():
            (overlay / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, overlay / rel)
    # Only completed files enter each tar. Staging takes place before network I/O.
    ops = stage / "operations"
    ops.mkdir()
    for name in GROUPS:
        src = r / name
        if src.is_dir():
            files = list(candidates(src))
            if files:
                archive_group(ops / (name + ".tar"), files, data)
    top = [
        r / p
        for p in (
            "run-A-stages.sh",
            "run-A-t1.sh",
            "export-A-reports.sh",
            "measure-A-t1.sh",
            "dev-diagnosis.json",
            "augment.json",
            "examples-B.json",
        )
        if (r / p).is_file()
    ]
    archive_group(ops / "launchers.tar", top, data)
    trials = []
    for lane in LANES:
        sim = data / lane
        if command(["git", "-C", str(sim), "rev-parse", "HEAD"]) != OFFICIAL:
            raise ValueError(f"Unexpected official revision at {lane}")
        part = sim / "participant"
        archive_group(ops / (lane + "-participant.tar"), candidates(part), data)
        assets = sim / "assets/downloads"
        if assets.is_dir():
            archive_group(
                ops / (lane + "-assets.tar"),
                (
                    p
                    for p in sorted(assets.rglob("*"))
                    if p.is_file()
                    and not p.is_symlink()
                    and not any(x.startswith(".") for x in p.relative_to(assets).parts)
                ),
                data,
            )
        if not (sim / "output").exists():
            continue
        for group in sorted((sim / "output").iterdir()):
            if not group.is_dir() or group.is_symlink() or group.name.startswith("."):
                continue
            if group.name == "initial-runs":
                for run in sorted(group.glob("initial_*")):
                    boundary = source_boundary(run)
                    trials.append(dict(lane=lane, **boundary))
                    files = list(candidates(run))
                    # A live run is restarted from its validated start on a fresh GPU.
                    # Do not promote a completion file appearing after the cutoff.
                    if not boundary["result_and_actions"]:
                        files = [
                            p
                            for p in files
                            if p.name
                            not in ("actions.npz", "result.json", "timing.json")
                        ]
                    archive_group(ops / (lane + "-" + run.name + ".tar"), files, data)
            elif group.name == "initial-collection":
                for run in sorted(
                    p for p in group.iterdir() if p.is_dir() and not p.is_symlink()
                ):
                    capture = run / "capture"
                    manifest, qc = capture / "capture.json", capture / "qc.json"
                    sealed = (
                        manifest.is_file()
                        and qc.is_file()
                        and json.loads(text_bytes(manifest)).get("complete") is True
                    )
                    files = list(candidates(run))
                    if not sealed:
                        files = [p for p in files if capture not in p.parents]
                    else:
                        checksums = json.loads(text_bytes(qc)).get("sha256", {})
                        for name in ("policy.hdf5", "audit.hdf5"):
                            with (capture / name).open("rb") as source:
                                if hashlib.file_digest(
                                    source, "sha256"
                                ).hexdigest() != checksums.get(name):
                                    raise ValueError(
                                        f"Sealed capture hash mismatch: {run.name}/{name}"
                                    )
                    archive_group(
                        ops / (lane + "-collection-" + run.name + ".tar"), files, data
                    )
            elif group.name.startswith(
                ("formal-", "prefix-", "development-", "training-", "initial-")
            ):
                archive_group(
                    ops / (lane + "-" + group.name + ".tar"), candidates(group), data
                )
    tooling_revision = command(["git", "-C", str(PROJECT), "rev-parse", "HEAD"])
    migrated = r / "continuity-runtime/project-source.json"
    scientific = json.loads(migrated.read_bytes()) if migrated.is_file() else {}
    revision = (
        scientific["scientific_commit"]
        if scientific.get("tooling_commit") == tooling_revision
        else tooling_revision
    )
    overlay_hashes = {
        p.relative_to(overlay).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in overlay.rglob("*")
        if p.is_file()
    }
    metadata = {
        "started_utc": start,
        "staged_utc": utc(),
        "official_commit": OFFICIAL,
        "project_commit": revision,
        "tooling_commit": tooling_revision,
        "project_overlay_sha256": overlay_hashes,
        "boot_id_sha256": hashlib.sha256(
            Path("/proc/sys/kernel/random/boot_id").read_bytes().strip()
        ).hexdigest(),
        "canonical_data": str(data),
        "trials": trials,
        "images": ids,
        "round_state": json.loads((r / "round-transition/state.json").read_bytes()),
        "credential_source": "fresh authorized login on target host",
    }
    dump(stage / "runtime/state.json", metadata)
    return metadata


def expand(payload, dest):
    # Never extract over an existing installation. The caller renames the complete tree into place.
    for f in payload.iterdir():
        if f.name != "operations":
            os.rename(f, dest / f.name)
    for p in sorted((payload / "operations").glob("*.tar")):
        with tarfile.open(p, "r:") as packed:
            for item in packed:
                name = continuity.safe_name(item.name)
                if not item.isfile() or name.split("/")[0] not in (
                    "phyrc-initial",
                    *LANES,
                ):
                    raise ValueError(
                        f"Unexpected member in operational bundle {p.name}"
                    )
                out = dest / name
                out.parent.mkdir(parents=True, exist_ok=True)
                if out.exists():
                    with out.open("rb") as existing, packed.extractfile(item) as source:
                        if (
                            hashlib.file_digest(existing, "sha256").digest()
                            != hashlib.file_digest(source, "sha256").digest()
                        ):
                            raise ValueError(f"Conflicting restored members for {name}")
                else:
                    with out.open("xb") as w, packed.extractfile(item) as source:
                        shutil.copyfileobj(source, w, 4 << 20)
                    out.chmod(item.mode & 0o777)
    subprocess.run(
        [
            sys.executable,
            "-m",
            "participant.initial_experiment.freeze_model",
            "--root",
            str(dest / "phyrc-initial"),
            "--materialize",
        ],
        cwd=PROJECT,
        check=True,
    )


def install_restore(dest, work, args, receipt_path):
    # /data is often an existing volume mount. Stage and rename on that same
    # filesystem, then use the saved inode list to resume after an interruption.
    dest.mkdir(mode=0o700, parents=True, exist_ok=True)
    txn = dest / ".phyrc-restore"
    exempt = {work} if work.parent == dest else set()
    exempt.add(dest / "lost+found")
    journal = txn / "install.json"
    request = {"repository_args": args}
    if txn.exists():
        if (
            txn.is_symlink()
            or not (txn / "request.json").is_file()
            or json.loads((txn / "request.json").read_bytes()) != request
        ):
            raise ValueError("Existing restoration belongs to a different request")
    else:
        if any(p not in exempt for p in dest.iterdir()):
            raise ValueError("Restore destination contains existing data")
        txn.mkdir(mode=0o700)
        dump(txn / "request.json", request)
    with (txn / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        prepared = txn / "expanded"
        if not journal.exists():
            if any(p not in exempt and p != txn for p in dest.iterdir()):
                raise ValueError("Restore destination changed during preparation")
            # These paths exist only inside our own tagged, uncommitted transaction.
            for sub in (txn / "payload", prepared):
                if sub.exists():
                    shutil.rmtree(sub)
            continuity.main(
                [
                    "restore",
                    *args,
                    "--dest",
                    str(txn / "payload"),
                    "--receipt",
                    str(txn / "receipt.json"),
                ]
            )
            prepared.mkdir()
            expand(txn / "payload", prepared)
            shutil.copy2(txn / "receipt.json", prepared / "restore-receipt.json")
            rows = {p.name: p.stat().st_ino for p in prepared.iterdir()}
            dump(txn / "install.tmp", rows)
            os.replace(txn / "install.tmp", journal)
        rows = json.loads(journal.read_bytes())
        for name, inode in rows.items():
            if "/" in continuity.safe_name(name):
                raise ValueError("Unexpected installation root")
            source, target = prepared / name, dest / name
            if target.exists():
                if source.exists() or target.stat().st_ino != inode:
                    raise ValueError(f"Existing file blocks restore: {name}")
                continue
            if source.stat().st_ino != inode:
                raise ValueError(f"Staged file changed: {name}")
            source.rename(target)
        if receipt_path:
            receipt_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(txn / "receipt.json", receipt_path)
        shutil.rmtree(txn)
    print(f"Restored verified experiment files into {dest}; no simulation launched.")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="op", required=True)
    for name in ("backup", "restore", "verify"):
        s = sub.add_parser(name)
        s.add_argument("--repo", default=REPOSITORY)
        s.add_argument("--work", type=Path, default=Path("/data/phyrc-continuity"))
        s.add_argument("--snapshot")
        s.add_argument("--receipt", type=Path)
        if name == "backup":
            s.add_argument("--data", type=Path, default=Path("/data"))
            s.add_argument("--model-snapshot", type=Path, help=argparse.SUPPRESS)
            s.add_argument(
                "--retry-pending",
                action="store_true",
                help="Retry a fully staged previous backup first",
            )
        else:
            s.add_argument("--revision")
            if name == "restore":
                s.add_argument("--dest", type=Path, required=True)
    a = cli.parse_args()
    os.umask(0o077)
    work = a.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    if a.op == "backup":
        with (work / "backup.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            tag = a.snapshot or datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
            tag = continuity.validate_tag(tag)
            pending = work / "pending"
            pending.mkdir(exist_ok=True)
            if not a.snapshot and a.retry_pending:
                previous = sorted(pending.glob("*/metadata.json"))
                if previous:
                    tag = previous[0].parent.name
            directory = pending / tag
            if not (directory / "metadata.json").is_file():
                with tempfile.TemporaryDirectory(
                    dir=pending, prefix=".building-"
                ) as tmp:
                    stage = Path(tmp) / "payload"
                    stage.mkdir()
                    meta = freeze(a.data.resolve(), work, stage, a.model_snapshot)
                    mp = Path(tmp) / "metadata.json"
                    dump(
                        mp,
                        {
                            k: meta[k]
                            for k in (
                                "started_utc",
                                "staged_utc",
                                "official_commit",
                                "project_commit",
                                "boot_id_sha256",
                            )
                        },
                    )
                    # Only complete payload + metadata are advertised to the network retry.
                    ready = Path(tmp) / "ready"
                    ready.mkdir()
                    stage.rename(ready / "payload")
                    mp.rename(ready / "metadata.json")
                    ready.rename(directory)
            receipt = a.receipt or work / "receipts" / (tag + ".json")
            continuity.main(
                [
                    "backup",
                    "--repo",
                    a.repo,
                    "--snapshot",
                    tag,
                    "--source",
                    str(directory / "payload"),
                    "--metadata",
                    str(directory / "metadata.json"),
                    "--scratch",
                    str(work / "scratch"),
                    "--receipt",
                    str(receipt),
                ]
            )
            # The short sidecars are written by the bundler only after the model ZIP is sealed.
            marks = sorted(
                (directory / "payload/phyrc-initial").glob("bundle-[AB]-*.zip.sha256")
            )
            temp_index = work / "published-models.tmp"
            temp_index.write_bytes(b"".join(mark.read_bytes() for mark in marks))
            os.replace(temp_index, work / "published-models")
            shutil.rmtree(directory)
        return
    args = ["--repo", a.repo, "--scratch", str(work / "scratch")]
    if a.snapshot:
        args += ["--snapshot", a.snapshot]
    if a.revision:
        args += ["--revision", a.revision]
    if a.op == "verify":
        continuity.main(
            ["verify", *args, *(["--receipt", str(a.receipt)] if a.receipt else [])]
        )
        return
    dest = a.dest.resolve()
    install_restore(dest, work, args, a.receipt)


if __name__ == "__main__":
    main()
