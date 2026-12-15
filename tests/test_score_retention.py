"""Elbow handover tests with public poses and synthetic evidence, no actuation."""
import hashlib
from unittest.mock import Mock
from zipfile import ZipFile

import numpy as np
import pytest

from participant.score_first import direct, operator_host, operator_identity, package, retention, series
from participant.score_first import v9_port, v9_service as service


def choice(left="retained", right="retained", stage="retain"):
    return dict(lead="left", first_hand=left, second_hand=right, stage=stage)


def tracking():
    t = retention.Retention()
    t.closed = True
    t.xy = np.array([-200., 200.])
    t.current = dict(sustained=True)
    t.step = 100
    return t


def test_require_both_distinct_tests_then_ten_intervals():
    t = tracking()
    t.command(choice("testing", "outside"), t.report())
    t.step += 8
    t.xy[1] -= 4
    assert not t.report()["tests"]
    t.step += 6
    t.xy[1] -= 2
    assert t.report()["tests"]["left"]["inward_mm"] == 6
    t.command(choice(right="testing"), t.report())
    t.step += 10
    t.xy[0] += 7
    assert t.report()["tests"]["right"]["jaw"] == "R0"
    t.command(choice(), t.report())
    t.step += 9
    assert not t.report()["elbow_allowed"]
    t.step += 1
    t.current["sustained"] = False
    assert not t.report()["elbow_allowed"]
    t.current["sustained"] = True
    assert t.report()["elbow_allowed"]
    t.command(choice(stage="elbow"), t.report())
    t.current["sustained"] = False
    assert t.report()["elbow_started"] == t.step
    t.command(choice(right="slipped", stage="recover"), t.report())
    assert not t.report()["elbow_allowed"] and "right" not in t.tests


@pytest.mark.parametrize("delta", [-22, -4.99, 0, 7])
def test_rejected_trial_cannot_allow_elbow(delta):
    t = tracking()
    t.command(choice("testing", "outside"), t.report())
    t.xy[1] += delta
    t.step += 20
    assert t.report()["tests"] == {}
    with pytest.raises(ValueError):
        t.command(choice(stage="elbow"), t.report())


def test_original_and_slack_plans_are_bound_to_different_bundles(tmp_path):
    identities = []
    for plan in operator_identity.WRIST_PLANS:
        p = tmp_path/plan
        path = p.with_suffix(".zip")
        identities.append(package.package(path, entry="v9-operator", operator_steps=2400, operator_plan=plan))
        with ZipFile(path) as archive:
            archive.extractall(p)
        m = service.identify_operator(series.fingerprint(p), 2400)
        assert m.get("plan", "pocket") == plan
        assert m["files"] == operator_identity.source_hashes(plan)
        op = operator_host.OperatorDecisions(tmp_path/("op-"+plan), horizon=2400)
        op.set_plan(plan)
        assert ("Slack-first trial" in op.brief) == (plan == "slack")
    assert len(set(identities)) == 2


@pytest.mark.parametrize("steps", [1800, 2400, 3000])
def test_pending_frames_are_supplied_only_to_a_future_request(steps):
    port = Mock()
    command = dict(choice(), observation="a", intent="b", check="c",
                   segments=[dict(steps=3, action=[[0]*9]*2)])
    port.request.return_value = command
    samples = []
    port.sample.side_effect = lambda obs, step: samples.append(step)
    agent = direct.Direct(port, horizon=steps, samples=True)
    for k in range(steps):
        agent({})
    assert samples == [k for k in range(steps-3) if k % 3]
    assert port.request.call_count == steps//3


def test_intervening_frames_are_public_ordered_and_hash_bound(tmp_path):
    samples = service.Samples()
    obs = {name: np.zeros(shape, dtype=dtype) for name, (dtype, shape) in service.RGBD_FIELDS.items()}
    state, zero = samples.receive(tmp_path, obs, 0)
    assert not state["elbow_allowed"] and zero == hashlib.sha256().hexdigest()
    v9_port.store(tmp_path/"sample-0001.npz", obs)
    expected = hashlib.sha256(bytes.fromhex(service.obs_hash(obs))).hexdigest()
    _, value = samples.receive(tmp_path, obs, 2)
    assert value == expected and not list(tmp_path.iterdir())
    with pytest.raises(FileNotFoundError):
        samples.receive(tmp_path, obs, 4)
    with pytest.raises(ValueError, match="interval"):
        samples.receive(tmp_path, obs, 2)
    data = dict(step=2, observation_sha256=service.obs_hash(obs), sample_sha256=value, decision={})
    replay = service.Replay([data], True)
    with pytest.raises(ValueError, match="Intervening"):
        replay.request(obs, 2)


