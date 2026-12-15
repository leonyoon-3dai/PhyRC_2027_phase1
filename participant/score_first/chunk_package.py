"""Build a deterministic development ZIP for one wrist action model."""
import argparse
import hashlib
from pathlib import Path
from shutil import copyfileobj
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

from . import offline_package


HERE = Path(__file__).resolve().parent
PILOT = HERE.parent / "table_pickup_pilot"
COMMON = ("wrist_mlp", "chunk_data", "upper_entry", "chunk_entry", "chunk_runtime")
PROCESSOR = ("added_tokens.json", "chat_template.json", "config.json",
             "generation_config.json", "merges.txt", "preprocessor_config.json",
             "processor_config.json", "special_tokens_map.json", "tokenizer.json",
             "tokenizer_config.json", "vocab.json")
ENTRY = '''"""Two-robot wrist policy, with one local model per episode runner."""
from pathlib import Path
import sys


def load_policy(checkpoint, observation_space, action_space):
    folder = Path(__file__).resolve().parent
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))
    from wrist_control.chunk_entry import ChunkPolicy
    from wrist_control.chunk_runtime import Local
    return ChunkPolicy(Local(folder, {kind!r}))
'''


def sources(kind):
    if kind not in ("act", "smol"):
        raise ValueError("Expected act or smol")
    files = tuple(HERE/(name+".py") for name in (*COMMON, "chunk_"+kind))
    if kind == "smol":
        files += (PILOT/"smol_model.py",)
    return files + (PILOT/"smol.Dockerfile", PILOT/"smol-requirements.txt")


def inference(path):
    name = path.stem
    source = path.read_text(encoding="utf-8")
    marker = {"chunk_data": "def _training(", "wrist_mlp": "def _verify(",
              "chunk_act": "# TRAINING_ONLY", "chunk_smol": "# TRAINING_ONLY"}.get(name)
    if marker:
        source, split, _ = source.partition(marker)
        if not split:
            raise ValueError("Missing training boundary for "+name)
    source = source.replace("from participant.table_pickup_pilot import smol_model",
                            "from . import smol_model")
    if "from participant." in source or "import participant." in source:
        raise ValueError("Unexpected dependency on checkout in "+name)
    compile(source, str(path), "exec")
    return source


def contents_for(kind, folder):
    extra = sources(kind)
    contents = {"policy.py": ENTRY.format(kind=kind), "wrist_control/__init__.py": ""}
    for name in offline_package.MODULES:
        contents["wrist_control/"+name+".py"] = offline_package.module(name)
    for path in extra:
        if path.suffix == ".py":
            contents["wrist_control/"+path.name] = inference(path)
        else:
            contents["Dockerfile" if path.suffix == ".Dockerfile" else path.name] = path
    names = ["model.pt"] if kind == "act" else [
        "config.json", "bundle.json", "norm.json", "model.safetensors",
        *("processor/"+name for name in PROCESSOR)]
    root = Path(folder).resolve(strict=True)
    for name in names:
        path = root / name
        if path.resolve(strict=True) != path or not path.is_file() or not path.stat().st_size:
            raise ValueError("Invalid wrist checkpoint file")
        contents["weights/"+name] = path
    return contents


def write_archive(dest, contents):
    with ZipFile(dest, "x") as z:
        for name, src in sorted(contents.items()):
            info = ZipInfo(name)
            info.external_attr = 0o100644 << 16
            info.compress_type = ZIP_STORED if name.endswith((".pt", ".safetensors")) else ZIP_DEFLATED
            if isinstance(src, Path):
                with z.open(info, "w") as target, src.open("rb") as source:
                    copyfileobj(source, target, 1024*1024)
            else:
                z.writestr(info, src.encode())
    with Path(dest).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def build(dest, kind, folder):
    return write_archive(dest, contents_for(kind, folder))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("kind", choices=("act", "smol"))
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    print(build(args.output, args.kind, args.folder))
