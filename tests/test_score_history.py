"""Reconstruct control history without reading an observation past the requested prefix."""
import numpy as np
import pytest

from participant.score_first.history import reconstruct
from participant.table_pickup_pilot.eval_isaac import RGBD_FIELDS, record_boundary, rgbd_file
from test_score_rgbd import frame


class Controller:
    def reset(self):
        self.tick = 0

    def __call__(self, obs):
        assert set(obs) == set(RGBD_FIELDS)
        assert obs["rgb"][0, 4, 8, 0] == self.tick
        self.tick += 1
        return obs["previous_action"] + np.float32(.125)


@pytest.fixture
def result(tmp_path):
    commands = np.stack([np.full((2, 9), i/8, dtype=np.float32) for i in (1, 2, 3)])
    with rgbd_file(tmp_path/"rgbd.hdf5", len(commands)) as data:
        for step in range(len(commands)+1):
            prior = commands[step-1] if step else None
            record_boundary(data, step, frame(step, prior), prior)
    np.savez(tmp_path/"actions.npz", actions=commands)
    return tmp_path


@pytest.mark.parametrize("stop", [0, 2, 3])
def test_before_next_observation(result, stop):
    first = reconstruct(result, stop, Controller)
    assert first.tick == stop
    assert first is not reconstruct(result, stop, Controller)


def test_reject_invalid_boundary_or_action(result):
    for stop in (-1, 4, True):
        with pytest.raises(ValueError, match="boundary"):
            reconstruct(result, stop, Controller)

    class Different(Controller):
        def __call__(self, obs):
            action = super().__call__(obs)
            if self.tick == 2:
                action[1, 3] += 1e-5
            return action

    assert reconstruct(result, 1, Different).tick == 1
    with pytest.raises(ValueError, match="zero-based action 1"):
        reconstruct(result, 2, Different)
    np.savez(result/"actions.npz", actions=np.zeros((3, 2, 9), dtype=np.float32))
    with pytest.raises(ValueError, match="inconsistent"):
        reconstruct(result, 2, Controller)
