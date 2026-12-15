"""CPU kinematics and scripted public observations, not a cloth simulation."""
import numpy as np
import pytest

from participant.score_first import offline_entry, policy, tip_sections
from participant.score_first.low_entry import LowEntry, _pair, displaced
from participant.score_first.offline_policy import WristPolicy
from test_offline_entry import Bench, side
from test_upper_entry import readings


def section(y=-20, z=-75, yy=90, zz=-50, agree=1):
    band = dict(lips_minus_tip_W=[[0, y, z], [0, yy, zz]],
                two_robot_fraction=agree, signed_gap_30deg=14)
    return dict(at_tip20=band, nearby20=[], nearest_40_80=None)


def make_bench(monkeypatch, reverse=False):
    b = Bench(reverse)
    limbs = b.entry.limbs
    b.entry = LowEntry(limbs[:, 0], limbs, b.entry.front, policy)
    def public(obs, k):
        b.support.depth.sides[0] = side(exposed=True)
        return b.current
    b.support.depth.update = public
    b.reading = section()
    monkeypatch.setattr(tip_sections, "observe", lambda *args: {"left": b.reading, "right": b.reading})
    return b


def start(b):
    e = b.entry
    for miss in (0, 1):
        b.until("lift", exposed=True)
        assert e.misses == miss and not e.retired
        b.until("open", exposed=True)
        assert e.misses == miss+1
    b.until("low_drop", exposed=True)
    np.testing.assert_allclose(e.goal[:, :2], e.pos[:, :2])
    assert e.retired and not b.support.tests
    b.until("low_set", exposed=True)
    assert np.all(e.pos[:, 2] < e.tip[:, 2] - [.125, .165])
    np.testing.assert_allclose(e.goal-e.tip, [[-.075, .025, -.135], [-.105, -.125, -.195]])


def test_opt_in_only():
    p = WristPolicy()
    assert p.entry_factory is offline_entry.Entry
    p.entry_factory = LowEntry
    p.reset()
    assert p.entry_factory is LowEntry
    assert WristPolicy().entry_factory is offline_entry.Entry


def test_gate_is_specific_to_displaced_opening():
    relative = np.array([[-.090, -.05, -.12], [-.10, .09, .045]])
    assert displaced(section(), relative)
    assert not displaced(section(y=-45, yy=55), relative)
    assert not displaced(section(zz=0), relative)
    assert not displaced(section(y=25), relative)
    assert not displaced(section(), relative * [1, -1, 1])
    assert not displaced(section(), relative * [1, 1, -1])
    assert not displaced(None, relative)


def test_wrap_window_must_include_the_tip():
    row = section(y=-84, z=-72, yy=13, zz=24)
    band = row["at_tip20"]
    row.update(at_tip20=None, nearest_40_80=band)
    for lip in band["lips_minus_tip_W"]:
        lip[0] = -19.
    band.update(edge_minus_tip_x_W=0., two_robot_fraction=.5)
    assert _pair(row, True) is None
    assert _pair(row, True, wrapping=True) == (-84, -72, 13, 24)
    band.update(edge_minus_tip_x_W=-1.)
    assert _pair(row, True, wrapping=True) is None
    band.update(edge_minus_tip_x_W=0., two_robot_fraction=.25)
    assert _pair(row, True, wrapping=True) is None


@pytest.mark.parametrize("reverse", [False, True])
def test_two_measured_misses_dual_crossing_and_real_probe(monkeypatch, reverse):
    b = make_bench(monkeypatch, reverse)
    start(b)
    e = b.entry
    b.reading = section(-66, -120, 48, -90)
    b.until("low_lift", exposed=True)
    for target, far in enumerate((-67, -40, -15), 2):
        b.reading = section(-68, -90, 48, far)
        for _ in range(80):
            b.step(exposed=True)
            if e.lifts == target:
                break
        assert e.lifts == target and e.phase == "low_lift"
    b.reading = section(-74, -81, 40, 8)
    b.until("low_draw", exposed=True)
    np.testing.assert_allclose(e.goal-e.pos, [[0, -.028, 0], [0, 0, 0]], atol=1e-6)
    b.reading = section(-112, -102, -20, 30)
    b.until("low_follow", probe=True)
    assert not b.support.pending and not b.support.tests and not any(e.tested)
    assert b.step(left=True) == "low_check"
    assert b.step(left=True) == "test"
    for _ in range(4):
        b.step(left=True, move=False)
    assert not b.support.tests
    b.until("lower", left=True)
    assert 5 <= b.support.tests["left"]["inward_mm"] <= 10
    assert b.support.tests["left"]["jaw"] == ("R0" if reverse else "R1")
    assert e.tested == [True, False] and e.active == 1


@pytest.mark.parametrize("scenario", ["occluded", "stalled", "retry", "right", "recovering", "test"])
def test_no_false_trigger(monkeypatch, scenario):
    b = make_bench(monkeypatch)
    e = b.entry
    b.until("align", exposed=True)
    if scenario == "retry":
        e.tries = [11, 0]
    if scenario in ("right", "recovering", "test"):
        e.misses = 2
        if scenario == "right":
            e.active = 1
        elif scenario == "recovering":
            e.recovering = True
        else:
            b.support.tests["left"] = dict(end=1)
    for _ in range(220):
        phase = b.step(exposed=scenario not in ("occluded", "test"),
                       move=scenario != "stalled" or e.phase != "lift")
        assert not phase.startswith("low_")
        if e.phase == "open":
            break
    if scenario in ("occluded", "stalled", "retry"):
        assert e.misses == int(scenario == "retry")


