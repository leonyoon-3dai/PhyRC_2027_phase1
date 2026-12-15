"""CPU checks of the shared ACT and SmolVLA public wrist data contract."""
import json
from pathlib import Path

import h5py
import numpy as np
import pytest

from participant.score_first import chunk_data as chunks, hands, wrist_prior_fit as prior
from test_wrist_mlp import sensors


def test_trimmed_inference_same_three_views_state_and_no_privileged_inputs():
    source = Path(chunks.__file__).read_text().split("def _training(")[0]
    namespace = {"__package__": "participant.score_first"}
    exec(compile(source, "chunk_data.py", "exec"), namespace)
    obs, limbs, front = sensors()
    obs["controller_target"][:, 3] = [.2, -.3]
    obs["rgb"][:3] = np.array([[2, 3, 4], [12, 13, 14], [22, 23, 24]])[:, None, None]
    images, state = chunks.observation(obs, limbs, front)
    assert images.shape == (3, 224, 224, 3) and images.dtype == np.uint8
    np.testing.assert_equal(images[:, 0, 0], obs["rgb"][:3, 0, 0])
    assert state.shape == (32,) and state.dtype == np.float32
    np.testing.assert_equal(state[:30], chunks.mlp.History(limbs, front).update(obs)[:30])
    np.testing.assert_allclose(state[30:], np.array([.2, -.3])/np.pi)
    other = dict(obs, seed=42, previous_action=np.full((2, 9), np.inf), success=True, phase="lift")
    x, y = namespace["observation"](other, limbs, front)
    np.testing.assert_equal(x, images)
    np.testing.assert_equal(y, state)
    obs["depth_valid"][:] = False
    assert not np.array_equal(chunks.observation(obs, limbs, front)[1], state)


def trace(n=35):
    a = np.zeros((n, 2, 9), dtype=np.float32)
    a[:, 0, 0] = np.arange(n)/100
    a[:, 1, 0] = -.21
    a[:, :, 8] = 1
    pose = np.tile([0., 0., 0., 1., 0., 0., 0.], (n+1, 2, 1))
    base = pose.copy()
    base[:, 0, 0] += np.arange(n+1)*.003
    return dict(actions=a, previous_action=np.pad(a, ((1, 0), (0, 0), (0, 0))),
                base_pose_world=base, grasp_pose_base=pose, simulation_time_s=np.arange(n+1)/20,
                gripper_close_command=np.ones((n+1, 2, 1), bool))


def test_targets_start_at_current_command_and_end_at_decision_boundary():
    t = trace()
    rows = list(chunks._windows(t, 3, 17))
    assert [k for k, _, _ in rows] == [3, 6, 9, 12]
    for k, actions, mask in rows:
        length = min(10, 17-k)
        assert actions.dtype == np.float32 and actions.shape == (10, 18)
        assert mask.dtype == bool and mask.shape == (10,)
        np.testing.assert_array_equal(mask, np.arange(10) < length)
        np.testing.assert_array_equal(actions[mask], t["actions"][k:k+length].reshape(-1, 18))
        assert not actions[~mask].any()


@pytest.mark.parametrize("key", ["previous_action", "simulation_time_s", "gripper_close_command"])
def test_reject_misaligned_or_open_grip(key):
    t = trace()
    t[key][4] = 0
    with pytest.raises(ValueError, match="Inconsistent"):
        list(chunks._windows(t, 3, 17))


def test_exclude_stalled_and_pure_hold():
    t = trace()
    t["base_pose_world"][:] = t["base_pose_world"][0]
    assert not list(chunks._windows(t, 3, 17))
    t = trace()
    t["actions"][:, :, :8] = t["previous_action"][:, :, :8] = 0
    assert not list(chunks._windows(t, 3, 17))


def test_pin_selection_after_existing_catalog_checks(monkeypatch):
    monkeypatch.setattr(prior, "_catalog", lambda *args: {})
    monkeypatch.setattr(prior, "_approved", lambda *args: {})
    with pytest.raises(ValueError, match="selection"):
        chunks._training(b"{}", b"{}", b"{}")


def test_cli_masks_weights_and_no_overwrite(tmp_path, monkeypatch, capsys):
    obs, limbs, _ = sensors()
    monkeypatch.setattr(hands, "estimate_limbs", lambda _: limbs)
    monkeypatch.setattr(hands, "estimate_hands", lambda _: limbs[:, 0])
    sources, approved = {}, {}
    for run in ("a", "b"):
        folder = tmp_path/run/"result"
        folder.mkdir(parents=True)
        path = folder/"rgbd.hdf5"
        with h5py.File(path, "x") as f:
            f.attrs.update(complete=True, n_actions=35, n_obs=36, policy_hz=20)
            for key, data in trace().items():
                f[key] = data
            for key in chunks.mlp.PUBLIC:
                if key not in f:
                    f.create_dataset(key, shape=(36, *obs[key].shape), dtype=obs[key].dtype,
                                     chunks=(1, *obs[key].shape))
        sources[run] = dict(run=run, rgbd_sha256=prior._sha(path), boundaries=[12, 20], steps=35)
        approved[run] = {12: 0, 20: 1}
    monkeypatch.setattr(chunks, "_training", lambda *args: (sources, approved))
    path = tmp_path/"fixture.json"
    path.write_text("{}")
    out = tmp_path/"dataset.npz"
    args = ["--manifest", str(path), "--catalog", str(path), "--gallery", str(path),
            "--root", str(tmp_path), "--out", str(out)]
    chunks.main(args)
    assert json.loads(capsys.readouterr().out)["chunks"] == 14
    with np.load(out, allow_pickle=False) as data:
        assert set(data) == {"images", "states", "actions", "valid", "run_index", "steps", "weights"}
        assert data["images"].shape == (14, 3, 224, 224, 3)
        assert data["states"].shape == (14, 32)
        assert data["weights"].dtype == np.float32 and (data["weights"] > 0).all()
        for i in (0, 1):
            for first in (True, False):
                mask = (data["run_index"] == i) & ((data["steps"] < 20) == first)
                assert data["weights"][mask].sum() == pytest.approx(.25)
    with pytest.raises(FileExistsError):
        chunks.main(args)
