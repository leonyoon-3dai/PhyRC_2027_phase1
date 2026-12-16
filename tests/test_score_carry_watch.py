"""Public-observation checks for the bounded post-test carry controller."""
import numpy as np
import pytest

from test_score_entry_carry import advance, hidden


def watching(index=5, lag=1):
    b, e, evidence, arms = hidden(index)
    e._move("carry_watch", e.pos)
    for i, reading in enumerate(arms):
        reading.update(band=True, rim=.141 if i == lag else .168, blue=.129 if i == lag else .159)
    return b, e, evidence, arms


def until(e, evidence, phase, limit=20):
    for _ in range(limit):
        advance(e, evidence)
        if e.phase == phase:
            return
    pytest.fail(f"Expected {phase}, got {e.phase}")


@pytest.mark.parametrize("index", [4, 5, 6, 3])
@pytest.mark.parametrize("lag", [0, 1])
def test_held_candidate_nudges_only_lagging_arm_without_awarding_support(index, lag):
    b, e, evidence, arms = watching(index, lag)
    start = e.pos.copy()
    until(e, evidence, "carry_nudge", 12)
    assert e.nudge_arm == lag
    distance = np.linalg.norm(e.goal-start, axis=1)*1000
    assert 3 <= distance[lag] <= 5 and distance[1-lag] == 0
    assert (e.goal[lag]-start[lag]) @ e.along[lag] > 0
    action = e._act(b.obs)
    assert action[lag, :4].any() and not action[1-lag, :8].any()
    assert np.all(action[:, 8] == 1) and not action[:, 4:8].any()
    e.pos = e.goal.copy()
    arms[lag]["rim"] += .003
    arms[lag]["blue"] += .002
    until(e, evidence, "carry_watch")
    assert e.nudges == 1 and not e.failed_nudges and e.travel_mm[lag] == 4
    assert e.stages.wrists is None and e.tested == [True, False]
    assert not e.pulls and not e.upper and not e.stages.ready


@pytest.mark.parametrize("loss", ["grip", "missing", "retreat", "stall", "test", "jump", "wrong_direction"])
def test_nudge_rolls_back_then_changes_view_and_preserves_opposite_arm(loss):
    b, e, evidence, arms = watching()
    start = e.pos.copy()
    until(e, evidence, "carry_nudge")
    e.pos = e.goal.copy()
    if loss == "grip":
        arms[0]["grip"] = False
    elif loss == "missing":
        arms[1]["blue"] = None
    elif loss == "retreat":
        arms[0]["rim"] -= .003
        arms[1]["rim"] += .003
    elif loss == "test":
        evidence["tests"]["right"]["end"] += 1
    elif loss == "jump":
        arms[1]["rim"] += .012
    elif loss == "wrong_direction":
        arms[1]["rim"] += .003
        e.pos = 2*start-e.goal
    until(e, evidence, "carry_undo", 12 if loss in ("stall", "wrong_direction") else 1)
    np.testing.assert_allclose(e.goal, start)
    assert not e._act(b.obs)[0, :8].any()
    e.pos = e.goal.copy()
    previous = e.scan_arm
    advance(e, evidence)
    assert e.phase == "carry_watch" and e.scan_arm != previous
    assert e.failed_nudges == 1 and not e.travel_mm.any()
    assert not e.stages.wrists


@pytest.mark.parametrize("missing", ["band", "rim", "blue", "grip", "test", "span", "unstable"])
def test_occlusion_or_insufficient_evidence_keeps_inspecting_without_pulling(missing):
    b, e, evidence, arms = watching()
    if missing == "test":
        evidence["tests"]["right"]["jaw"] = evidence["tests"]["left"]["jaw"]
    elif missing == "span":
        e.pos[1, 0] += .110
    elif missing != "unstable":
        arms[1][missing] = None
    turns = []
    for k in range(121):
        if missing == "unstable":
            arms[0]["rim"] += .008*(-1)**k
        advance(e, evidence)
        assert e.phase == "carry_watch" and not e.nudges and not e.stages.wrists
        if e.age == 0:
            action = e._act(b.obs)
            assert action[e.scan_arm, 2] and not action[1-e.scan_arm, :8].any()
            assert np.all(action[:, 8] == 1)
            turns.append((k, e.scan_arm, e.yaw[e.scan_arm]))
            e.heading = e.yaw.copy()
    assert len(turns) >= 10 and max(np.diff([t[0] for t in turns])) <= 12
    assert len({t[2] for t in turns}) >= 8
    assert {t[1] for t in turns} == {0, 1}


def test_two_unresponsive_probes_change_course_then_require_new_cloth():
    _, e, evidence, arms = watching()
    start = e.pos.copy()
    strokes = []
    for _ in range(2):
        until(e, evidence, "carry_nudge")
        strokes.append(e.goal[1]-start[1])
        e.pos = e.goal.copy()
        until(e, evidence, "carry_undo")
        e.pos = e.goal.copy()
        advance(e, evidence)
    assert not np.allclose(strokes[0], strokes[1])
    assert not np.allclose(np.cross(*strokes), 0)
    for _ in range(80):
        advance(e, evidence)
        assert e.phase == "carry_watch" and e.nudges == 2
    arms[1]["rim"] += .007
    until(e, evidence, "carry_nudge")
    assert e.nudges == 3 and not e.stages.wrists


def test_strict_visibility_uses_original_hold_gate_instead_of_diagnostic():
    _, e, evidence, arms = watching()
    arms[1]["band"] = False
    for _ in range(35):
        advance(e, evidence)
    e.seen[1] = 2
    evidence.update(right=True, elbow_allowed=False)
    for _ in range(11):
        advance(e, evidence)
        assert not e.nudges and not e.pulls
    assert e.phase == "verify" and all(e.tested)
    evidence.update(sustained=True, elbow_allowed=True)
    advance(e, evidence)
    assert e.phase == "elbow" and e.pulls == 1


@pytest.mark.parametrize("lag", [0, 1])
def test_full_observation_loop_returns_to_preprobe_pose_when_cloth_is_static(lag):
    # Integrate the policy action calibration at 20 Hz. Cloth is held fixed,
    # so pure jaw displacement must never be credited as a successful pull.
    b, e, evidence, _ = watching(4+lag, lag)
    b.support.lead, b.support.step = "left", 60
    b.support.tests = evidence["tests"]
    phases = []
    for _ in range(40):
        phase = b.step(left=True)
        phases.append(phase)
        assert not b.support.started and not e.upper and e.stages.wrists is None
        if phase == "carry_watch" and "carry_undo" in phases:
            break
    assert phases.index("carry_nudge") < phases.index("carry_undo") < len(phases)-1
    assert phases[-1] == "carry_watch" and e.failed_nudges == 1
    np.testing.assert_allclose(e.pos, e.nudge_start[0], atol=.0007)
    assert not e.travel_mm.any() and not e.pulls
