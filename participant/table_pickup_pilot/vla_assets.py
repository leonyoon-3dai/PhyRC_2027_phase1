"""Download versioned official OpenPI base tensors and tokenizer, checking each hash."""

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import shutil
import urllib.parse
import urllib.request



def official_inventory():
    bucket = "openpi-assets"
    listing = "https://storage.googleapis.com/storage/v1/b/openpi-assets/o?"
    prefix = "checkpoints/pi05_base/"
    query = dict(
        prefix=prefix + "params/", fields="items(name,size,generation,md5Hash,crc32c),nextPageToken"
    )
    rows = []
    while True:
        with urllib.request.urlopen(listing + urllib.parse.urlencode(query)) as stream:
            page = json.load(stream)
        rows.extend(dict(item, bucket=bucket, path=item["name"][len(prefix) :]) for item in page["items"])
        if "nextPageToken" not in page:
            break
        query["pageToken"] = page["nextPageToken"]
    rows.append(
        dict(
            bucket="big_vision",
            name="paligemma_tokenizer.model",
            path="tokenizer.model",
            size="4264023",
            generation="1711547605575873",
            md5Hash=base64.b64encode(bytes.fromhex("1420adc9856720a559e8a87284b195e2")).decode(),
        )
    )

    return rows


def download(root, inventory=None):
    rows = json.loads(inventory.read_bytes()) if inventory else official_inventory()

    def fetch(row):
        path = Path(row["path"])
        if path.is_absolute() or ".." in path.parts or not path.parts:
            raise ValueError(f"Invalid model object path: {path}")
        if (row["bucket"], row["name"]) != ("openpi-assets", "checkpoints/pi05_base/" + str(path)) and (
            row["bucket"], row["name"], str(path)
        ) != ("big_vision", "paligemma_tokenizer.model", "tokenizer.model"):
            raise ValueError(f"Unexpected model object: {path}")

        target = root / row["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        url = "https://storage.googleapis.com/" + row["bucket"] + "/" + urllib.parse.quote(row["name"])

        def valid(path):
            if not path.is_file():
                return False
            with path.open("rb") as stream:
                if "md5Hash" in row:
                    checksum = hashlib.file_digest(stream, "md5").digest()
                    return base64.b64encode(checksum).decode() == row["md5Hash"]
                import google_crc32c
                crc = google_crc32c.Checksum()
                for block in iter(lambda: stream.read(4 << 20), b""):
                    crc.update(block)
                return base64.b64encode(crc.digest()).decode() == row["crc32c"]

        tmp = target.with_suffix(target.suffix + ".part")
        if valid(tmp):
            tmp.replace(target)
        if not valid(target):
            with (
                urllib.request.urlopen(url + "?generation=" + row["generation"], timeout=240) as src,
                tmp.open("wb") as dest,
            ):
                shutil.copyfileobj(src, dest, length=4 << 20)
            if not valid(tmp):
                raise ValueError(f"download checksum mismatch {target}")
            tmp.replace(target)
        return target.stat().st_size

    with ThreadPoolExecutor(max_workers=6) as pool:
        sizes = list(pool.map(fetch, rows))
    for row, size in zip(rows, sizes):
        row["size"] = size
    (root / "source-objects.json").write_text(json.dumps(rows, indent=2) + "\n")
    print(f"Verified {len(rows)} objects, {sum(sizes):,} bytes")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("--inventory", type=Path, help="Reuse a saved source-objects.json with the original object generations")
    args = p.parse_args()
    download(args.root, args.inventory)
