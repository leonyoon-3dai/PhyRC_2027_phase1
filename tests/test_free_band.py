"""Synthetic public observations for the unilateral hem and cuff sequence."""
from types import SimpleNamespace

import numpy as np
import pytest

from participant.score_first import free_sleeve as free, wrist_stream, wrist_publish
from participant.score_first.exit_focus import FreePreparation
from test_score_free_sleeve import Run


def exercise(monkeypatch, side="left"):
    r = Run(monkeypatch, side)
    r.controller = free.FreeSleeve(SimpleNamespace(reference=r.obs), "band-"+side)
    r.coverage = {s: dict(rim_mm=-130., blue_mm=-165.) for s in ("left", "right")}
    r.g.update(blue_pair=[1, 3], clear=[1, 3])
    r.edges = [[1, 3], [2, 4]]
    monkeypatch.setattr(free, "_coverage", lambda *args: {k: dict(v) for k, v in r.coverage.items()})
    monkeypatch.setattr(free, "_edge_views", lambda *args: [v.copy() for v in r.edges])
    return r


@pytest.mark.parametrize("side", ("left", "right"))
def test_new_strategy_uses_release_preparation_and_preserves_legacy(monkeypatch, side):
    v = "band-"+side
    assert {v, "free-"+side} <= set(wrist_stream.FREE) <= set(wrist_stream.FOCUS)
    assert v in wrist_publish.STRATEGIES and wrist_stream.horizon(v) == 2400
    assert FreePreparation._limits(None, side) == (-120, -170)
    assert "CLOSED" in wrist_stream.briefing("recheck", side, v)
    guidance = wrist_stream.briefing("advance", side, v)
    assert "BOTH grip actions -1" in guidance
    assert f"wearer's {side} arm" in guidance and "same line" in guidance
    assert "release_helper" in guidance and "No idle waits" in guidance
    assert "release_helper" not in free.briefing("free-"+side)
    original = Run(monkeypatch, side)
    assert "band" not in original.tick("release")


@pytest.mark.parametrize("side", ("left", "right"))
def test_net_gain_then_transfer_only_helper(monkeypatch, side):
    r = exercise(monkeypatch, side)
    lead = r.controller.i
    helper = 1-lead
    r.thread()
    for step in range(3):
        r.cmd("sleeve", move=.1)
        r.coverage[side].update(rim_mm=-91.+step*6, blue_mm=-144.+step*7)
        r.g["blue_mm"][0] -= 4
        r.g["offset_mm"][helper][1] += 7
        p = r.tick("thread" if step < 2 else "reassess")
    signal = p["band"]
    assert signal["samples"] == 4 and signal["wrist_depth_two_views"] == 4
    assert signal["switch"] == "near_elbow" and signal["release_helper"]
    assert signal["wrist_centering_mm"] == 8 and signal["tips_two_views"] == 0
    assert "sleeve" not in p["allowed"]
    with pytest.raises(ValueError):
        r.cmd("recover", (lead-1, -lead))
    r.cmd("recover", (-lead, lead-1))
    r.obs["gripper_close_command"][helper] = False
    assert r.tick("recover")["band"]["mode"] == "sleeve"
    r.cmd("review")
    r.obs["fingertip_origin_distance"][helper] = .095
    assert r.tick("choose_second")["close_jaw"] is None
    r.cmd("review", move=.1)
    r.g["offset_mm"][helper][1] -= 18
    assert r.tick("choose_second")["close_jaw"] == f"R{helper}"
    r.close(helper)
    assert r.tick("verify_second")["purchase_visible"]
    r.cmd("review", check=f"HOLD-R{helper}")
    assert r.tick("thread")["band"]["samples"] == 1
    assert all(r.controller.grasped)


@pytest.mark.parametrize("fault", ["occlusion", "patch", "flat", "other"])
def test_stop_on_weak_evidence_and_never_resume_same_tug(monkeypatch, fault):
    r = exercise(monkeypatch)
    r.thread()
    for step in range(3):
        r.cmd("sleeve", move=.1)
        # Visible back-and-forth motion gives zero net travel over four rows.
        r.coverage["left"]["rim_mm"] = [-124., -130., -124.][step]
        if fault == "occlusion" and step == 2:
            r.coverage["left"]["rim_mm"] = None
        if fault == "patch" and step == 2:
            r.coverage["left"]["rim_mm"] = -30.
            r.g["blue_pair"] = [2, 4]
        if fault == "other":
            r.coverage["right"]["rim_mm"] -= 12
        r.g["offset_mm"][1][1] += 6
        r.g["blue_mm"][0] += 5
        p = r.tick("thread" if step < 2 else "reassess")
    assert p["band"]["switch"] == dict(occlusion="check_edge", patch="check_edge",
                                        flat="no_hem_gain", other="protect_other_arm")[fault]
    if fault == "patch":
        assert p["band"]["rim_net_mm"] is p["band"]["wrist_centering_mm"] is None
    with pytest.raises(ValueError):
        r.cmd("sleeve", move=.1)
    r.cmd("review")
    r.g["cameras"][0]["dir"] = [.95, .3, 0.]
    assert "sleeve" not in r.tick("reassess")["allowed"]


def test_cannot_close_on_uncorroborated_yellow_or_open_without_anchor(monkeypatch):
    r = exercise(monkeypatch)
    r.edges[0] = [1]
    assert r.travel()["close_jaw"] is None
    r.cmd("review")
    r.edges[0] = [1, 3]
    assert r.tick("choose")["close_jaw"] == "R0"
    with pytest.raises(ValueError):
        r.cmd("regrasp", (1, 0), views=[2, 4])
    r = exercise(monkeypatch)
    r.thread()
    for phase in ("thread", "reassess"):
        r.cmd("sleeve", move=.1)
        r.g["offset_mm"][1][1] += 6
        if phase == "reassess":
            r.g["pinch_views"][0] = [1]
        p = r.tick(phase)
    assert p["band"]["switch"] == "stalled" and not p["band"]["release_helper"]
    with pytest.raises(ValueError):
        r.cmd("recover", (0, -1))


def test_local_edge_rejects_distant_stripe_and_missing_reference(monkeypatch):
    arm = np.zeros(3), np.eye(3), .30, .12
    obs = dict(grasp_pose_base=np.array([[0, .22, 0], [.25, .22, 0]]), base_pose_world=[0, 0])
    monkeypatch.setattr(free.policy, "world", lambda pos, base: pos)
    monkeypatch.setattr(free.policy, "colors", lambda obs, cam: ("blue", "yellow", None))
    monkeypatch.setattr(free.policy, "cloud", lambda obs, cam, mask:
                        np.tile([0., .22 if cam <= 2 or mask == "blue" else .10, 0.], (4, 1)))
    assert free._edge_views(obs, arm, -80.) == [[1, 2], []]
    assert free._edge_views(obs, arm, None) == [[], []]
    assert free._edge_views(obs, None, -80.) == [[], []]
