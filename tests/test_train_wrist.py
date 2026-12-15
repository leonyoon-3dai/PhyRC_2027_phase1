"""Synthetic observations and the public DatasetWriter. No GPU or external actor."""
from hashlib import sha256
import json
import sys
from types import SimpleNamespace

import h5py
import numpy as np
import pytest

from participant.score_first import train_wrist as wrist
from participant.score_first import direct, v9_service


@pytest.fixture
def trees(tmp_path):
    roots = [tmp_path / name for name in ("one", "two")]
    for root in roots:
        (root/"output").mkdir(parents=True)
        (root/"participant").mkdir()
    diagnosis = tmp_path / "diagnosis.md"
    diagnosis.write_text("Recover the opening after loss of registration.")
    return (*roots, diagnosis)


def reserve(trees, plan="pocket"):
    root, peer, diagnosis = trees
    return wrist.reserve(root, peer, 61001, diagnosis, plan, "fake-image")


def test_reserved_seeds_and_plan(trees):
    for value in (*wrist.training.RESERVED_SEEDS, -1, None, 1.5, True, "61001"):
        with pytest.raises(ValueError):
            wrist.family(value)
    with pytest.raises(ValueError, match="plan"):
        reserve(trees, "offline")
    trees[2].write_text("")
    with pytest.raises(ValueError, match="diagnosis"):
        reserve(trees)


@pytest.mark.parametrize("previous", [
    "score-first/dev/launch.json", "initial-runs/earlier/launch.json",
    "initial-collection/old/capture/capture.json",
])
def test_reject_any_recorded_split_before_reserving(trees, previous):
    path = trees[1] / "output" / previous
    path.parent.mkdir(parents=True)
    path.write_text('{"root_seed":61001,"split":"val"}')
    with pytest.raises(FileExistsError):
        reserve(trees)
    assert not (trees[0] / "output/initial-collection").exists()


@pytest.mark.parametrize("plan", ["pocket", "slack"])
def test_fresh_operator_150s_without_prefix(trees, monkeypatch, plan):
    run, entry, launch = reserve(trees, plan)
    assert v9_service.check_operator_launch(run, entry) == (3000, launch["operator"])
    assert launch["origin"]["source_group"] == "astra-training-seed-61001"
    assert launch["origin"]["split"] == "train" and launch["origin"]["parent"] is None
    assert launch["origin"]["first_new_action"] == 0 and launch["origin"]["friction"] == .5
    assert launch["runner_sha256"] == wrist.digest(wrist.RUNNER)
    assert "--prefix" not in launch["command"] and "--record-rgbd" not in launch["command"]
    # Exercise the unmodified standalone parser, stopping before simulator imports.
    argv = launch["command"][2:]
    argv[argv.index("--training-origin")+1] = str(entry/"training-origin.json")
    argv[argv.index("--output")+1] = str(run/"result")
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.setattr(sys, "path", sys.path.copy())

    def parsed():
        raise RuntimeError("reached public launcher")

    monkeypatch.setitem(sys.modules, "policy_cli", SimpleNamespace(install_failure_handler=parsed))
    with pytest.raises(RuntimeError, match="reached public launcher"):
        wrist.eval_isaac.main()
    with pytest.raises(FileExistsError):
        reserve((trees[1], trees[0], trees[2]))


def frame(tick, previous):
    obs = {k: np.zeros(shape, dtype) for k, (dtype, shape) in wrist.eval_isaac.RGBD_FIELDS.items()}
    obs["simulation_time_s"] = np.asarray(17.654321002 + tick*.05, dtype=np.float64)
    obs["previous_action"] = previous.copy()
    obs["fingertip_origin_distance"][:] = np.float32(.068999735)
    obs["base_pose_world"][:, 3] = 1.
    obs["grasp_pose_base"][:, 3] = 1.
    obs["gripper_close_command"][1] = True
    for j in range(5):
        obs["rgb"][j] = (5*tick+j, 72, 77)
        obs["depth"][j].fill(.987654321+.001*tick+.01*j)
        obs["depth_valid"][j, j+3:] = True
    return obs


