"""Offline V9 operator checks using only synthetic commands and a fake port."""
import importlib.util
from unittest.mock import Mock, call
from zipfile import ZipFile

import numpy as np
import pytest

from participant.score_first import direct, package


def segment(steps=1, speed=.375):
    return dict(steps=steps, action=[
        [speed, -.2, .3, -.4, .5, -.6, .7, -.8, 1],
        [-speed, .8, -.7, .6, -.5, .4, -.3, .2, -1],
    ])


def plan(*segments):
    return dict(stage="approach", observation="Both jaws visible", intent="Move forward",
                check="Confirm clearance", segments=list(segments) or [segment()])


@pytest.mark.parametrize("stage", [
    "approach", "grasp", "lift", "turn", "carry", "open", "align", "thread", "retain", "recover",
])
def test_valid_operator_decisions(stage):
    choice = dict(plan(), stage=stage, observation="가"*240, intent="a", check="b")
    assert direct.validate(choice) == choice


@pytest.mark.parametrize("field", ["observation", "intent", "check"])
@pytest.mark.parametrize("value", [None, True, 42, "", "   ", "a\nb", "a"*241])
def test_descriptions_are_bounded_printable_text(field, value):
    with pytest.raises(ValueError):
        direct.validate({**plan(), field: value})


def test_exact_fields_and_segment_count():
    good = plan()
    invalid = [None, [], {}, dict(good, extra=1), dict(good, stage="pickup"),
               dict(good, stage=[]), dict(good, segments=[]), dict(good, segments=(segment(),)),
               plan(*[segment() for _ in range(5)]), plan(None), plan({}),
               plan(dict(segment(), extra=0)), plan({"steps": 1}), plan({"action": segment()["action"]})]
    for field in good:
        invalid.append({k: v for k, v in good.items() if k != field})
    for choice in invalid:
        with pytest.raises(ValueError):
            direct.validate(choice)


@pytest.mark.parametrize("steps", [0, 21, -1, True, False, 1.0, "1", None])
def test_duration_is_one_to_twenty_integer_ticks(steps):
    with pytest.raises(ValueError):
        direct.validate(plan(segment(steps)))


@pytest.mark.parametrize("value", [
    True, False, None, "0", float("nan"), float("inf"), -float("inf"), -1.000000001, 1.000000001,
])
def test_reject_bad_velocity_before_float32_conversion_even_in_unused_suffix(value):
    choice = plan(segment(20), segment(20))
    choice["segments"][-1]["action"][1][8] = value
    with pytest.raises(ValueError):
        direct.validate(choice)
    with pytest.raises(ValueError):
        direct.decode(choice, 1799)


def test_action_requires_two_json_rows_of_nine():
    rows = segment()["action"]
    a, b = rows
    for action in (None, a+b, [a], rows+[a], tuple(rows), [a, tuple(b)],
                   [a[:-1], b], [a, b+[0]], [a, None], [a, [b]]):
        with pytest.raises(ValueError):
            direct.validate(plan(dict(segment(), action=action)))


@pytest.mark.parametrize("step", [-1, 1800, True, 1.0])
def test_invalid_boundary(step):
    with pytest.raises(ValueError):
        direct.decode(plan(), step)


@pytest.mark.parametrize("step", [0, 1720, 1721, 1752, 1799])
def test_decode_keeps_order_and_truncates_only_at_horizon(step):
    choice = plan(*(segment(20, v) for v in [-1, -.25, 0, 1]))
    expected = [s["action"] for s in choice["segments"] for _ in range(20)]
    got = direct.decode(choice, step)
    assert got.dtype == np.float32
    np.testing.assert_array_equal(got, np.asarray(expected[:1800-step], np.float32))


