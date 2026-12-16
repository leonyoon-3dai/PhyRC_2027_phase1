"""Synthetic public boundaries. No actor, replay, simulator or scorer."""
from copy import deepcopy
import json
from types import SimpleNamespace

import numpy as np
import pytest

from participant.score_first import cuff_window, sleeve_pair, sleeve_views
from test_score_operator_progress import choice, observation, report


@pytest.fixture
def scene(monkeypatch):
    def build(variant="grip-left"):
        obs = observation()
        tests = dict(left=dict(start=1, end=7, jaw="R1", inward_mm=5.5),
                     right=dict(start=8, end=15, jaw="R0", inward_mm=6.1))
        p = SimpleNamespace(reference=obs, step=25, started=25, tests=tests, lead="left",
                            closed=True, pair_until=1250)
        v = dict(cloth=[1, 2, 3, 4], left_elbow=[1, 3], right_elbow=[2, 4],
                 R0=[1, 3], R1=[2, 4], left_hand=[1, 3], right_hand=[2, 4])
        g = dict(framed=[1, 2, 3, 4], clear=[3, 4], blue_views=[1, 2, 3, 4],
                 grip_views=[[1, 3], [2, 4]], pinch_views=[[1, 3], [2, 4]],
                 gap_mm=250., base_mm=950., blue_mm=[0., 0., 0.],
                 offset_mm=[[35., 0., 0.], [-215., 0., 0.]])
        s = SimpleNamespace(obs=obs, p=p, v=v, g=g, rows=np.array([[4., -20., 7.], [8., -30., -3.]]))
        monkeypatch.setattr(sleeve_views, "measure", lambda *a: deepcopy(g))
        monkeypatch.setattr(cuff_window, "_arms", lambda ref: [(None, None, .3, .1)]*2)

        def measure(frame, arms, *, response=False):
            if response:
                return np.array([[300+h, x, 0., 0., 0.] for h, _, x in s.rows])
            return s.rows.copy()

        monkeypatch.setattr(cuff_window, "_measure", measure)
        d = s.tracker = sleeve_pair.PairDressing(p, variant)
        if d.i:
            g["offset_mm"].reverse()

        def tick(count):
            for _ in range(count):
                p.step += 1
                assert d.observe(obs, p.step)
                p.closed = bool(np.all(obs["gripper_close_command"]))
            packet = d.packet(v)
            assert json.dumps(packet, allow_nan=False) == json.dumps(d.packet(v), allow_nan=False)
            return packet

        def send(stage="review", tag=None, grip=0., release="none", move=0., **changes):
            citations = {d.focus+"_views": [1, 2, 3, 4],
                         ("right" if not d.i else "left")+"_views": [2, 4] if not d.i else [1, 3]}
            grip_rows = [0., 0.]
            grip_rows[d.i] = grip
            r = report(**(citations | dict(release=release) | changes))
            c = choice(stage, r, grip=grip_rows, check=tag or "RIM-"+d.focus)
            c["segments"][0]["action"][d.i][0] = move
            before = deepcopy(c)
            d.command(c, obs, p.step, v)
            assert c == before

        s.tick, s.send = tick, send
        return s
    return build


def ready(s):
    assert "sleeve" not in s.tick(10)["allowed"]
    s.send()
    assert "sleeve" in s.tick(4)["allowed"]
    s.send()
    return s.tick(4)


@pytest.mark.parametrize("variant", sleeve_pair.VARIANTS)
def test_geometry_alone_never_unlocks_sleeve_or_release(scene, variant):
    s = scene(variant)
    assert "RIM-"+s.tracker.focus in sleeve_pair.briefing(variant)
    s.tick(10)
    s.send(tag="unknown")
    assert "sleeve" not in s.tick(4)["allowed"]
    s.send()
    s.g["clear"] = [1, 3]
    packet = s.tick(4)
    assert "sleeve" not in packet["allowed"] and not packet["release_options"]
    assert packet["cuff_search"]["pair"]["phase"] == "two_views"


@pytest.mark.parametrize("variant", ["pair-left", "pair-right"])
def test_pair_is_closed_and_side_specific(scene, variant):
    s = scene(variant)
    packet = ready(s)
    assert not packet["release_options"] and packet["cuff_search"]["target"] == s.tracker.focus
    with pytest.raises(ValueError):
        s.send("regrasp", grip=-1, release=s.tracker.jaw)
    s.send("sleeve")
    assert s.tracker.last_probe == (s.tracker.focus, s.p.step)


