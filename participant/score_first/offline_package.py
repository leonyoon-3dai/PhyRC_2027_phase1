"""Build a deterministic, Python-only wrist policy ZIP with public geometry."""
import argparse
import ast
import hashlib
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

SOURCE = Path(__file__).resolve().parent
MODULES = ("policy", "hands", "transfer", "hem", "guide", "rim_observation",
           "tip_sections", "forearm_live", "forearm_review", "retention",
           "offline_pickup", "offline_entry", "offline_policy")
ENTRY = '''"""Self-contained policy adapter for the public 20 Hz interface."""
from pathlib import Path
import sys


def load_policy(checkpoint, observation_space, action_space):
    folder = str(Path(__file__).resolve().parent)
    if folder not in sys.path:
        sys.path.insert(0, folder)
    from wrist_control.offline_policy import WristPolicy
    return WristPolicy()
'''


def module(name):
    source = (SOURCE / (name+".py")).read_text(encoding="utf-8")
    if name == "forearm_review":
        # Keep only causal point-cloud operations, without HDF5 or the review CLI.
        tree = ast.parse(source)
        remove = {"_read", "_reference", "_runs", "review", "main"}
        tree.body = [node for node in tree.body if not (
            isinstance(node, ast.FunctionDef) and node.name in remove
            or isinstance(node, ast.If)
            or isinstance(node, ast.Import) and node.names[0].name in ("h5py", "json", "argparse")
            or isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant))]
        source = ast.unparse(tree)+"\n"
    source = source.replace("from participant.score_first import ", "from . import ")
    source = source.replace("from participant.score_first.", "from .")
    compile(source, name+".py", "exec")
    return source


def build(dest):
    contents = {"policy.py": ENTRY, "wrist_control/__init__.py": ""}
    for name in MODULES:
        contents["wrist_control/"+name+".py"] = module(name)
    with ZipFile(dest, "x") as z:
        for key, source in sorted(contents.items()):
            item = ZipInfo(key)
            item.external_attr = 0o100644 << 16
            z.writestr(item, source.encode(), compress_type=ZIP_DEFLATED)
    return hashlib.sha256(Path(dest).read_bytes()).hexdigest()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    print(build(parser.parse_args().output))
