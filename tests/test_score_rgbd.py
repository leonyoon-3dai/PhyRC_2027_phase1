"""CPU tests for the private, 20 Hz actor_rgbd development trace."""
import json
from pathlib import Path

import h5py
import numpy as np
import pytest

from participant.table_pickup_pilot.eval_isaac import RGBD_FIELDS, record_boundary, rgbd_file, verify_rgbd


def frame(step, previous=None):
    obs = {key: np.zeros(shape, dtype) for key, (dtype, shape) in RGBD_FIELDS.items()}
    obs["simulation_time_s"][...] = 2.75 + step / 20
    obs["rgb"][:, 4, 8, 0] = np.arange(5) + step
    obs["depth"][:, 4, 8] = .75 + step / 16
    obs["depth_valid"][:, 4, 8] = True
    if previous is not None:
        obs["previous_action"][:] = previous
    obs["human_spawn"] = {"forbidden": True}
    return obs


def test_trace_contract_and_alignment(tmp_path):
    contract = json.loads((Path(__file__).parents[1] / "config/policy_interface.json").read_bytes())
    dims = contract["default_dimensions"]
    assert set(RGBD_FIELDS) == set(contract["competition_access"]["allowed_policy_observations"])
    for key, (dtype, shape) in RGBD_FIELDS.items():
        spec = contract["observations"][key]
        assert dtype == spec["dtype"] and shape == tuple(dims.get(d, d) for d in spec["shape"])
    path = tmp_path / "rgbd.hdf5"
    actions = np.linspace(-1, 1, 36, dtype=np.float32).reshape(2, 2, 9)
    with rgbd_file(path, 2) as trace:
        for step in range(3):
            previous = actions[step - 1] if step else None
            record_boundary(trace, step, frame(step, previous), previous)
    verify_rgbd(path, actions)
    with h5py.File(path, "r") as trace:
        assert set(trace) == set(RGBD_FIELDS) | {"actions"}
        for step in range(3):
            expected = frame(step, actions[step - 1] if step else None)
            for key in RGBD_FIELDS:
                np.testing.assert_array_equal(trace[key][step], expected[key])
    with pytest.raises(FileExistsError):
        rgbd_file(path, 2)
    with pytest.raises(ValueError):
        verify_rgbd(path, actions[::-1])
    with h5py.File(path, "r+") as trace:
        trace["simulation_time_s"][1] = 0.
    with pytest.raises(ValueError):
        verify_rgbd(path, actions)


def test_interrupted_trace_and_rejected_gaps(tmp_path):
    path = tmp_path / "rgbd.hdf5"
    action = np.ones((2, 9), np.float32)
    with rgbd_file(path, 2) as trace:
        record_boundary(trace, 0, frame(0), None)
        with pytest.raises(ValueError, match="Nonconsecutive"):
            record_boundary(trace, 2, frame(2, action), action)
        with pytest.raises(ValueError, match="time/action"):
            record_boundary(trace, 1, frame(2, action), action)
        with pytest.raises(ValueError, match="time/action"):
            record_boundary(trace, 1, frame(1), action)
        bad = frame(1, action)
        bad["depth_valid"] = bad["depth_valid"][0]
        with pytest.raises(ValueError, match="depth_valid"):
            record_boundary(trace, 1, bad, action)
        assert trace.attrs["n_obs"] == 1 and trace.attrs["n_actions"] == 0
    with pytest.raises(ValueError):
        verify_rgbd(path, np.stack([action, action]))