def small_capture(trees, monkeypatch):
    # Use the actual public writer on a short, full-resolution test contract.
    monkeypatch.syspath_prepend(str(wrist.HERE.parents[1] / "src/PhyRC_Sim"))
    from Policy.training_dataset import DatasetWriter

    monkeypatch.setattr(wrist, "STEPS", 3)
    monkeypatch.setattr(direct, "HORIZONS", (*direct.HORIZONS, 3))
    run, entry, launch = reserve(trees)
    result = run / "result"
    result.mkdir()
    actions = np.zeros((3, 2, 9), np.float32)
    actions[:2, 0, 1] = .0487654321
    actions[2, 1, 6] = -.09587654321
    np.savez(result / "actions.npz", actions=actions)
    obs = [frame(0, np.zeros_like(actions[0]))]
    writer = DatasetWriter(run/"capture", wrist.CONTRACT, launch["origin"])
    writer.start_episode(dict(**launch["origin"], replayed_before_capture=0))
    for i, action in enumerate(actions):
        obs.append(frame(i+1, action))
        writer.append(obs[i], action, obs[i+1], start_tick=12*i, end_tick=12*(i+1),
                      audit={"operator_source_code": np.uint8(1)})
    writer.finish_episode("training_stage_horizon", result={"valid": True, "reason": "test", "result": {}})
    writer.close(complete=True)
    return run, entry, launch, obs, actions


def decisions(obs, actions):
    records = []
    for index, (start, end) in enumerate(((0, 2), (2, 3))):
        choice = dict(stage="align", lead="left", first_hand="outside", second_hand="outside",
                      observation="Two borders", intent="Align", check="Opening",
                      segments=[dict(steps=1, action=row.tolist()) for row in actions[start:end]])
        sample = bytes.fromhex(v9_service.obs_hash(obs[1])) if index else b""
        records.append(dict(
            **wrist.training.ACTOR_CONFIG, cli_usage_model=wrist.astra63.MODEL, step=start,
            decision=choice, window=0, index=index, ticks=end-start, horizon_cut=0,
            commanded_sha256=sha256(actions[start:end].tobytes()).hexdigest(),
            binary_sha256=next(iter(wrist.astra63.CLI)), prompt_sha256="0"*64, events_sha256="1"*64,
            usage=dict(input_tokens=8+index, output_tokens=2+index),
            observation_sha256=v9_service.obs_hash(obs[start]), initial_sha256=v9_service.obs_hash(obs[0]),
            sample_sha256=sha256(sample).hexdigest()))
    return records


def test_public_writer_round_trip_and_mlp_receipt(trees, monkeypatch):
    run, entry, launch, obs, actions = small_capture(trees, monkeypatch)
    wrist.pack_public(run)
    with h5py.File(run/"result/rgbd.hdf5") as trace:
        assert set(trace) == set(obs[0]) | {"actions"}
        for i, frame_obs in enumerate(obs):
            reconstructed = {key: trace[key][i] for key in frame_obs}
            assert v9_service.obs_hash(reconstructed) == v9_service.obs_hash(frame_obs)
    records = decisions(obs, actions)
    v9_service.verify(records, run, operator=True, horizon=3)
    wrist.atomic(run/"guide-decisions.json", dict(source=wrist.SOURCE, verified=True,
                 outcome="verified", operator=launch["operator"], choices=records))
    wrist.finish(run)
    receipt = wrist.verify_run(run)
    assert receipt["training_approval"] == "unreviewed"
    assert receipt["model_decisions"] == 2 and receipt["replayed_before_capture"] == 0
    assert receipt["root_seed"] == 61001 and receipt["parent"] is None
    with (run/"result/rgbd.hdf5").open("ab") as stream:
        stream.write(b"changed")
    with pytest.raises(ValueError, match="changed"):
        wrist.verify_run(run)


