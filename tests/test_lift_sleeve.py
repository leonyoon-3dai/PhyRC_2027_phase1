"""Synthetic dressing trials, including two independently verified grips."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from participant.score_first import free_sleeve as fs, wrist_stream
from participant.score_first.free_clock import valid_duration
from test_score_free_sleeve import Run


def prepare(monkeypatch, side="left"):
    r = Run(monkeypatch, side)
    r.surface = dict(upper_mm=24., lower_mm=-68., upper_views=[1, 2, 3, 4],
                     near_views=[[1, 3], [2, 4]], wrist_clear_views=[1, 3], ambiguous=False)
    r.coverage = {s: {"rim_mm": -89., "blue_mm": -130.} for s in ("left", "right")}
    monkeypatch.setattr(fs.center_layer, "measure", lambda *args: deepcopy(r.surface))
    monkeypatch.setattr(fs, "_coverage", lambda *args: deepcopy(r.coverage))
    r.controller = fs.FreeSleeve(SimpleNamespace(reference=r.obs), "lift-"+side)
    return r


def anchor(r):
    a = r.controller.first
    p = r.travel()
    assert p["close_jaw"] == p["center"]["center_jaw"] == f"R{a}"
    r.close(a)
    assert r.tick("verify_first")["purchase_visible"]
    r.cmd("review", check=f"HOLD-R{a} anchored")
    p = r.tick("choose_second")
    assert not p["center"]["ready"] and p["close_jaw"] is None
    return a


def raise_jaw(r, a, mm):
    r.cmd("review", move=.05)
    r.surface["upper_mm"] += mm
    r.obs["grasp_pose_base"][a, 2] += mm/1000


@pytest.mark.parametrize("side", ["left", "right"])
def test_anchor_and_elevation_before_wrist_grasp(monkeypatch, side):
    r = prepare(monkeypatch, side)
    a = anchor(r)
    assert a == (1 if side == "left" else 0)
    with pytest.raises(ValueError, match="phase or decision boundary mismatch"):
        r.close(1-a)
    raise_jaw(r, a, 7.)
    p = r.tick("choose_second")
    assert p["center"]["ready"] and p["center"]["layer_gap_change_mm"] == 7.
    assert p["close_jaw"] == f"R{1-a}"
    r.close(1-a)
    assert r.tick("verify_second")["purchase_visible"]
    r.cmd("review", check=f"HOLD-R{1-a} sleeve")
    assert r.tick("thread")["grasped"] == [True, True]
    r.cmd("sleeve", move=.05)
    r.coverage["right" if side == "left" else "left"]["rim_mm"] -= 20
    p = r.tick("reassess")
    assert p["band"]["switch"] == "protect_other_arm" and p["band"]["release_helper"]
    with pytest.raises(ValueError, match="central support"):
        r.cmd("recover", (a-1, -a))
    r.cmd("recover", (-a, a-1))
    assert r.controller.grasped[a] and not r.controller.grasped[1-a]


@pytest.mark.parametrize("case", ["overlap", "single", "wrong_jaw"])
def test_reject_ambiguous_center(monkeypatch, case):
    r = prepare(monkeypatch)
    if case == "overlap":
        r.surface["ambiguous"] = True
    if case == "single":
        r.surface["upper_views"] = [2]
    if case == "wrong_jaw":
        r.surface["near_views"][1] = []
    assert r.travel()["close_jaw"] is None
    with pytest.raises(ValueError, match="phase or decision boundary mismatch"):
        r.close(1)


@pytest.mark.parametrize("fault", ["lower", "too_high", "occluded", "other"])
def test_protect_and_reselect_before_closing_wrist(monkeypatch, fault):
    r = prepare(monkeypatch)
    a = anchor(r)
    raise_jaw(r, a, 24 if fault == "too_high" else 7)
    if fault == "lower":
        r.surface["lower_mm"] += 14
    if fault == "occluded":
        r.surface["wrist_clear_views"] = []
    if fault == "other":
        r.coverage["right"]["rim_mm"] -= 18
    p = r.tick("reassess")
    assert p["center"]["reset_center"] and not p["center"]["ready"] and p["close_jaw"] is None
    r.cmd("recover", (0, -1))


def test_cloth_patch_jump_does_not_unlock_wrist(monkeypatch):
    r = prepare(monkeypatch)
    anchor(r)
    r.surface["upper_mm"] += 8
    for _ in range(4):
        r.cmd("review")
        assert r.tick("choose_second")["close_jaw"] is None
    r.cmd("review")
    assert r.tick("reassess")["band"]["switch"] == "reselect_center"


def test_includes_replay_and_time_guards():
    for name in ("lift-left", "lift-right"):
        assert name in wrist_stream.FREE and name in wrist_stream.FOCUS
        assert "center" in fs.briefing(name)
        assert all(valid_duration(name, n) for n in (600, 900, 1200, 1800, 2400))
        assert not valid_duration(name, 599)
