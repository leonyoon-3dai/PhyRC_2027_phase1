"""Restore the two immutable public upstream snapshots needed for SmolVLA offline."""

import argparse
from pathlib import Path

from huggingface_hub import snapshot_download


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    snapshot_download(
        "lerobot/smolvla_base",
        revision="5e8d12a6e2975b0e5e5fce7c8caf47c371d257b6",
        local_dir=args.out / "base",
        allow_patterns=["README.md", "config.json", "model.safetensors"],
    )
    snapshot_download(
        "HuggingFaceTB/SmolVLM2-500M-Video-Instruct",
        revision="4cde9d208e19519c36917aa170fffc7e381aa0ad",
        local_dir=args.out / "vlm",
        allow_patterns=["*.json", "*.txt", "README.md"],
    )


if __name__ == "__main__":
    main()
