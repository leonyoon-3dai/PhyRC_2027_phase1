"""Public-observation and standalone runner checks, with no simulator or data files."""
import importlib.util
import json
from pathlib import Path
import shutil
from types import SimpleNamespace

import numpy as np
import pytest

torch = pytest.importorskip("torch")
from participant.first_submission import policy


@pytest.fixture(scope="module", autouse=True)
def single_cpu_thread():
    previous = torch.get_num_threads()
    torch.set_num_threads(1)
    yield
    torch.set_num_threads(previous)


def observation():
    obs = {}
    for i, (key, shape) in enumerate(policy.STATE_SHAPES.items()):
        obs[key] = np.arange(np.prod(shape), dtype=np.float32).reshape(shape) + 100 * i
    obs["gripper_close_command"] = np.array([[True], [False]])
    obs["rgb"] = np.random.default_rng(3).integers(256, size=(5, 256, 256, 3), dtype=np.uint8)
    return obs


def test_public_inputs_and_packed_to_split_equivalence():
    contract = json.loads((Path(__file__).parents[1] / "config/policy_interface.json").read_text())
    allowed = contract["competition_access"]
    assert policy.CAMERAS == tuple(allowed["allowed_cameras"])
    assert {*policy.STATE_KEYS, "rgb"} <= set(allowed["allowed_policy_observations"])
    obs = observation()
    # Unrelated values must never be inspected or converted to arrays.
    obs["audit"] = obs["score"] = obs["previous_action"] = object()
    images, state = policy.preprocess(obs)
    assert images.dtype == np.uint8 and images.shape == (5, 3, 32, 32)
    assert state.dtype == np.float32 and state.shape == (76,)
    expected = np.concatenate([obs[key].ravel() for key in policy.STATE_KEYS])
    np.testing.assert_array_equal(state, expected)
    np.testing.assert_array_equal(state[-2:], [1, 0])
    # Check RGB channels, row and column order, rounding and camera order.
    expected = obs["rgb"][:, 2::4, 2::4].reshape(5, 32, 2, 32, 2, 3).mean((2, 4))
    np.testing.assert_array_equal(images, np.floor(expected + 0.5).transpose(0, 3, 1, 2))
    row = {key: obs[key].ravel() for key in policy.STATE_KEYS}
    row.update(zip(policy.RGB_KEYS, obs["rgb"]))
    split = {key: np.stack([v, np.zeros_like(v)]) for key, v in row.items()}
    batch_rgb, batch_state = policy.preprocess_batch(split)
    np.testing.assert_array_equal(batch_rgb[0], images)
    np.testing.assert_array_equal(batch_state[0], state)
    assert not batch_rgb[1].any() and not batch_state[1].any()


def test_malformed_observations_fail_before_inference():
    obs = observation()
    with pytest.raises(ValueError, match="five RGB"):
        policy.preprocess(dict(obs, rgb=obs["rgb"][:4]))
    with pytest.raises(ValueError, match="uint8"):
        policy.preprocess(dict(obs, rgb=obs["rgb"].astype(np.float32)))
    with pytest.raises(ValueError, match="joint_position"):
        policy.preprocess(dict(obs, joint_position=np.zeros((13, 2))))
    obs["base_pose_world"][0, 0] = np.nan
    with pytest.raises(ValueError, match="Non-finite"):
        policy.preprocess(obs)


def test_training_reaches_both_branches_and_normalizes_constant_state():
    model = policy.BCModel()
    model.state_std.zero_()
    rgb, state = policy.preprocess(observation())
    out = model(torch.from_numpy(rgb[None]), torch.from_numpy(state[None]))
    assert out.shape == (1, 8, 18) and torch.all(out.abs() <= 1)
    out.square().mean().backward()
    for layer in (model.vision[0], model.proprio[0]):
        assert torch.isfinite(layer.weight.grad).all() and layer.weight.grad.abs().sum() > 0


def test_action_bounds_and_strict_gripper_thresholds():
    x = torch.zeros(2, 18)
    x[0, :7] = torch.tensor([3.0, -2.0, 0.019, -0.02, torch.nan, torch.inf, -torch.inf])
    x[:, 8] = torch.tensor([0.5, 0.51])
    x[:, 17] = torch.tensor([-0.5, -0.51])
    y = policy.decode_actions(x)
    torch.testing.assert_close(y[0, :7], torch.tensor([1.0, -1.0, 0.0, -0.02, 0.0, 0.0, 0.0]))
    torch.testing.assert_close(y[:, [8, 17]], torch.tensor([[0.0, 0.0], [1.0, -1.0]]))


def test_standalone_runner_priority_order_and_reset(tmp_path, monkeypatch):
    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)
    path = tmp_path / "policy.py"
    shutil.copyfile(policy.__file__, path)
    spec = importlib.util.spec_from_file_location("phyrc_submitted_policy", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    space = SimpleNamespace(shape=(2, 9))
    model = policy.BCModel()
    with torch.no_grad():
        for parameter in model.parameters():
            parameter.zero_()
        bias = model.head[-2].bias.view(policy.HORIZON, 2, 9)
        bias[0, 0, 0], bias[0, 1, 8], bias[1, 1, 0] = 0.3, 1.0, -0.7
        torch.save(model.state_dict(), tmp_path / "model.pt")
        obs = observation()
        fallback = module.load_policy(None, None, space)
        assert fallback(obs)[0, 0] == pytest.approx(np.tanh(0.3))
        bias[0, 0, 0] = 0.6
        torch.save(model.state_dict(), tmp_path / "checkpoint.pt")
    actor = module.load_policy(None, None, space)
    first = actor(obs)
    assert first.shape == (2, 9) and first.dtype == np.float32
    assert first[0, 0] == pytest.approx(np.tanh(0.6)) and first[1, 8] == 1
    second = actor(obs)
    assert second[1, 0] == pytest.approx(np.tanh(-0.7))
    np.testing.assert_array_equal(actor(obs), first)
    actor.reset()
    np.testing.assert_array_equal(actor(obs), first)
    explicit = module.load_policy(tmp_path / "model.pt", None, space)
    assert explicit(obs)[0, 0] == pytest.approx(np.tanh(0.3))
    with pytest.raises(ValueError, match="action space"):
        module.load_policy(None, None, SimpleNamespace(shape=(18,)))
