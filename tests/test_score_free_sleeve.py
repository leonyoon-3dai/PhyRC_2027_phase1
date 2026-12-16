"""Synthetic public measurements for the two open-jaw approaches."""
from copy import deepcopy
import json
from types import SimpleNamespace

import pytest

from participant.score_first import free_sleeve as free
from test_score_operator_progress import choice, observation, report


class Run:
    def __init__(self, monkeypatch, side="left"):
        self.obs = observation()
        self.step = 0
        self.g = dict(offset_mm=[[-260., 0., 0.], [280., 0., 0.]],
                      jaw_mm=[260, 280], gap_mm=540, base_mm=950,
                      blue_mm=[30., 0., 0.], blue_views=[1, 2, 3, 4],
                      grip_views=[[1, 3], [2, 4]], pinch_views=[[1, 3], [2, 4]],
                      near_blue_mm=[20., 20.], cameras=[dict(dir=[1., 0., 0.]) for _ in range(4)])
        self.tips = []
        monkeypatch.setattr(free.cuff_window, "_arms", lambda ref: None)
        monkeypatch.setattr(free, "_tips", lambda *args: self.tips.copy())
        monkeypatch.setattr(free.sleeve_views, "measure", lambda *args: deepcopy(self.g))
        monkeypatch.setattr(free.operator_progress, "visible", lambda *args: dict(
            cloth=[1, 2, 3, 4], left_hand=[1, 3], right_hand=[2, 4]))
        self.controller = free.FreeSleeve(SimpleNamespace(reference=self.obs), "free-"+side)

    def tick(self, phase):
        self.step += 10
        old = dict(tests={"left": 1}, sustained=True, elbow_allowed=True)
        state = self.controller.observe(self.obs, self.step, old)
        json.dumps(state, allow_nan=False)
        assert old["tests"] and not state["tests"] and not state["sustained"]
        packet = state["free_sleeve"]
        assert packet["phase"] == phase
        return packet

    def cmd(self, stage, grips=(0, 0), *, move=0., check="inspect", exit_="inside", views=None):
        side = self.controller.side
        r = report(**{side+"_views": [1, 2, 3, 4] if views is None else views,
                      side+"_exit": exit_})
        decision = choice(stage, r, grips, check=check)
        decision["segments"][0]["action"][0][0] = move
        old = deepcopy(decision)
        self.controller.command(decision, self.obs, self.step)
        assert decision == old

    def travel(self):
        self.tick("release")
        self.cmd("regrasp", (-1, -1))
        self.obs["gripper_close_command"][:] = False
        self.obs["fingertip_origin_distance"][:] = .095
        row = self.tick("travel")
        assert row["after_release"]["gap_mm"] == [95., 95.]
        self.cmd("review", move=.1)
        self.g.update(offset_mm=[[-50., 0., 0.], [60., 0., 0.]], jaw_mm=[50, 60], gap_mm=110)
        return self.tick("choose")

    def close(self, i):
        self.cmd("regrasp", (1-i, i))
        self.obs["gripper_close_command"][i] = True
        self.obs["fingertip_origin_distance"][i] = .045

    def thread(self):
        p = self.travel()
        first = self.controller.i
        for i, order, phase in ((first, "first", "choose_second"), (1-first, "second", "thread")):
            assert p["close_jaw"] == f"R{i}"
            self.close(i)
            assert self.tick("verify_"+order)["purchase_visible"]
            self.cmd("review", check=f"HOLD-R{i} confirmed")
            p = self.tick(phase)
        assert all(p["grasped"])


@pytest.mark.parametrize("side,lead", [("left", 0), ("right", 1)])
def test_open_travel_and_fresh_ordered_purchases(monkeypatch, side, lead):
    run = Run(monkeypatch, side)
    assert run.controller.i == lead
    assert side in free.briefing("free-"+side)
    run.thread()
    run.cmd("sleeve", move=.1, exit_="through")
    run.g["offset_mm"][0][0] += 7
    run.g["blue_mm"][0] -= 5
    p = run.tick("thread")
    assert p["exit_reports"] == 0
    assert p["progress"]["centering_mm"] == 5 and p["progress"]["jaw_motion_mm"] == 7
    run.tips = [1, 3]
    run.cmd("review", exit_="through", views=[1])
    assert run.tick("thread")["exit_reports"] == 0
    run.cmd("review", exit_="through")
    p = run.tick("thread")
    assert p["exit_reports"] == 1 and p["progress"]["new_tip"]
    run.cmd("review", exit_="through")
    assert run.tick("exit")["exit_confirmed"]
    with pytest.raises(ValueError):
        run.cmd("sleeve", move=.1)


def test_dual_stationary_release_and_physical_separation(monkeypatch):
    run = Run(monkeypatch)
    run.tick("release")
    for grip, move in [((-1, 0), 0), ((-1, -1), .1), ((0, 0), 0)]:
        with pytest.raises(ValueError):
            run.cmd("regrasp", grip, move=move)
    run.cmd("regrasp", (-1, -1))
    run.obs["gripper_close_command"][:] = False
    assert run.tick("separate")["after_release"] is None
    run.cmd("regrasp", (-1, -1))
    run.obs["fingertip_origin_distance"][:] = .095
    assert run.tick("travel")["close_jaw"] is None
    with pytest.raises(ValueError):
        run.cmd("regrasp", (1, 0))
    run.cmd("review")
    with pytest.raises(ValueError):
        run.cmd("review")


def test_fresh_physical_grip_and_visual_proof(monkeypatch):
    run = Run(monkeypatch)
    run.travel()
    for grip in ((0, 1), (1, 1)):
        with pytest.raises(ValueError):
            run.cmd("regrasp", grip)
    with pytest.raises(ValueError):
        run.cmd("regrasp", (1, 0), views=[1])
    run.close(0)
    run.obs["fingertip_origin_distance"][0] = .094
    assert not run.tick("verify_first")["purchase_visible"]
    run.cmd("review", check="HOLD-R0")
    run.obs["fingertip_origin_distance"][0] = .045
    run.g["pinch_views"][0] = [1]
    assert not run.tick("verify_first")["purchase_visible"]
    run.cmd("review", check="HOLD-R0")
    assert not any(run.tick("verify_first")["grasped"])
    run.cmd("recover", (-1, 0))
    run.obs["gripper_close_command"][0] = False
    assert run.tick("recover")["close_jaw"] is None
    run.cmd("review")
    run.obs["fingertip_origin_distance"][0] = .095
    assert run.tick("choose")["close_jaw"] == "R0"


def test_first_purchase_lost_before_helper(monkeypatch):
    run = Run(monkeypatch)
    run.travel()
    run.close(0)
    run.tick("verify_first")
    run.cmd("review", check="HOLD-R0")
    run.g["pinch_views"][0] = [1]
    assert run.tick("reassess")["close_jaw"] is None
    with pytest.raises(ValueError):
        run.cmd("regrasp", (0, 1))


def test_stall_requires_new_angle_or_material_response(monkeypatch):
    run = Run(monkeypatch)
    run.thread()
    for phase in ("thread", "reassess"):
        run.cmd("sleeve", move=.1)
        run.g["offset_mm"][0][0] -= 7
        p = run.tick(phase)
    assert p["stalls"] == 2 and p["progress"]["blue_shift_mm"] == 0
    with pytest.raises(ValueError):
        run.cmd("sleeve", move=.1)
    run.cmd("review")
    run.tick("reassess")
    run.cmd("review")
    run.g["cameras"][0]["dir"] = [.95, .3, 0.]
    assert not run.tick("thread")["stalls"]
