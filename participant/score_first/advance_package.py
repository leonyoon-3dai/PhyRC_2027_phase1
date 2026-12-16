"""Build a Python-only wrist continuation or zero-start candidate with the fixed MLP v3.

The command-line default is a practice bundle. Use --full for the independent
zero-start policy. The two modes always have different entry points and hashes.
"""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from . import chunk_package, offline_package, recovery_package


VARIANTS = tuple(f"advance-{i:02d}" for i in range(34))
FULL_VARIANTS = VARIANTS[:26]
CONTINUOUS_VARIANTS = VARIANTS[26:30]
FINAL_VARIANTS = VARIANTS[30:]
REGRASP_VARIANTS = ("advance-31", "advance-33")
CUFF_VARIANTS = VARIANTS[14:22]
RESEAT_VARIANTS = VARIANTS[22:26]
WEIGHTS_SHA256 = recovery_package.WEIGHTS_SHA256
EXTRA = ("entry_carry", "advance_entry")
CONTINUOUS = ("carry82", "continuous_entry")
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

CUFF_ENTRY = ENTRY.replace("wrist_control.advance_entry", "wrist_control.cuff_entry")


def loader(variant, *, practice):
    """The existing profiles retain their exact ZIP entry points."""
    if type(practice) is not bool or type(variant) is not str or variant not in VARIANTS:
        raise ValueError("Expected a supported arm motion and an explicit boolean practice mode")
    if variant in FINAL_VARIANTS:
        if not practice:
            raise ValueError("These four recovery experiments require a restored practice observation")
        return ENTRY.replace("wrist_control.advance_entry", "wrist_control.final_entry").format(
            controller="FinalPractice", variant=variant)
    if variant in CONTINUOUS_VARIANTS:
        if not practice:
            raise ValueError("This profile is supported only in left-wrist continuation practice")
        return ENTRY.replace("wrist_control.advance_entry", "wrist_control.continuous_entry").format(
            controller="ContinuousPractice", variant=variant)
    if variant in RESEAT_VARIANTS:
        controller = "ReseatPractice" if practice else "ReseatPolicy"
        return ENTRY.replace("wrist_control.advance_entry", "wrist_control.reseat_entry").format(
            controller=controller, variant=variant)
    cuff = variant in CUFF_VARIANTS
    controller = ("Cuff" if cuff else "Advance") + ("Practice" if practice else "Policy")
    return (CUFF_ENTRY if cuff else ENTRY).format(controller=controller, variant=variant)


def sources():
    """Installed source paths used when rebuilding either kind of archive."""
    return sorted({*recovery_package.sources(), Path(__file__),
                   *(offline_package.SOURCE / (name + ".py") for name in (*EXTRA, "cuff_entry", "reseat_entry", *CONTINUOUS,
                                                                          "final_entry", "regrasp_entry"))})


def build(dest, weights, variant, *, practice=True):
    """Use the frozen S02 pickup and wrist modules. Never package a captured state."""
    entry = loader(variant, practice=practice)
    with TemporaryDirectory() as tmp:
        base = Path(tmp) / "s02.zip"
        recovery_package.build(base, weights)
        with ZipFile(base) as archive:
            files = {name: archive.read(name).decode("utf-8") for name in archive.namelist()}
    modules = (*EXTRA, "cuff_entry") if variant in CUFF_VARIANTS else EXTRA
    if variant in (*RESEAT_VARIANTS, *CONTINUOUS_VARIANTS):
        modules = (*EXTRA, "cuff_entry", "reseat_entry")
    if variant in CONTINUOUS_VARIANTS:
        modules = (*modules, *CONTINUOUS)
    if variant in FINAL_VARIANTS:
        modules = (*EXTRA, "cuff_entry", "reseat_entry", *CONTINUOUS, "final_entry")
        if variant in REGRASP_VARIANTS:
            modules += ("regrasp_entry",)
    for name in modules:
        files[f"wrist_control/{name}.py"] = offline_package.module(name)
    files["policy.py"] = entry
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
