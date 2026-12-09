import json

import h5py
import numpy as np
import pytest

from participant.first_submission.cache import sha256
from participant.table_pickup_pilot.cnn import read_arrays, read_clips


def test_clip_boundaries_and_checksum(tmp_path):
    rows = []
    for split in ("train", "val"):
        path = tmp_path / f"{split}.h5"
        with h5py.File(path, "w") as h5:
            h5["rgb32"] = np.zeros((2, 5, 3, 32, 32), np.uint8)
            h5["state76"] = np.zeros((2, 76), np.float32)
            h5["actions"] = np.zeros((2, 18), np.float32)
            h5["step"] = [4, 5]
        rows.append(dict(id=split, split=split, path=path.name, sha256=sha256(path),
                         source_group=split, source_id=split, transitions=2,
                         source_start=4, source_stop=6))
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"episodes": rows}))
    splits, _ = read_clips(tmp_path)
    clip = splits["train"][0]
    assert read_arrays(clip, None, None)[2].shape == (2, 18)

    rows[1]["source_group"] = "train"
    manifest.write_text(json.dumps({"episodes": rows}))
    with pytest.raises(ValueError, match="crosses the split"):
        read_clips(tmp_path)
    with h5py.File(clip.path, "r+") as h5:
        h5["step"][1] = 6
    with pytest.raises(ValueError, match="Changed clip"):
        read_arrays(clip, None, None)
