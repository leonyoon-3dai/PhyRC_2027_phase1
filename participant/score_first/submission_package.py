"""Build the Python-only S01 policy from the fixed R70 motion and MLP modules."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from . import chunk_package, measured_package, offline_package


ENTRY = '''"""Autonomous public RGB-D policy."""
from pathlib import Path
import sys


def load_policy(checkpoint, observation_space, action_space):
    folder = str(Path(__file__).resolve().parent)
    if folder not in sys.path:
        sys.path.insert(0, folder)
    from wrist_control.advisor_weights import PARAMS
    from wrist_control.submission_entry import SubmissionPolicy
    from wrist_control.wrist_mlp import WristMLP
    return SubmissionPolicy(model=WristMLP(*PARAMS))
'''


def sources():
    return sorted([*measured_package.sources("mlp"), *(
        offline_package.SOURCE / (name + ".py") for name in ("submission_entry", "submission_package"))])


def build(dest, weights):
    with TemporaryDirectory() as tmp:
        base = Path(tmp) / "twin.zip"
        measured_package.build(base, "mlp", weights, "bridge-twin1")
        with ZipFile(base) as archive:
            files = {key: archive.read(key).decode("utf-8") for key in archive.namelist()}
    compile(ENTRY, "policy.py", "exec")
    files["policy.py"] = ENTRY
    files["wrist_control/submission_entry.py"] = offline_package.module("submission_entry")
    return chunk_package.write_archive(dest, files)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--weights", required=True, type=Path)
    print(build(**vars(parser.parse_args())))
