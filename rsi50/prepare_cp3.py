"""Rebuild the two CP3 projects on a restored server, leaving episode files intact.

Run python -m rsi50.prepare_cp3 with the original Docker image loaded locally.
--root points above data/ in an alternate restoration. --check-only is offline.
No policy, experiment, gallery or simulation service is started.
"""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


CP3 = "2d949c3addc9c224342bf4b9cafbf164d4dcc4cb"
URL = "https://github.com/rirolab/PhyRC_2027_Challenge.git"
IMAGE = "sha256:e29bb5bd2a8b9ea2cdda31597ae8bb1a03f79f599dc67b35c285079535a69051"
# Original A and B matched independently. Hash sorted '<sha256>  <relative path>\n'
# records, including .runtime/ in the names for the second set.
SOURCE = "d8ede8a5bcf2483242f4a8dd757b02d62afdc38f066182b48dd5eaae35ae21a3"
RUNTIME = "d8300b491553deb23e3fa6d38a7791dd8dd049724b7bd0c5ef8dda591f7b6b27"
GENERATED = {
    "Garment/Tops/Modelink/t_shirt.usd":
        "a5dbbb20ab06235cb91f166ad3a4e3049a10fd191d81aac5cd14e7f9bdae19ba",
    "Garment/Tops/Modelink/t_shirt_short.usd":
        "79b16bcbdc19009a0fd942570d37d439e076489000698f22db96c6f85253bba6",
    "Material/Garment/linen_Pumpkin.usd":
        "4ce4087073848cf25d308665857dd5388bb367e2ca98760bba8403c4efdf8acf",
}
# Never install or replace any of these from the build directory.
EXCLUDE = {"cache", "participant", "output", ".git", ".venv", "__pycache__"}


def _directory(path):
    if not path.is_dir() or path.resolve() != path.absolute():
        raise ValueError(f"Expected a real directory without symlinks: {path}")


