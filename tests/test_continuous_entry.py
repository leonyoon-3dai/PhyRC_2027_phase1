"""CPU-only continuous control checks and optional R82 public-trace replay.

Run from the project root with PYTHONPATH=. python tests/test_continuous_entry.py
--replay PATH_TO_R82 --weights MLP_V3_NPZ. No environment is launched.
"""
from contextlib import redirect_stdout
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import hashlib
import io
import json

import numpy as np

from participant.score_first import advance_package as pack, continuous_entry as mod


def replay(run, weights):
    """Independently load the built practice ZIP. Never feed recorded actions to it."""
    import h5py
    from participant.table_pickup_pilot.eval_isaac import RGBD_FIELDS

    with TemporaryDirectory() as temp:
        dest = Path(temp)
        sha = pack.build(dest/"pilot.zip", weights, "advance-26", practice=True)
        with ZipFile(dest/"pilot.zip") as archive:
            archive.extractall(dest)
        spec = spec_from_file_location("continuous_pilot", dest/"policy.py")
        module = module_from_spec(spec)
        spec.loader.exec_module(module)
        agent = module.load_policy(None, None, None)
        agent.reset()
        with np.load(run/"reference.npz", allow_pickle=False) as reference, np.load(
                run/"slot/boundary.npz", allow_pickle=False) as boundary:
            agent.restore(dict(reference), dict(boundary))
        digest = hashlib.sha256()
        events = io.StringIO()
        with h5py.File(run/"result/rgbd.hdf5", "r") as trace, redirect_stdout(events):
            for k in range(821):
                obs = {name: trace[name][k] for name in RGBD_FIELDS}
                if k == 0:
                    assert agent.check(obs)["accepted"]
                action = agent(obs)
                expected = trace["actions"][k]
                assert action.dtype == expected.dtype and action.shape == expected.shape
                if k < 800:
                    if action.tobytes() != expected.tobytes():
                        raise AssertionError((k, agent.summary(), np.max(abs(action-expected))))
                    digest.update(action.tobytes())
                    assert not agent.milestones() and agent.summary()["first_elbow"] is None
                elif k == 800:
                    assert agent.milestones()["wrists"]["step"] == k
                    assert agent.summary()["first_elbow"] == k and agent.summary()["dual_s"] >= .5
                    assert type(agent.entry).__name__ == "ForearmArc" and not agent.entry.retesting
                    assert action.tobytes() != expected.tobytes() and action[:, 8].all()
                    assert agent.entry.moving == (1,) and not action[agent.entry.order[0], :8].any()
                    summary = agent.summary()
                    assert summary["steps"] == 801 and summary["max_tested_intervals"][-1] == 10
                    assert summary["first_tests"] == agent.support.tests
                    assert summary["first_elbows"] is None and not summary["sleeve_attempts"]
                    assert summary["variant"] == "advance-26"
                    assert not np.any(action[:, 4:8])
                    assert np.linalg.norm(agent.entry.goal[1]-agent.entry.goal[0]) < np.linalg.norm(
                        agent.entry.pos[1]-agent.entry.pos[0])
                else:
                    assert agent.support.step == k and agent.summary()["steps"] == k+1
                    assert "wrists" not in agent.milestones()
                    assert action[:, 8].all() and np.isfinite(action).all()
        def rows(label):
            return [json.loads(line.split(" ", 1)[1]) for line in events.getvalue().splitlines()
                    if line.startswith(label+" ")]
        assert [r["steps"] for r in rows("AdvanceEvidence")] == list(range(100, 801, 100))
        assert [(r["step"], r["qualified"]) for r in rows("ContinuousJoin")] == [(800, True)]
        assert [r["step"] for r in rows("WristStage") if r["stage"] == "wrists"] == [800]
        assert [r["steps"] for r in rows("WristEvidence") if "elbow" in r["event"]] == [801]
        return dict(zip_sha256=sha, matching_actions=800, prefix_sha256=digest.hexdigest(),
                    join_step=800, first_tests=summary["first_tests"])


if __name__ == "__main__":
    import argparse
    import json
    parser = argparse.ArgumentParser()
    parser.add_argument("--replay", type=Path, required=True)
    parser.add_argument("--weights", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(replay(args.replay, args.weights)))


def _arc(number=26, reverse=False):
    from test_advance_entry import rig, observed
    b, old = rig(reverse=reverse)
    args = old.limbs[:, 0], old.limbs, old.front, old.geo
    b.entry = e = mod.ForearmArc(*args, variant=f"advance-{number}", model=None)
    e._measure_arms = lambda obs, pos: b.arms
    for _ in range(55):
        if observed(b) == "elbow":
            break
    assert e.stages.wrists and not e.stages.ready and e.phase == "elbow"
    return b, e


