"""Build the standalone, model-free offline-10 development policy."""
import argparse
import hashlib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from . import offline_package


EXTRA = ("upper_entry", "feed_entry", "tracked_entry", "settled_entry")
ENTRY = '''"""Public 20 Hz policy with height correction after both grippers settle."""
from pathlib import Path
import sys


def load_policy(checkpoint, observation_space, action_space):
    folder = str(Path(__file__).resolve().parent)
    if folder not in sys.path:
        sys.path.insert(0, folder)
    from wrist_control.settled_entry import SettledFeedEntry
    from wrist_control.offline_policy import WristPolicy
    policy = WristPolicy()
    policy.entry_factory = SettledFeedEntry
    return policy
'''


def build(dest, *, sources=offline_package):
    contents = {"policy.py": ENTRY, "wrist_control/__init__.py": ""}
    for name in (*sources.MODULES, *EXTRA):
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
    print(build(parser.parse_args().output))