def test_every_tick_comes_from_one_contiguous_plan_starting_at_zero():
    port = Mock()
    policy = direct.Direct(port)
    policy.reset()
    expected, replies, calls = [], [], []
    observations = [{"simulation_time_s": k/20} for k in range(1800)]
    while len(expected) < 1800:
        k = len(expected)
        if not k:
            calls.append(call.reference(observations[0]))
        calls.append(call.request(observations[k], k))
        choice = plan(segment(1, k/1800), segment(20, -.5), segment(9, .25), segment(13, -1))
        replies.append(choice)
        for s in choice["segments"]:
            expected.extend([s["action"]]*s["steps"])
    port.request.side_effect = replies
    actions = np.stack([policy(obs) for obs in observations])
    assert actions.dtype == np.float32
    np.testing.assert_array_equal(actions, np.asarray(expected[:1800], np.float32))
    with pytest.raises(ValueError):
        policy({"simulation_time_s": 90.})
    assert port.mock_calls == calls


def test_reset_clears_pending_actions_and_invalid_plan_never_starts():
    port = Mock()
    port.request.side_effect = [plan(segment(20)), plan(segment(), segment(0))]
    policy = direct.Direct(port)
    obs = {"simulation_time_s": 0.}
    policy.reset()
    policy(obs)
    policy.reset()
    with pytest.raises(ValueError):
        policy(obs)
    assert port.mock_calls == [call.reference(obs), call.request(obs, 0)]*2


def test_timeout_does_not_reuse_the_previous_command():
    port = Mock()
    port.request.side_effect = [plan(segment()), TimeoutError]
    policy = direct.Direct(port)
    policy({"simulation_time_s": 0.})
    with pytest.raises(TimeoutError):
        policy({"simulation_time_s": .05})
    assert port.request.call_count == 2


@pytest.mark.parametrize("bad", [True, 1800., 2400., -1, 1200, 2399, 2401, "2400", 2999, 3001, 3000., "3000"])
def test_invalid_operator_horizon(bad):
    with pytest.raises(ValueError):
        direct.Direct(Mock(), bad)
    with pytest.raises(ValueError):
        direct.decode(plan(), 0, bad)


def test_horizon_does_not_split_extended_dispatch_at_90_seconds():
    choice = plan(*([segment(20)]*4))
    assert len(direct.decode(choice, 1799)) == 1
    assert len(direct.decode(choice, 1799, 2400)) == 80
    assert len(direct.decode(choice, 2399, 2400)) == 1
    with pytest.raises(ValueError):
        direct.decode(choice, 2400, 2400)


@pytest.mark.parametrize("steps", [1800, 2400, 3000])
def test_standalone_operator_bundle(tmp_path, monkeypatch, steps):
    archive = tmp_path/"operator.zip"
    package.package(archive, entry="v9-operator", operator_steps=steps)
    with ZipFile(archive) as z:
        assert sorted(z.namelist()) == ["entry.txt", "policy.py", "v9_port.py"]
        assert z.read("entry.txt") == b"v9-operator"
        z.extractall(tmp_path)
    spec = importlib.util.spec_from_file_location("operator_policy", tmp_path/"policy.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    loaded = module.load_policy(checkpoint=None, observation_space=None, action_space=None)
    assert isinstance(loaded, module.Direct)
    assert loaded.port.__file__ == str(tmp_path/"v9_port.py")
    assert loaded.horizon == steps
    loaded.port = Mock()
    loaded.port.request.return_value = plan(*([segment(20)]*4))
    for _ in range(steps):
        loaded({})
    with pytest.raises(ValueError, match="End of operator"):
        loaded({})
    loaded.reset()
    assert loaded.horizon == steps and loaded.tick == 0
    with pytest.raises(ValueError, match="require v9-operator"):
        package.package(tmp_path/"guided.zip", entry="v9-astra", operator_steps=steps)
    monkeypatch.setattr(package, "ROOT", tmp_path)
    with pytest.raises(ValueError):
        package.package(tmp_path/"mixed.zip", entry="v9-operator", smol=True)
