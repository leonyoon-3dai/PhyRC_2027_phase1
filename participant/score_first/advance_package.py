"""Build a Python-only wrist continuation or zero-start candidate with the fixed MLP v3.

The command-line default is a practice bundle. Use --full for the independent
zero-start policy. The two modes always have different entry points and hashes.
"""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from . import chunk_package, offline_package, recovery_package


VARIANTS = tuple(f"advance-{i:02d}" for i in range(14))
WEIGHTS_SHA256 = recovery_package.WEIGHTS_SHA256
EXTRA = ("entry_carry", "advance_entry")
ENTRY = '''"""Public RGB-D controller."""
from pathlib import Path
import sys


def load_policy(checkpoint, observation_space, action_space):
    folder = str(Path(__file__).resolve().parent)
    if folder not in sys.path:
        sys.path.insert(0, folder)
    from wrist_control.advisor_weights import PARAMS
    from wrist_control.advance_entry import {controller}
    from wrist_control.wrist_mlp import WristMLP
    return {controller}(variant={variant!r}, model=WristMLP(*PARAMS))
'''


def sources():
    """Installed source paths used when rebuilding either kind of archive."""
    return sorted({*recovery_package.sources(), Path(__file__),
                   *(offline_package.SOURCE / (name + ".py") for name in EXTRA)})


def build(dest, weights, variant, *, practice=True):
    """Use the frozen S02 pickup and wrist modules. Never package a captured state."""
    if type(practice) is not bool or type(variant) is not str or variant not in VARIANTS:
        raise ValueError("Expected a supported arm motion and an explicit boolean practice mode")
    with TemporaryDirectory() as tmp:
        base = Path(tmp) / "s02.zip"
        recovery_package.build(base, weights)
        with ZipFile(base) as archive:
            files = {name: archive.read(name).decode("utf-8") for name in archive.namelist()}
    for name in EXTRA:
        files[f"wrist_control/{name}.py"] = offline_package.module(name)
    controller = "AdvancePractice" if practice else "AdvancePolicy"
    files["policy.py"] = ENTRY.format(controller=controller, variant=variant)
    compile(files["policy.py"], "policy.py", "exec")
    return chunk_package.write_archive(dest, files)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--weights", required=True, type=Path)
    parser.add_argument("--variant", required=True, choices=VARIANTS)
    parser.add_argument("--full", action="store_false", dest="practice", help="Start from the initial observation")
    print(build(**vars(parser.parse_args(argv))))


if __name__ == "__main__":
    main()
