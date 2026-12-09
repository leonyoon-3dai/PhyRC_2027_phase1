"""Run in the extracted ZIP directory, with the project off sys.path."""

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import sys
from time import perf_counter

import numpy as np


def probe(folder, contract):
    spec = importlib.util.spec_from_file_location('phyrc_submitted_policy', folder / 'policy.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    import torch
    dims = contract['default_dimensions']
    allowed = contract['profiles']['actor_rgbd']['include_availability']
    obs = {k: np.zeros(tuple(dims.get(d, d) for d in s['shape']), dtype=s['dtype'])
           for k, s in contract['observations'].items() if s['availability'] in allowed}
    agent = module.load_policy(checkpoint=folder / 'checkpoint.pt',
                               observation_space=None, action_space=SimpleNamespace(shape=(2, 9)))
    if not torch.cuda.is_available():
        torch.set_num_threads(1)
    agent.reset()
    # Reset in the middle of a chunk. Only synthetic public values are used here.
    first = agent(obs)
    agent.reset()
    np.testing.assert_allclose(first, agent(obs), atol=1e-5)
    times = []
    for i in range(110):
        obs['rgb'].fill((17 * i) % 256)
        start = perf_counter()
        value = agent(obs)
        elapsed = (perf_counter() - start) * 1000
        if (value.shape != (2, 9) or value.dtype != np.float32
                or not np.isfinite(value).all() or np.max(np.abs(value)) > 1):
            raise ValueError('Invalid live action contract')
        if i >= 10:
            times.append(elapsed)
    peak = torch.cuda.max_memory_allocated() if torch.cuda.is_available() else None
    return dict(input='synthetic actor_rgbd, warm process, no simulator', calls=len(times),
                device=torch.cuda.get_device_name() if peak is not None else 'cpu',
                torch=str(torch.__version__), mean_ms=np.mean(times), p95_ms=np.percentile(times, 95),
                torch_peak_allocated_bytes=peak)


if __name__ == '__main__':
    print(json.dumps(probe(Path.cwd(), json.loads(Path(sys.argv[1]).read_bytes())), allow_nan=False))