def test_refuse_action_mismatch_before_trace(trees, monkeypatch):
    run, _, _, _, _ = small_capture(trees, monkeypatch)
    with h5py.File(run/"capture/policy.hdf5", "r+") as data:
        data["data/demo_0/actions"][0, 1] = .1
    with pytest.raises(ValueError, match="Applied commands"):
        wrist.pack_public(run)
    assert not (run/"result/rgbd.hdf5").exists()


@pytest.mark.parametrize("edit", [{"split": "val"}, {"parent": {"seed": 42}}, {"replayed_before_capture": 1}])
def test_no_relabel_or_prefix(trees, monkeypatch, edit):
    run, _, launch, _, _ = small_capture(trees, monkeypatch)
    with h5py.File(run/"capture/audit.hdf5", "r+") as f:
        demo = f["demo_0"]
        demo.attrs["metadata_json"] = json.dumps({**json.loads(demo.attrs["metadata_json"]), **edit})
    with pytest.raises(ValueError, match="lineage"):
        wrist._check_origin(run, launch)


def test_late_model_switch_rejected(trees, monkeypatch):
    run, _, launch, obs, actions = small_capture(trees, monkeypatch)
    wrist.pack_public(run)
    records = decisions(obs, actions)
    v9_service.verify(records, run, operator=True, horizon=3)
    records[-1]["cli_usage_model"] = "unexpected"
    wrist.atomic(run/"guide-decisions.json", dict(source=wrist.SOURCE, verified=True,
                 outcome="verified", operator=launch["operator"], choices=records))
    with pytest.raises(ValueError, match="model"):
        wrist.finish(run)
    assert not (run/"capture/capture.json").exists()


def test_invalid_continuity_leaves_no_completed_receipt(trees, monkeypatch):
    run, _, launch, obs, actions = small_capture(trees, monkeypatch)
    # A corrupted interior next_obs is not used to pack the trace. Full writer
    # QC must still reject it before making the capture available for review.
    with h5py.File(run/"capture/policy.hdf5", "r+") as f:
        f["data/demo_0/next_obs/controller_target"][0, 1] = .123
    wrist.pack_public(run)
    records = decisions(obs, actions)
    v9_service.verify(records, run, operator=True, horizon=3)
    wrist.atomic(run/"guide-decisions.json", dict(source=wrist.SOURCE, verified=True,
                 outcome="verified", operator=launch["operator"], choices=records))
    with pytest.raises(ValueError, match="continuity"):
        wrist.finish(run)
    assert not wrist.read(run/"capture/qc.json")["quality_passed"]
    assert not (run/"capture/capture.json").exists()


def test_full_public_port_and_training_path_no_live_actor(trees, monkeypatch, tmp_path):
    from contextlib import nullcontext
    from participant.score_first import v9_port

    run, entry, launch, obs, actions = small_capture(trees, monkeypatch)
    scripted = {record["step"]: record for record in decisions(obs, actions)}

    def simulate(root, location, cmd, image):
        assert location == run and cmd == launch["command"]
        port = root/"output"/("v9port-"+(entry/"port.txt").read_text())
        mailbox = SimpleNamespace(
            reference=lambda obs: v9_port.store(port/"initial.npz", obs),
            sample=lambda obs, k: v9_port.store(port/f"sample-{k:04d}.npz", obs),
            request=lambda obs, k: v9_port.exchange(port, obs, k))
        controller = direct.Direct(mailbox, horizon=3, samples=True)
        for i, row in enumerate(actions):
            np.testing.assert_array_equal(controller(obs[i]), row)

    monkeypatch.setattr(wrist, "mkdtemp", lambda **kw: str(tmp_path/"actor"))
    monkeypatch.setattr(wrist.sampler, "monitor", lambda *args: nullcontext())
    monkeypatch.setattr(wrist.performance, "save", lambda *args: None)
    monkeypatch.setattr(wrist.pilot, "simulate", simulate)
    monkeypatch.setattr(v9_service.operator_host.OperatorDecisions, "decide",
                        lambda self, obs, step: scripted[step])
    wrist.execute(trees[0], run, entry, launch)
    assert wrist.verify_run(run)["source_group"] == "astra-training-seed-61001"
