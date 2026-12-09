"""Package the selected full OpenPI LoRA checkpoint with the task's fixed instruction."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
from zipfile import ZipFile, ZipInfo, ZIP_STORED

ROOT = Path(__file__).resolve().parents[2]


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def package(run, base, openpi, dest):
    metrics = json.loads((run / "metrics.json").read_bytes())
    checkpoint = Path(metrics["checkpoint"])
    if metrics["best_step"] < 1 or len(metrics["history"]) != metrics["completed_updates"]:
        raise ValueError("incomplete training evidence")
    dest.mkdir(parents=True, exist_ok=False)
    shutil.copy2(ROOT / "participant/policy.py", dest / "policy.py")
    shutil.copy2(base / "tokenizer.model", dest / "tokenizer.model")
    shutil.copytree(checkpoint / "params", dest / "params")
    shutil.copytree(checkpoint / "assets/phyrc", dest / "norm_stats")
    (dest / "participant").mkdir()
    shutil.copy2(ROOT / "participant/__init__.py", dest / "participant/__init__.py")
    shutil.copytree(
        ROOT / "participant/pi05", dest / "participant/pi05", ignore=shutil.ignore_patterns("__pycache__")
    )
    # OpenPI consumes the global prompt inside the shared input transform.
    # Specialize only this literal; live vision and proprioception use the original adapter.
    pp = dest / "participant/pi05/preprocessing.py"
    lines = pp.read_text().splitlines()
    targets = [i for i, line in enumerate(lines) if line.startswith("PROMPT = ")]
    if len(targets) != 1:
        raise ValueError("unexpected prompt declaration")
    lines[targets[0]] = "PROMPT = " + repr(metrics["prompt"])
    pp.write_text("\n".join(lines) + "\n")
    shutil.copytree(
        openpi / "src", dest / "vendor/openpi/src", ignore=shutil.ignore_patterns("__pycache__")
    )
    shutil.copytree(
        openpi / "packages/openpi-client/src/openpi_client",
        dest / "vendor/openpi/src/openpi_client",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    shutil.copy2(openpi / "LICENSE", dest / "vendor/openpi/LICENSE")
    shutil.copy2(Path(__file__).with_name("vla.Dockerfile"), dest / "Dockerfile")
    for name in ("requirements-additions.txt", "requirements-extra.txt"):
        shutil.copy2(ROOT / "participant/runtime" / name, dest / name)
    config = dict(
        params="params",
        tokenizer="tokenizer.model",
        norm_stats="norm_stats",
        openpi_src="vendor/openpi/src",
        diffusion_steps=10,
        execute_steps=metrics["execute_steps"],
        model="pi05 JAX LoRA",
        source_commit=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        openpi_commit=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=openpi, text=True).strip(),
        train_code_sha256=digest(Path(__file__).with_name("vla_train.py")),
        train_metrics_sha256=digest(run / "metrics.json"),
        manifest_sha256=metrics["manifest_sha256"],
    )
    (dest / "bundle.json").write_text(json.dumps(config, indent=2) + "\n")
    inventory = {str(p.relative_to(dest)): digest(p) for p in sorted(dest.rglob("*")) if p.is_file()}
    (dest / "SHA256.json").write_text(json.dumps(inventory, indent=2) + "\n")
    archive = dest.with_suffix(".zip")
    with ZipFile(archive, "x", compression=ZIP_STORED, allowZip64=True) as z:
        for path in sorted(dest.rglob("*")):
            if path.is_file():
                info = ZipInfo(path.relative_to(dest).as_posix())
                info.external_attr = 0o100644 << 16
                with path.open("rb") as source, z.open(info, "w", force_zip64=True) as target:
                    shutil.copyfileobj(source, target, length=4 << 20)
    sha = digest(archive)
    archive.with_suffix(".zip.sha256").write_text(sha + "  " + archive.name + "\n")
    print(json.dumps(dict(zip=str(archive), bytes=archive.stat().st_size, sha256=sha)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("run", "base", "openpi", "dest"):
        parser.add_argument("--" + arg, type=Path, required=True)
    package(**vars(parser.parse_args()))
