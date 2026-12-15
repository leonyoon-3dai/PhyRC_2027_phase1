"""Public pose geometry and provenance of the two approach recordings."""
from pathlib import Path

import numpy as np
import pytest

from participant.initial_experiment.training_capture import ACTOR_CONFIG
from participant.score_first import trajectory_extract as te


class PublicTrace(dict):
    """No action, simulator geometry, evaluation or operator fields."""


@pytest.fixture
def trace(monkeypatch):
    # Front is +world X, so lateral is -world Y. Anchor order is right, left.
    tips = np.array([[1., -.2, 1.], [1., .2, 1.]])
    limbs = tips[:, None]+np.array([[0., 0., 0.], [.05, 0., -.03], [.22, 0., -.16]])
    monkeypatch.setattr(te.chunk_data, "_anchors", lambda f: (limbs, np.array([1., 0., 0.])))
    steps = 3000
    f = PublicTrace(simulation_time_s=1.525+np.arange(steps+1)/20)
    f.attrs = dict(complete=True, n_obs=steps+1, n_actions=steps, policy_hz=20)
    q = np.sqrt(.5)
    base = np.array([[1., -.35, 1., 1., 0., 0., 0.], [1., .25, 1., q, 0., 0., -q]])
    grasp = np.array([[.1, .05, .03, 1., 0., 0., 0.], [-.05, .1, -.02, 1., 0., 0., 0.]])
    target = np.zeros((2, 9))
    target[:, 1] = [.01, .02]
    target[:, 3:5] = np.deg2rad([[12., 66.], [4., -49.]])
    for key, item in (("base_pose_world", base), ("grasp_pose_base", grasp), ("controller_target", target)):
        f[key] = np.repeat(item[None], steps+1, axis=0)
    # Cross the jaws, then poison the observation after the first elbow command.
    f["base_pose_world"][721, :, 1] *= -1
    f["controller_target"][1914:] = np.nan
    return f


def test_measured_tips_and_fixed_robot_order(trace):
    data = te._extract(trace, 26)
    assert data["template"] == 26 and data["order"] == [1, 0]
    np.testing.assert_allclose(data["tip_world_m"], [[1., .2, 1.], [1., -.2, 1.]])
    np.testing.assert_allclose(data["limbs"][0], [[0., 0., 0.], [0., 50., -30.], [0., 220., -160.]])
    assert [r["tick"] for r in data["rows"]] == list(range(720, 1914))
    first, crossed = data["rows"][:2]
    np.testing.assert_allclose(first["jaws"], [[-100, 100, -20], [100, 100, 30]])
    np.testing.assert_allclose(crossed["jaws"], [[400, 100, -20], [-600, 100, 30]])
    assert first["span"] == pytest.approx(np.hypot(600, 50))
    np.testing.assert_allclose(first["yaw"], [0, 90], atol=1e-10)
    np.testing.assert_allclose(first["roll"], [-49, 66])
    np.testing.assert_allclose(first["pitch"], [4, 12])
    np.testing.assert_allclose(first["extension"], [20, 10])


def test_broken_clock_or_pose(trace):
    trace["simulation_time_s"][811] += .05
    with pytest.raises(ValueError, match="misaligned"):
        te._extract(trace, 26)
    trace["simulation_time_s"][811] -= .05
    trace["base_pose_world"][900, 0, 0] = np.nan
    with pytest.raises(ValueError, match="robot pose"):
        te._extract(trace, 26)


@pytest.mark.parametrize("template, end", [(25, 2375), (26, 1913)])
def test_pinned_receipts_and_support(monkeypatch, template, end):
    run, steps, _, launch, guide, trace = te.SOURCES[template]
    source = Path(run)
    fingerprints = {"launch.json": launch, "guide-decisions.json": guide, "rgbd.hdf5": trace}
    monkeypatch.setattr(te, "digest", lambda p: fingerprints[p.name])
    version = f"v9-{template}"
    common = dict(run=run, seed=18207, zip_sha256="zip", code="revision")
    record = dict(common, id=f"{version}-18207", sim_s=steps/20, valid=True)
    meta = dict(common, version=version, steps=steps, purpose="development", cp3=te.CP3, operator="actor",
                guide_model=ACTOR_CONFIG["model"], guide_effort=ACTOR_CONFIG["effort"])
    tests = {s: dict(jaw=f"R{i}", start=12, end=20, inward_mm=6) for i, s in enumerate(("left", "right"))}
    support = dict(status="tracking", right=True, left=True, sustained=True, elbow_allowed=True,
                   tests=tests, both_since=end-10, intervals=10)
    identity = dict(ACTOR_CONFIG, cli_usage_model=ACTOR_CONFIG["model"])
    choices = [dict(identity, step=0, ticks=end, decision=dict(stage="thread")),
               dict(identity, step=end, ticks=steps-end, decision=dict(stage="elbow"), support_20hz=support)]
    receipt = dict(verified=True, choices=choices, operator="actor")
    docs = {"launch.json": meta, "guide-decisions.json": receipt, te.GALLERY.name: {"runs": [record]}}
    monkeypatch.setattr(te, "read", lambda p: docs[p.name])
    assert te._verify(source) == (template, source/"result/rgbd.hdf5")
    for name in fingerprints:
        with monkeypatch.context() as m:
            m.setitem(fingerprints, name, "changed")
            with pytest.raises(ValueError, match="differs"):
                te._verify(source)
    for item, key, value in ((meta, "seed", 42), (record, "zip_sha256", "different"),
                             (receipt, "verified", False), (choices[0], "ticks", end-1),
                             (support, "intervals", 9), (support, "both_since", end-11)):
        with monkeypatch.context() as m:
            m.setitem(item, key, value)
            with pytest.raises(ValueError):
                te._verify(source)


def test_unapproved_source_rejected_before_read():
    with pytest.raises(ValueError, match="reviewed"):
        te._verify(Path("another-source"))