@pytest.mark.parametrize("variant", ["grip-left", "grip-right"])
def test_one_jaw_reclose_fresh_purchase_and_arm_checks(scene, variant):
    s = scene(variant)
    d = s.tracker
    assert ready(s)["release_options"] == [d.jaw]
    with pytest.raises(ValueError):
        s.send("regrasp", grip=-1., release=d.jaw, move=.1)
    s.send("regrasp", grip=-1., release=d.jaw)
    s.obs["gripper_close_command"][d.i] = False
    s.obs["fingertip_origin_distance"][d.i] = .065
    packet = s.tick(4)
    assert not packet["release_options"] and "sleeve" not in packet["allowed"]
    assert packet["cuff_search"]["pair"]["approach"]
    assert packet["cuff_search"]["exit_focus"]["evidence"] is None
    s.send("regrasp", move=.1)
    s.rows[1-d.i, 0] -= 12
    assert s.tick(4)["cuff_search"]["pair"]["close_now"]
    with pytest.raises(ValueError):
        s.send("regrasp", move=.1)
    s.send("recover", grip=1)
    s.obs["gripper_close_command"][d.i] = True
    s.obs["fingertip_origin_distance"][d.i] = .041
    s.rows[1-d.i, 0] += 12
    assert s.tick(2)["allowed"] == ["review", "recover"]
    s.send(tag="GRASP-"+d.focus)
    assert not d.pending.get("purchase")
    assert "sleeve" not in s.tick(10)["allowed"]
    s.send(tag="GRASP-"+d.focus)
    assert d.transfer and d.pending.get("purchase")
    s.tick(10)
    s.send(tag="GRASP-"+d.focus)
    assert d.transfer is None and d.confirmed["purchase"]
    assert not ready(s)["release_options"]


@pytest.mark.parametrize("bad", ["clock", "support", "retreat", "range", "jaw", "tests"])
def test_release_guards(scene, bad):
    s = scene()
    ready(s)
    if bad == "clock":
        s.p.pair_until = s.p.step+50
    if bad == "support":
        s.g["grip_views"][1] = [2]
    if bad == "retreat":
        s.rows[0, 0] -= 11
    if bad == "range":
        s.g["offset_mm"][0][0] = 180.
    if bad == "jaw":
        s.g["gap_mm"] = 85.
    if bad == "tests":
        del s.p.tests["right"]
    assert not s.tick(4)["release_options"]


def request_switch(s):
    d = s.tracker
    ready(s)
    s.send("sleeve")
    for token in ("checking", "HANDOFF-"+("left" if d.i else "right")):
        s.tick(4)
        s.send(tag=token, **{d.initial+"_exit": "through"})
    return s.tick(4)


@pytest.mark.parametrize("variant", sleeve_pair.VARIANTS)
def test_handoff_needs_new_rim_and_preserves_first_exit(scene, variant):
    s = scene(variant)
    packet = request_switch(s)
    d = s.tracker
    first = d.initial+"_exit"
    pair = packet["cuff_search"]["pair"]
    assert pair["focus"] != pair["initial"] == variant.split("-")[1]
    assert pair["handoff_step"] == s.p.step == s.p.pair_handoff
    assert not pair["protect_first"] and not pair["frozen"]
    assert packet["cuff_search"]["exit_focus"]["side"] == d.focus
    assert first in packet["confirmed"] and d.last_probe is None
    assert "rim" not in packet["pending"] and "sleeve" not in packet["allowed"]
    assert packet["cuff_search"]["response"]["last_probe"] is None
    assert not packet["release_options"]
    s.send(**{first: "through"})
    assert "sleeve" in s.tick(4)["allowed"]
    s.send("sleeve", **{first: "through"})
    assert d.last_probe == (d.focus, s.p.step)
    s.tick(4)
    s.send(tag="HANDOFF-"+d.initial, **{first: "unknown"})
    packet = s.tick(4)
    assert packet["cuff_search"]["pair"]["protect_first"] and first in packet["confirmed"]
    s.send(**{first: "inside"})
    packet = s.tick(4)
    assert packet["cuff_search"]["pair"]["frozen"] and first not in packet["confirmed"]
    assert packet["allowed"] == ["review", "recover"] and not packet["release_options"]
    assert d.focus == pair["focus"]


@pytest.mark.parametrize("reason", ["no_advance", "late", "no_hand", "one_citation", "no_support", "move"])
def test_handoff_not_from_time_or_unverified_sighting(scene, reason):
    s = scene("pair-left")
    ready(s)
    s.send("sleeve")
    s.tick(4)
    s.send(left_exit="through")
    s.tick(4)
    if reason == "no_advance":
        del s.p.pair_until
    if reason == "late":
        s.p.pair_until = s.p.step+201
    s.send(tag="HANDOFF-right", left_exit="through",
           left_views=[1] if reason == "one_citation" else [1, 3],
           move=.01 if reason == "move" else 0.)
    if reason == "no_hand":
        s.v["left_hand"] = [1]
    if reason == "no_support":
        s.g["grip_views"][1] = []
    pair = s.tick(4)["cuff_search"]["pair"]
    assert pair["handoff_step"] is None and pair["focus"] == "left"
