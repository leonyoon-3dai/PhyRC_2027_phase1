"""Build the Python-only R2 wrist policy ZIP from a validated MLP checkpoint."""
import argparse
import ast
import hashlib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from . import offline_package
from .wrist_mlp import WristMLP


ENTRY = '''"""Self-contained policy adapter for the public 20 Hz interface."""
from functools import partial
from pathlib import Path
import sys


def load_policy(checkpoint, observation_space, action_space):
    folder = str(Path(__file__).resolve().parent)
    if folder not in sys.path:
        sys.path.insert(0, folder)
    from wrist_control.offline_policy import WristPolicy
    from wrist_control.advised_entry import AdvisedEntry
    from wrist_control.advisor_weights import PARAMS
    from wrist_control.wrist_mlp import WristMLP
    policy = WristPolicy()
    policy.entry_factory = partial(AdvisedEntry, model=WristMLP(*PARAMS))
    return policy
'''


def inference_module(sources=offline_package):
    source, boundary, _ = sources.module("wrist_mlp").partition("\ndef _verify(")
    if not boundary:
        raise ValueError("Missing wrist MLP training boundary")
    tree = ast.parse(source)
    tree.body = [node for node in tree.body if not (
        isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
        or isinstance(node, ast.Import) and node.names[0].name in ("hashlib", "json")
        or isinstance(node, ast.ImportFrom) and node.module == "pathlib")]
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "WristMLP":
            node.body = [item for item in node.body if not (
                isinstance(item, ast.FunctionDef) and item.name in ("save", "load"))]
    return ast.unparse(tree) + "\n"


def build(dest, checkpoint, *, sources=offline_package):
    model = WristMLP.load(checkpoint)
    params = tuple(a.tolist() for a in model.params)
    contents = {"policy.py": ENTRY, "wrist_control/__init__.py": "",
                "wrist_control/advisor_weights.py": f"PARAMS = {params!r}\n",
                "wrist_control/wrist_mlp.py": inference_module(sources)}
    for name in (*sources.MODULES, "advised_entry"):
        contents[f"wrist_control/{name}.py"] = sources.module(name)
    with ZipFile(dest, "x") as archive:
        for name, source in sorted(contents.items()):
            item = ZipInfo(name)
            item.external_attr = 0o100644 << 16
            archive.writestr(item, source.encode(), compress_type=ZIP_DEFLATED)
    return hashlib.sha256(Path(dest).read_bytes()).hexdigest()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("checkpoint", type=Path)
    args = parser.parse_args()
    print(build(args.output, args.checkpoint))
