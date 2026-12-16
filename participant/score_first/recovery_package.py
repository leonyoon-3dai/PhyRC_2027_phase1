"""Build the S02 Python policy with the same pinned MLP v3 as S01."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from . import chunk_package, offline_package, submission_package
from .check_zip import digest


WEIGHTS_SHA256 = "f8814efbf34283b34f2e6effc5be85fa7df1875dbccfd1743ba0c5a0f6ee61a0"
ENTRY = '''"""Public RGB-D policy with wrist recovery."""
from pathlib import Path
import sys


def load_policy(checkpoint, observation_space, action_space):
    folder = str(Path(__file__).resolve().parent)
    if folder not in sys.path:
        sys.path.insert(0, folder)
    from wrist_control.advisor_weights import PARAMS
    from wrist_control.recovery_entry import RecoveryPolicy
    from wrist_control.wrist_mlp import WristMLP
    return RecoveryPolicy(model=WristMLP(*PARAMS))
'''


def sources():
    return sorted({*submission_package.sources(), Path(__file__), offline_package.SOURCE / "recovery_entry.py"})


def build(dest, weights):
    weights = Path(weights)
    if not weights.is_file() or digest(weights) != WEIGHTS_SHA256:
        raise ValueError("S02 requires the fixed R70 MLP v3 checkpoint")
    with TemporaryDirectory() as tmp:
        base = Path(tmp) / "base.zip"
        submission_package.build(base, weights)
        with ZipFile(base) as archive:
            files = {key: archive.read(key).decode("utf-8") for key in archive.namelist()}
    if digest(weights) != WEIGHTS_SHA256:
        raise ValueError("MLP checkpoint changed during build")
    compile(ENTRY, "policy.py", "exec")
    files["policy.py"] = ENTRY
    files["wrist_control/recovery_entry.py"] = offline_package.module("recovery_entry")
    return chunk_package.write_archive(dest, files)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--weights", required=True, type=Path)
    print(build(**vars(parser.parse_args())))
