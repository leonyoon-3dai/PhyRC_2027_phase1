"""Run the pinned CP3 garment-table sampler twice per seed, on CPU only.

From the repository root:
    python docs/data-pipeline/check_placement.py

To use the official repository at the pinned revision, point --repo at its root.
The default writes JSON to stdout. --output writes the same bytes to a file.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

import numpy as np


CP3 = "2d949c3addc9c224342bf4b9cafbf164d4dcc4cb"
FILES = {
    "Env_Config/Garment/RandomSpawn.py": "d72e453725e71d4f62e4db39408a9bce12eb638789099dd9ab5dd69fbd879683",
    "Env_Config/Randomization.py": "dafe6944f71dd937c59bff438120e411de1948169de4061ffe23a78bf45f8ee7",
    "Env_StandAlone/Teleop_TShirt_Stretch4_Env.py": "98a16d55a071046b1efb07d387abefe531ec684277b05b309b9758d9f6adb5f0",
}
SEEDS = range(950000, 950256)
# This CPU check measures index-to-prim selection. X values encode the array
# indices only. No scene prim, transform, sensor or physics state is constructed.
INDEX_CENTERS = [[float(i), 0.0, 0.0] for i in range(4)]
INDEX_SIZE = [1.0, 1.0, 1.0]


def audit(repo):
    source = repo.resolve() / "src/PhyRC_Sim"
    for file, expected in FILES.items():
        actual = hashlib.sha256((source / file).read_bytes()).hexdigest()
        if actual != expected:
            raise ValueError(f"File differs from CP3 {CP3}: {file}")
    # Keep both source checkouts read-only. The official module imports NumPy
    # and its shared randomization switch, and does not import Isaac.
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(source))
    from Env_Config.Garment.RandomSpawn import sample_garment_spawn
    from Env_Config.Randomization import spawn_randomization_enabled

    for module in (sample_garment_spawn, spawn_randomization_enabled):
        path = Path(sys.modules[module.__module__].__file__).resolve()
        if not path.is_relative_to(source):
            raise RuntimeError("Sampler import escaped the hash-verified source tree")

    os.environ["STRETCH4_RANDOMIZE"] = "1"
    sequences = []
    for _ in range(2):
        indices = []
        for seed in SEEDS:
            choice = sample_garment_spawn(INDEX_CENTERS, INDEX_SIZE, seed=seed)
            index = choice["table_index"]
            if not (choice["randomized"] and choice["seed"] == seed and choice["table_count"] == 4
                    and index in range(4) and choice["table_prim_path"] == f"/World/garment_table_{index}"):
                raise AssertionError(f"Invalid table-selection record at seed {seed}")
            indices.append(index)
        sequences.append(indices)

    if sequences[0] != sequences[1]:
        raise AssertionError("The two seed-ordered index sequences differ")
    histogram = {str(i): sequences[0].count(i) for i in range(4)}
    if sum(histogram.values()) != len(SEEDS) or 0 in histogram.values():
        raise AssertionError("Expected 256 unique audit seeds with all four tables represented")
    return {
        "scope": "CPU calls to the official seeded garment placement sampler measuring canonical table indices.",
        "official_repository": "https://github.com/rirolab/PhyRC_2027_Challenge",
        "official_commit": CP3,
        "source_sha256_relative_to_src_PhyRC_Sim": FILES,
        "default_four_table_source": "Teleop_TShirt_Stretch4_Env.py uses four offsets and names the four world prims in array order.",
        "numpy_version": np.__version__,
        "seed_purpose": "Reserved for this standalone audit. A/B training, development and held-out seed sets are disjoint.",
        "first_seed_inclusive": SEEDS.start,
        "last_seed_inclusive": SEEDS.stop - 1,
        "unique_seed_count": len(SEEDS),
        "randomization_switch": "STRETCH4_RANDOMIZE=1",
        "geometry": {
            "type": "index-labelled stand-ins for table selection",
            "table_centers_supplied": INDEX_CENTERS,
            "table_size_supplied": INDEX_SIZE,
            "coordinate_outputs_used": False,
        },
        "calls_per_pass": [len(seq) for seq in sequences],
        "same_table_on_repeat": sum(a == b for a, b in zip(*sequences)),
        "index_vector_sha256_per_pass": [hashlib.sha256(bytes(seq)).hexdigest() for seq in sequences],
        "hash_encoding": "One unsigned byte containing the zero-based table index per seed, in increasing seed order.",
        "histogram_first_pass_only": histogram,
        "distinct_table_indices": sorted(set(sequences[0])),
        "simulator_resets": 0,
        "sensor_frames": 0,
        "physics_transitions": 0,
        "new_training_examples": 0,
        "interpretation_ko": "공식 함수의 테이블 번호 선택이 같은 시드에서 재현되는지 측정했다. "
                             "중심 좌표는 인덱스를 구별하는 대체 입력이다. 256개 시드를 두 번 호출했고 "
                             "히스토그램은 첫 회만 집계했다. 로봇 초기화·옷의 낙하와 파지·정책 성능은 측정하지 않았다.",
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    cli.add_argument("--output", type=Path)
    args = cli.parse_args()
    payload = json.dumps(audit(args.repo), indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    if args.output:
        args.output.write_text(payload, encoding="utf-8")
    else:
        print(payload, end="")