@pytest.mark.parametrize("fault", ["missing", "stall", "no_gain", "fold", "unverified"])
def test_bounded_recovery_without_unverified_support(monkeypatch, fault):
    b = make_bench(monkeypatch)
    start(b)
    e = b.entry
    b.reading = dict(missing=None, stall=section(), no_gain=section(),
                     fold=section(zz=20), unverified=section(agree=0))[fault]
    path = []
    for _ in range(360):
        phase = b.step(exposed=True, move=fault != "stall" or e.viewed)
        if not path or phase != path[-1]:
            path.append(phase)
        if phase == "lower":
            break
    assert path[-4:] == ["low_check", "low_view", "low_unload", "lower"]
    assert path.count("low_view") == 1 and e.draws == 0 and e.lifts <= 2
    assert e.active == 1 and e.retired and np.all(e.pos[:, 2] <= e.tip[:, 2]-[.125, .155])
    assert not b.support.tests and not any(e.tested)
    # Even on a later exposed retry there is no second low approach.
    b.reading = section()
    for _ in range(200):
        assert not b.step(exposed=True).startswith("low_")


def test_new_opposite_support_halts_without_a_draw(monkeypatch):
    b = make_bench(monkeypatch)
    start(b)
    for _ in range(20):
        assert b.step(right=True) == "low_check"
    np.testing.assert_allclose(b.entry.pos, b.entry.goal)
    assert not b.support.tests
    b.until("lower", exposed=True)
    assert b.entry.active == 1


def test_ambiguous_contact_rechecks_and_accepts_new_wrist_evidence(monkeypatch):
    b = make_bench(monkeypatch)
    start(b)
    b.reading = None
    b.until("low_view")
    b.until("low_check")
    for _ in range(25):
        assert b.step() == "low_check"
    b.until("test", left=True)
    assert not b.support.tests


def test_no_sweep_while_vertical_clearance_is_blocked(monkeypatch):
    b = make_bench(monkeypatch)
    start(b)
    b.until("low_lift", exposed=True)
    b.reading = section(zz=-27)
    for _ in range(16):
        b.step(exposed=True)
    b.reading = None
    b.until("low_unload", exposed=True)
    for _ in range(90):
        assert b.step(exposed=True, move=False) == "low_unload"
    b.until("lower", exposed=True)
    assert b.entry.active == 1


@pytest.mark.parametrize("reading", [None, section(z=-10)])
def test_abort_during_lift(monkeypatch, reading):
    b = make_bench(monkeypatch)
    start(b)
    b.until("low_lift", exposed=True)
    b.reading = reading
    for _ in range(5):
        if b.step(exposed=True) == "low_check":
            break
    assert b.entry.phase == "low_check"
    assert b.entry.draws == 0 and not b.support.tests


def test_right_first_fallback_retests_both_before_upper_body(monkeypatch):
    b = make_bench(monkeypatch)
    e = b.entry
    start(b)
    b.reading = None
    b.until("lower", exposed=True)
    assert e.active == 1 and not e.upper
    b.reading = section()
    b.until("align", exposed=True)
    b.until("lower", right=True)
    assert e.active == 0 and e.recovering
    assert not b.support.tests and b.support.started is None
    b.until("align", right=True)
    b.until("verify", left=True, right=True)
    left, right = b.support.tests["left"], b.support.tests["right"]
    assert 5 <= left["inward_mm"] <= 10 and 5 <= right["inward_mm"] <= 10
    assert left["end"] <= right["start"] and left["jaw"] != right["jaw"]
    for _ in range(11):
        assert b.step(left=True, right=True) == "verify"
    assert b.step(left=True, right=True, sustained=True) == "elbow"
    assert b.support.started == b.support.step and not e.upper
    monkeypatch.setattr(e, "_measure_arms", lambda *a: readings())
    b.until("forearm_draw", left=True, right=True)
    assert e.upper and e.retired
    b.support.tests.pop("right")
    assert b.step(left=True, right=True) == "verify"
    assert not e.upper


def test_gripper_release_does_not_rearm_a_spent_attempt(monkeypatch):
    b = make_bench(monkeypatch)
    start(b)
    b.obs["gripper_close_command"][0] = False
    assert b.step() == "present"
    assert b.entry.retired and not b.entry.upper and not any(b.entry.tested)


def test_nonqualifying_attempts_keep_original_wrist_commands(monkeypatch):
    b = make_bench(monkeypatch)
    baseline = Bench()
    for _ in range(350):
        assert b.step(exposed=True) == baseline.step(exposed=True)
        for key in ("base_pose_world", "grasp_pose_base", "controller_target"):
            np.testing.assert_array_equal(b.obs[key], baseline.obs[key])
        if b.entry.misses == 2:
            break
    assert b.entry.misses == 2 and not b.entry.retired


def test_centered_window_can_identify_a_displaced_opening_without_a_direct_strip():
    row = section(y=-33, z=-78, yy=78, zz=-63, agree=.5)
    band = row["at_tip20"]
    for lip in band["lips_minus_tip_W"]:
        lip[0] = -2.
    band.update(edge_minus_tip_x_W=0., inclined_gap=45.)
    row.update(at_tip20=None, nearest_40_80=band)
    relative = np.array([[-.078, -.048, -.115], [-.08, .099, .048]])
    assert displaced(row, relative)
    band["inclined_gap"] = 15.
    assert not displaced(row, relative)
