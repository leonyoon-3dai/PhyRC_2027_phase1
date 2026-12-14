"""Build a portable copy of the CP3 gallery from the checked-out public media."""
import argparse
import base64
import hashlib
import json
from pathlib import Path


def build(target):
    root = Path(__file__).resolve().parent
    index = (root / "index.html").read_text(encoding="utf-8")
    placeholder = "const embedded={};"
    if index.count(placeholder) != 1:
        raise ValueError("Gallery template has changed")
    records = json.loads((root / "records.json").read_bytes())
    embedded = {}
    for row in [*records["runs"], records["comparison"]]:
        stem = Path(row["video"]).stem
        for suffix, mime in ((".mp4", "video/mp4"), ("-poster.jpg", "image/jpeg")):
            name = stem + suffix
            data = (root / "media" / name).read_bytes()
            if hashlib.sha256(data).hexdigest() != records["asset_sha256"][name]:
                raise ValueError(f"Media checksum mismatch: {name}")
            encoded = base64.b64encode(data).decode("ascii")
            embedded[name] = f"data:{mime};base64,{encoded}"
    with target.open("x", encoding="utf-8") as out:
        out.write(index.replace(placeholder, "const embedded=" + json.dumps(embedded) + ";"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New HTML file")
    build(parser.parse_args().output)
