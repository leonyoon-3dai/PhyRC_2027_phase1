"""CPU-only public motion, interrupted camera agreement and fresh tests."""
import numpy as np
import pytest

from participant.score_first import policy, trajectory_refs
from participant.score_first.entry_carry import CARRY, CarryEntry, CarryPolicy
from test_offline_entry import Bench


def bench(index):
    b = Bench()
    old = b.entry
    b.entry = CarryEntry(old.limbs[:, 0], old.limbs, old.front, policy, variant=CARRY[index])
    return b


def test_factory_and_profiles():
    limbs = Bench().entry.limbs
    for i, variant in enumerate(CARRY):
        c = CarryPolicy(variant=variant, model=object())
        e = c.entry_factory(limbs[:, 0], limbs, np.array([0., 1., 0.]), policy)
        assert e.evidence is c.evidence and e.bridge_variant == variant
        assert e.profile == "bridge-soft" and e.restored == bool(i % 2)
        assert e.setting[4] == (38 if i//2 == 2 else 44)
    with pytest.raises(ValueError):
        CarryPolicy(variant="bridge-twin1", model=object())


def test_restored_left_starts_empty_retests_and_joins_nearest_crossing():
    b = bench(1)
    e = b.entry
    xyz = e.origin+e.tip+np.asarray(trajectory_refs.RIGHT[4][1:3])*.001
    for i, base in enumerate(b.obs["base_pose_world"]):
        base[:3] = xyz[i]-policy.rot(base) @ b.obs["grasp_pose_base"][i, :3]
    assert b.step() == "carry_left"
    assert b.step(left=True) == "carry_left"
    assert not b.support.tests and not any(e.tested)
    assert b.step(left=True) == "test"
    for _ in range(30):
        if b.step(left=True) == "trajectory_cross":
            break
    assert e.route == "RIGHT" and e.point == 4
    assert e.tested == [True, False] and set(b.support.tests) == {"left"}
    left = b.support.tests["left"]
    assert left["jaw"] == "R1" and 5 <= left["inward_mm"] <= 10
    assert b.support.step-left["end"] >= 10


def hidden(index=0):
    b = bench(index)
    e = b.entry
    e.rejoin = False
    e.heading = np.deg2rad([15., -161.])
    e.angles = np.deg2rad([5., -23.])
    e.order, e.active, e.route = [0, 1], 1, "RIGHT"
    e.state, e.seen, e.tested = ["wrist", "tip"], [15, 0], [True, False]
    e.pos = e.tip+np.array([[.098, -.114, -.185], [.059, -.110, -.040]])
    e._move("test", e.pos)
    e.lip = 91
    e.right_side = dict(wrist=71, patches=[dict(yz=[169, -69], cameras={4: [-24, 18, 169, -69, 14]})],
                        views={c: dict(warm=0, shell=0, contrast=[125, 310]) for c in (2, 4)})
    arms = [dict(grip=True, rim=.144, blue=.109), dict(grip=True, rim=.101, blue=.090)]
    e._measure_arms = lambda obs, pos: arms
    evidence = dict(left=True, right=False, sustained=False, testing_mm={}, tests=dict(
        left=dict(start=1, end=9, jaw="R1", inward_mm=5.3),
        right=dict(start=44, end=54, jaw="R0", inward_mm=5.1)))
    return b, e, evidence, arms


def advance(e, evidence):
    e.age += 1
    e.tick += 1
    e._advance(None, None, evidence)


def test_tested_but_hidden_pivots_then_requires_real_hold():
    b, e, evidence, _ = hidden()
    advance(e, evidence)
    assert e.phase == "carry_view"
    a = e._act(b.obs)
    assert a[1, 2] > 0 and not a[0, :8].any() and not a[1, 3:8].any()
    assert np.all(a[:, 8] == 1) and e.stages.wrists is None
    evidence.update(right=True, elbow_allowed=False)
    e.seen[1] = 3
    for _ in range(5):
        advance(e, evidence)
    assert e.phase == "verify" and all(e.tested)
    assert e.stages.wrists is None
    evidence.update(sustained=True, elbow_allowed=True)
    advance(e, evidence)
    assert e.phase == "elbow"


@pytest.mark.parametrize("reason", ["stall", "retreat", "lost"])
def test_diagnostic_is_bounded_and_reversed_without_granting_support(reason):
    b, e, evidence, arms = hidden(1)
    start = e.pos.copy()
    for _ in range(3):
        advance(e, evidence)
    assert e.phase == "carry_probe"
    assert np.linalg.norm(e.goal[1]-start[1]) == pytest.approx(.007)
    action = e._act(b.obs)
    assert action[1, :4].any() and not action[0, :8].any()
    e.pos = e.goal.copy()
    if reason == "retreat":
        arms[0]["rim"] -= .007
    if reason == "lost":
        arms[1]["grip"] = False
    advance(e, evidence)
    assert e.phase == "carry_return" and e.blocked
    np.testing.assert_allclose(e.goal, start)
    e.pos = e.goal.copy()
    for _ in range(120):
        advance(e, evidence)
    assert e.phase == "carry_watch" and e.probes == 1
    assert e.tested == [True, False] and e.stages.wrists is None


def test_no_blind_probe_on_single_view_or_missing_grip():
    _, e, evidence, arms = hidden(1)
    arms[1]["blue"] = None
    for _ in range(42):
        advance(e, evidence)
    assert e.phase == "carry_watch" and not e.probes
    assert not e.tested[1]


def test_interrupted_crossing_requires_five_stationary_frames_and_a_new_test():
    _, e, evidence, arms = hidden(1)
    del evidence["tests"]["right"]
    e.left_held = True
    e._move("follow", e.pos+[[0., 0., 0.], [0., -.035, 0.]])
    e.age = 5
    for _ in range(4):
        advance(e, evidence)
    assert not e.probes
    arms[1]["rim"] += .005
    advance(e, evidence)
    assert not e.probes
    for _ in range(4):
        advance(e, evidence)
    assert e.phase == "carry_probe" and e.late and e.probes == 1
    assert set(evidence["tests"]) == {"left"} and e.stages.wrists is None
    evidence["right"] = True
    e.seen[1] = 2
    advance(e, evidence)
    assert e.phase == "test" and e.goal[0, 0]-e.pos[0, 0] == pytest.approx(.0075)
    assert not e.tested[1] and e.stages.wrists is None