def _git(project, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0", GIT_ALLOW_PROTOCOL="https")
    return subprocess.check_output(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", *args],
        cwd=project, env=env, stdin=subprocess.DEVNULL, text=True, umask=0o027,
    ).strip()


def _identity(project):
    _directory(project / ".git")
    if (_git(project, "rev-parse", "HEAD") != CP3 or
            _git(project, "status", "--porcelain", "--untracked-files=no")):
        raise ValueError(f"CP3 revision or tracked files changed: {project}")


def _files(folder):
    for p in folder.iterdir():
        if p.is_symlink():
            raise ValueError(f"Unexpected symlink: {p}")
        if p.is_dir():
            if p.name != "__pycache__":
                yield from _files(p)
        elif p.is_file():
            yield p
        else:
            raise ValueError(f"Unexpected file type: {p}")


def _sha(file):
    with file.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _digest(rows):
    return hashlib.sha256("".join(f"{rows[k]}  {k}\n" for k in sorted(rows)).encode()).hexdigest()


def verify(project, *, require_git=True):
    """Read-only byte verification. No Docker or network access."""
    project = Path(project).absolute()
    _directory(project)
    if require_git:
        _identity(project)
    files = {}
    for p in project.iterdir():
        if p.name in EXCLUDE:
            continue
        if p.is_symlink():
            raise ValueError(f"Unexpected symlink: {p}")
        for f in _files(p) if p.is_dir() else (p,):
            if not f.is_file():
                raise ValueError(f"Unexpected file type: {f}")
            files[f.relative_to(project).as_posix()] = _sha(f)
    for name, expected in GENERATED.items():
        path = ".runtime/PhyRC_Sim/Assets/" + name
        if files.get(path) != expected:
            raise ValueError(f"Generated USD mismatch: {path}, found {files.get(path)}")
    source = {k: v for k, v in files.items() if not k.startswith(".runtime/")}
    runtime = {k: v for k, v in files.items() if k.startswith(".runtime/")}
    if len(source) != 115 or _digest(source) != SOURCE:
        raise ValueError(f"CP3 sources or locked downloads differ: {project}")
    if len(runtime) != 49 or _digest(runtime) != RUNTIME:
        raise ValueError(f"CP3 runtime differs: {project}")
    if not os.access(project / "run.sh", os.X_OK):
        raise ValueError(f"Missing execute permission on {project}/run.sh")
    return True


def _build(project, image):
    # The official prepare command uses the image's bundled USD Python runtime.
    actual = subprocess.check_output(
        ["docker", "image", "inspect", "--format", "{{.Id}}", image], text=True
    ).strip()
    if actual != IMAGE:
        raise ValueError(f"Expected the original CP3 image {IMAGE}, found {actual}")
    project.mkdir(mode=0o750)
    project.chmod(0o750)
    _git(project, "init", "--quiet")
    _git(project, "remote", "add", "origin", URL)
    _git(project, "fetch", "--quiet", "--no-tags", "--depth=1", "origin", CP3)
    _git(project, "checkout", "--quiet", "--detach", CP3)
    _identity(project)
    env = dict(os.environ, PHYRC_IMAGE=IMAGE, PYTHONDONTWRITEBYTECODE="1")
    subprocess.run(["./run.sh", "prepare"], cwd=project, env=env, check=True, umask=0o027)
    verify(project)


def _projects(base):
    return (base / "A", base / "parallel" / "B")


def _install(prepared, projects):
    # Reject any collision in either lane before copying. Git metadata and
    # runtime files are independent, never shared through links or alternates.
    verify(prepared)
    parts = [p for p in prepared.iterdir() if p.name not in EXCLUDE] + [prepared / ".git"]
    for dest in projects:
        _directory(dest)
        for p in parts:
            if (dest / p.name).exists() or (dest / p.name).is_symlink():
                raise FileExistsError(f"Will not overwrite existing path: {dest / p.name}")
    for dest in projects:
        for p in parts:
            if p.is_dir():
                shutil.copytree(p, dest / p.name)
            else:
                shutil.copy2(p, dest / p.name)
        verify(dest)


def _permit_simulator(project):
    # CP3 runs as uid 1234 and the operator's primary group. Keep old
    # checkpoints read-only to the simulator. New runs get their own directory.
    for top in (project / "participant", project / "output"):
        _directory(top)
        for path in top.rglob("*"):
            if path.is_symlink() or not (path.is_file() or path.is_dir()):
                raise ValueError(f"Unexpected restored path {path}")
    project.chmod(0o750)
    for top in (project / "participant", project / "output"):
        top.chmod(0o770 if top.name == "output" else 0o750)
        for path in top.rglob("*"):
            path.chmod(0o750 if path.is_dir() else 0o640)


def prepare(base, image=IMAGE):
    """Prepare once in isolation and copy only checked CP3 files to both lanes."""
    base = Path(base).absolute()
    _directory(base)
    remaining = []
    for dest in _projects(base):
        _directory(dest)
        for name in ("participant", "output"):
            _directory(dest / name)
        if (dest / ".git").exists():
            verify(dest)
        elif any(p.name not in EXCLUDE or p.is_symlink() for p in dest.iterdir()):
            raise ValueError(f"Partial or unexpected project files: {dest}")
        else:
            remaining.append(dest)
    if remaining:
        with tempfile.TemporaryDirectory(prefix=".prepare-cp3-", dir=base) as work:
            prepared = Path(work) / "project"
            _build(prepared, image)
            _install(prepared, remaining)
    for project in _projects(base):
        _permit_simulator(project)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("/"), help="Parent of data/")
    parser.add_argument("--image", default=IMAGE, help="Local tag or ID for the exact recorded image")
    parser.add_argument("--check-only", action="store_true", help="Verify prepared projects offline")
    args = parser.parse_args()
    base = args.root / "data/phyrc-ultra-ab"
    if not args.check_only:
        prepare(base, args.image)
    for project in _projects(base):
        verify(project)
        print(f"OK  {project}  CP3 {CP3}, 115 source/asset files and 49 runtime files")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(f"CP3 PREPARATION FAILED  {exc}")
