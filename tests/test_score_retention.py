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
    for plan in operator_identity.PLANS:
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


def test_pending_frames_are_supplied_only_to_a_future_request():
    port = Mock()
    command = dict(choice(), observation="a", intent="b", check="c",
                   segments=[dict(steps=3, action=[[0]*9]*2)])
    port.request.return_value = command
    samples = []
    port.sample.side_effect = lambda obs, step: samples.append(step)
    agent = direct.Direct(port, samples=True)
    for k in range(1800):
        agent({})
    assert samples == [k for k in range(1797) if k % 3]
    assert port.request.call_count == 600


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