def test_diagnostic_travel_is_separate_from_a_later_wrist_test():
    t = tracking()
    t.current.update(left_probe_mm=[6, 145, 71], sustained=False)
    t.command(choice("unknown", "outside", "thread"), t.report())
    t.step += 10
    t.xy[1] -= 7
    packet = t.report()
    assert packet["tests"] == packet["testing_mm"] == {}
    assert not packet["elbow_allowed"]
    t.command(choice("testing", "outside"), packet)
    t.step += 10
    t.xy[1] -= 2
    assert t.report()["tests"] == {}
    t.step += 10
    t.xy[1] -= 4
    assert t.report()["tests"]["left"] == dict(start=110, end=130, jaw="R1", inward_mm=6)
    assert not t.report()["elbow_allowed"]


def right_first(right="retained", left="retained", stage="retain"):
    return dict(lead="right", first_hand=right, second_hand=left, stage=stage)


@pytest.mark.parametrize("left_jaw", [0, 1])
def test_right_first_measures_opposite_jaws_in_wearer_coordinates(monkeypatch, left_jaw):
    t = retention.Retention()
    t.depth.update = Mock(return_value=dict(sustained=True))
    # The wearer's right is negative world X. Choose jaws by position, not robot ID.
    pair = np.array([[-.15, 0., 1.], [.15, 0., 1.]])
    monkeypatch.setattr(retention.hands, "estimate_hands", lambda obs: pair)
    poses = np.array([[0., 0., 0., 1., 0., 0., 0.]] * 2)
    obs = dict(base_pose_world=poses.copy(), grasp_pose_base=poses,
               gripper_close_command=np.ones(2, bool))
    right_jaw = 1-left_jaw

    def observe(step, left_x, right_x):
        poses[[left_jaw, right_jaw], 0] = [left_x, right_x]
        t.observe(obs, step)
        return t.report()

    t.command(right_first("testing", "outside"), observe(0, .200, -.200))
    # Right jaw moves inward, but the opposite jaw moves outward.
    rejected = observe(1, .206, -.193)
    assert rejected["testing_mm"] == {"right": -6}
    assert rejected["tests"] == {}
    first = observe(2, .194, -.193)
    assert first["tests"] == {"right": dict(start=0, end=2, jaw=f"R{left_jaw}", inward_mm=6)}
    t.command(right_first(left="testing"), first)
    rejected = observe(3, .187, -.200)
    assert rejected["testing_mm"] == {"left": -7}
    assert rejected["tests"] == first["tests"]
    second = observe(4, .187, -.186)
    assert second["tests"]["left"] == dict(start=2, end=4, jaw=f"R{right_jaw}", inward_mm=7)
    assert not second["elbow_allowed"]


@pytest.mark.parametrize("second_complete", [False, True])
def test_right_lead_slip_clears_both_tests_and_requires_retest(second_complete):
    t = tracking()
    t.command(right_first("testing", "outside"), t.report())
    t.xy[0] += 6
    t.step += 5
    t.command(right_first(left="testing"), t.report())
    assert "right" in t.tests and "left" in t.pending
    if second_complete:
        t.xy[1] -= 7
        t.step += 5
        assert len(t.report()["tests"]) == 2
        t.step += 10
        t.command(right_first(stage="elbow"), t.report())
        assert t.report()["elbow_started"] == t.step
    t.command(right_first("slipped", "testing", "recover"), t.report())
    t.xy[1] -= 7
    t.step += 10
    state = t.report()
    assert state["tests"] == state["testing_mm"] == {}
    assert state["elbow_started"] is None and not state["elbow_allowed"]
    with pytest.raises(ValueError, match="without confirmed support"):
        t.command(right_first(stage="elbow"), state)


def test_slipped_left_lead_does_not_credit_motion_to_a_later_right_lead():
    t = tracking()
    t.command(choice("testing", "outside"), t.report())
    t.xy[1] -= 6
    t.step += 5
    assert "left" in t.report()["tests"]
    t.command(choice("slipped", "testing", "recover"), t.report())
    t.xy[0] += 6.2
    t.step += 5
    state = t.report()
    assert state["testing_mm"] == state["tests"] == {}
    t.command(right_first("testing", "outside"), state)
    t.xy[0] += 6.2
    t.step += 5
    assert t.report()["tests"] == {"right": dict(start=110, end=115, jaw="R0", inward_mm=6.2)}