def test_frozen_original_and_practice_only_new_profiles(tmp_path):
    import pytest
    from participant.score_first import carry82, advance_sim
    from test_measured_trial import model_input
    assert pack.CONTINUOUS_VARIANTS == mod.VARIANTS == advance_sim.CONTINUOUS[:4]
    assert len(pack.VARIANTS) == 34 and pack.FULL_VARIANTS == pack.VARIANTS[:26]
    assert {Path(carry82.__file__), Path(mod.__file__)} <= set(pack.sources())
    assert hashlib.sha256(Path(carry82.__file__).read_bytes()).hexdigest() == "bc0800d171dca5490f2bf160559d2ac7fd34b8383e3e7f1e8eb64babc8d6427e"
    settings = set()
    from test_advance_entry import rig
    _, old = rig()
    model = model_input(tmp_path, "mlp")
    for v in mod.VARIANTS:
        with pytest.raises(ValueError):
            pack.build(tmp_path/"full.zip", model, v, practice=False)
        controller = mod.ContinuousPractice(model=object(), variant=v)
        c = controller._new_entry(old.limbs[:, 0], old.limbs, old.front, old.geo)
        assert c.rejoin and not c.tested[0] and not c.tested[1]
        assert not c.stages.wrists and not c.waiting()
        settings.add((c.turn_deg, c.limit_mm, c.probe_mm))
        c.phase = "carry_watch"
        c.rescanned = True
        c.age = c.patience
        assert c.waiting()
    assert len(settings) == 4 and (7, 5, 9) in settings


def test_fresh_motion_and_same_stream_required_at_join():
    import pytest
    b, old = _arc()
    arc = mod.ForearmArc(old.limbs[:, 0], old.limbs, old.front, old.geo, variant="advance-26", model=None)
    arc._measure_arms = lambda obs, pos: b.arms
    with pytest.raises(ValueError):
        arc.join(old, b.support, b.obs)
    arc.evidence = old.evidence
    assert mod._qualified(old, b.support)
    b.support.current["sustained"] = False
    action = arc.join(old, b.support, b.obs)
    assert not action[:, :8].any() and action[:, 8].all()
    assert arc.phase == "recheck_hands" and not arc.pending_draw and arc.retesting
    assert arc.stages is old.stages and arc.evidence is old.evidence
    b.support.current["sustained"] = True
    old.stages.wrists["hold_intervals"] -= 1
    assert not mod._qualified(old, b.support)


def test_both_grips_closed_while_one_jaw_advances_then_the_other():
    from test_advance_entry import observed
    for number in range(26, 30):
        b, e = _arc(number, reverse=bool(number % 2))
        assert e.target_arm == number % 2 and e.moving == (1,)
        assert e.phase == "elbow" and e.stages.wrists["hold_intervals"] >= 10
        command = e._act(b.obs)
        assert command[:, 8].all() and not command[e.order[0], :8].any()
        width = np.linalg.norm(e.pos[1]-e.pos[0])
        new = np.linalg.norm(e.goal[1]-e.goal[0])
        assert width > new >= width-.004
        b.arms[1].update(rim=.105, blue=.095)
        for _ in range(20):
            observed(b)
            if e.followed_strokes:
                break
        assert e.followed_strokes == 1 and e.moving == (0,) and e.last_arm == 0
        assert not e._act(b.obs)[e.order[1], :8].any()


def test_tapered_span_and_lag_correction_with_right_hand_fixed():
    b, e = _arc()
    for span in (.255, .270, .275, .290):
        e.pos[1] = e.pos[0]+[span, 0, 0]
        e.pending_draw = None
        e.last_arm = 0
        # Right hem has progressed alone, left panel has slipped 4 mm.
        mm = e.start_mm + [[1, -4], [25, 1]]
        e._stroke_pair(mm)
        assert e.moving == (0,) and e.yaw[0] != e.heading[0]
        assert np.linalg.norm(e.goal[1]-e.goal[0]) >= span-max(0., span-.270)*.12-1e-9
        assert np.linalg.norm(e.goal[0]-e.pos[0]) <= .015
        np.testing.assert_array_equal(e.goal[1], e.pos[1])


def test_partial_progress_or_loss_cancels_draw_and_switches_side():
    from test_advance_entry import observed
    for issue in ("split", "other", "lost"):
        b, e = _arc()
        start = e.pos.copy()
        if issue == "split":
            b.arms[1]["rim"] += .005
        elif issue == "other":
            b.arms[0]["blue"] -= .003
        else:
            b.arms[0]["grip"] = False
        for _ in range(2):
            if observed(b) == "advance_return":
                break
        assert e.phase == "advance_return" and e.brake == 1
        np.testing.assert_allclose(e.goal, start)
        assert not e.followed_strokes and not e.cuff_tries
        if issue != "lost":
            for _ in range(36):
                if observed(b) == "advance_draw":
                    break
            assert e.moving == (0,) and e.yaw[0] != e.heading[0]


def test_alternate_paths_change_only_the_right_target_after_new_left_test():
    from test_advance_entry import rig
    _, old = rig()
    targets = []
    for v in mod.VARIANTS:
        e = mod.Crossing(old.limbs[:, 0], old.limbs, old.front, old.geo, variant=v, model=None)
        e.heading = e.angles = np.zeros(2)
        e.pos = e.tip.copy()
        e.active, e.route = 1, "RIGHT"
        e.tested = [True, False]
        e._move("trajectory_cross", e.pos)
        np.testing.assert_array_equal(e.goal[0], e.pos[0])
        targets.append(tuple(e.goal[1]))
        assert np.linalg.norm(e.goal[1]-e.pos[1]) < .005
    assert len(set(targets)) == len(mod.VARIANTS) and targets[0] == tuple(old.tip[1])
