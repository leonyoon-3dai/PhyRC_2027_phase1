"""Reproducible public-observation policy for the fixed wrist comparisons."""
import argparse
from pathlib import Path

from . import advised_package, chunk_package, hold_package, offline_package
from .bridge_profiles import ADAPTIVE, ALIGN, ANCHOR, TWIN, CARRY, BRIDGES as BRIDGE, MEASURED as VARIANTS
from .wrist_mlp import WristMLP


MODELS = ("geometry", "mlp", "act", "smol")
BRIDGE_MODULES = ("entry_bridge", "entry_stages")
PAIRED_MODULES = ("entry_anchor", "entry_align")
TWIN_MODULES = ("entry_twin",)
CARRY_MODULES = ("entry_carry",)
ADAPTIVE_MODULES = ("bridge_profiles", "entry_adaptive")
MODULES = (*offline_package.MODULES, *hold_package.EXTRA, "measured_entry")
ENTRY = '''"""Same autonomous wrist controller for full and restored public observations."""
from pathlib import Path
import sys


def load_policy(checkpoint, observation_space, action_space):
    folder = Path(__file__).resolve().parent
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))
    from wrist_control.{module} import {policy}
{imports}    return {policy}(variant={variant!r}{args})
'''


def sources(model):
    """Installed inputs required to reproduce a release without running its ZIP."""
    names = (*MODULES, *BRIDGE_MODULES, *ADAPTIVE_MODULES, *PAIRED_MODULES, *TWIN_MODULES, *CARRY_MODULES, "offline_package", "hold_package", "trajectory_package",
             "measured_package", "chunk_package", "advised_package", "wrist_mlp")
    files = {offline_package.SOURCE / (name+".py") for name in names}
    if model in ("act", "smol"):
        files.update(chunk_package.sources(model))
    return sorted(files)


def build(dest, model, checkpoint=None, variant="measured"):
    if model not in MODELS or variant not in VARIANTS or (model == "geometry") != (checkpoint is None):
        raise ValueError("Expected a supported variant and exactly one checkpoint for each learned policy")
    contents = {"wrist_control/__init__.py": ""}
    imports = args = ""
    if model in ("act", "smol"):
        contents = chunk_package.contents_for(model, checkpoint)
        imports = "    from wrist_control.chunk_runtime import Local\n"
        args = f", predictor=Local(folder, {model!r})"
    elif model == "mlp":
        network = WristMLP.load(checkpoint)
        params = tuple(a.tolist() for a in network.params)
        contents["wrist_control/advisor_weights.py"] = f"PARAMS = {params!r}\n"
        contents["wrist_control/wrist_mlp.py"] = advised_package.inference_module()
        imports = ("    from wrist_control.advisor_weights import PARAMS\n"
                   "    from wrist_control.wrist_mlp import WristMLP\n")
        args = ", model=WristMLP(*PARAMS)"
    if variant in BRIDGE and model != "mlp":
        raise ValueError("The paired wrist campaign uses the frozen MLP")
    modules = MODULES + (BRIDGE_MODULES if variant in BRIDGE else ())
    module, policy = "measured_entry", "MeasuredPolicy"
    if variant in ADAPTIVE:
        modules += ADAPTIVE_MODULES
        module, policy = "entry_adaptive", "AdaptivePolicy"
    if variant in ALIGN+ANCHOR:
        modules += ADAPTIVE_MODULES+PAIRED_MODULES
        module, policy = "entry_align", "PairedPolicy"
    if variant in TWIN:
        modules += ("bridge_profiles", *TWIN_MODULES)
        module, policy = "entry_twin", "TwinPolicy"
    if variant in CARRY:
        modules += ("bridge_profiles", *TWIN_MODULES, *CARRY_MODULES)
        module, policy = "entry_carry", "CarryPolicy"
    for name in modules:
        contents[f"wrist_control/{name}.py"] = offline_package.module(name)
    contents["policy.py"] = ENTRY.format(imports=imports, args=args, variant=variant,
                                         module=module, policy=policy)
    compile(contents["policy.py"], "policy.py", "exec")
    return chunk_package.write_archive(dest, contents)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    parser.add_argument("model", choices=MODELS)
    parser.add_argument("--checkpoint", type=Path)
    parser.add_argument("--variant", choices=VARIANTS, default="measured")
    print(build(**vars(parser.parse_args())))
