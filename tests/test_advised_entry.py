"""Synthetic policy choices under public pose and camera measurements."""
import json

import numpy as np
import pytest

from participant.score_first import policy, tip_sections, wrist_mlp as mlp
from participant.score_first.advised_entry import AdvisedEntry
from test_offline_entry import Bench


class Pilot(Bench):
    def step(self, **kwargs):
        # A size-one clock also occurs in converted public recordings.
        self.obs["simulation_time_s"] = np.array([(self.support.step+1)/20])
        return super().step(**kwargs)

    def decision(self):
        count = self.entry.counts["decisions"]
        for _ in range(160):
            self.step()
            if self.entry.counts["decisions"] > count:
                return
        pytest.fail("No alignment decision")


def pilot(monkeypatch, prediction, opening="hidden"):
    bench = Pilot()
    bench.obs["fingertip_origin_distance"] = np.full((2, 1), .06)
    logits = np.zeros(len(mlp.INTENTS))
    if prediction:
        logits[mlp.INTENTS.index(prediction)] = 8
    model = mlp.WristMLP(np.zeros((mlp.INPUTS, mlp.HIDDEN)), np.zeros(mlp.HIDDEN),
                         np.zeros((mlp.HIDDEN, len(mlp.INTENTS))), logits)
    limbs = bench.entry.limbs
    bench.entry = AdvisedEntry(limbs[:, 0], limbs, bench.entry.front, policy, model)
    direct = None
    near = []
    if opening == "center":
        direct = dict(lips_minus_tip_W=[[0, -55, -40], [0, 55, -30]],
                      signed_gap_30deg=30, two_robot_fraction=1.)
    elif opening == "offset":
        near = [[40, -82, -40, 53, -75, 1]]
    rows = {s: dict(jaw=f"R{i}", jaw_minus_tip_W=[(2*i-1)*100, -5, -120],
                    at_tip20=direct, nearest_40_80=None, nearby20=near)
            for i, s in enumerate(("left", "right"))}
    monkeypatch.setattr(tip_sections, "observe", lambda *args: rows)
    return bench


def test_alignment_moves_both_corners_and_logs_real_step(monkeypatch, capsys):
    b = pilot(monkeypatch, "align", "offset")
    b.decision()
    e = b.entry
    assert e.phase == "align" and e.adjusted == 1
    np.testing.assert_allclose((e.goal-e.pos)[:, 0], [-.016, -.016])
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1
    event = json.loads(lines[0].removeprefix("WristPrior "))
    assert event["step"] == b.support.step
    assert event["applied"] == event["predicted"] == "align"
    assert event["counts"]["applied"] == event["counts"]["decisions"] == 1
    assert event["reason"] == "applied"


def test_lift_changes_actual_rise_only_for_centered_split(monkeypatch):
    b = pilot(monkeypatch, "lift", "center")
    b.decision()
    e = b.entry
    assert e.phase == "lift" and e.counts["lift"] == 1
    np.testing.assert_allclose(e.goal-e.pos, [[0, 0, .040], [0, 0, 0]], atol=1e-7)
    assert not b.support.tests


@pytest.mark.parametrize("opening", ["hidden", "offset"])
def test_confident_lift_cannot_bypass_geometry(monkeypatch, opening):
    b = pilot(monkeypatch, "lift", opening)
    b.decision()
    e = b.entry
    assert e.phase == "align" and e.counts["gated"] == 1 and e.counts["applied"] == 0


def test_recovery_only_after_repeated_corrections(monkeypatch):
    b = pilot(monkeypatch, "recover")
    b.decision()
    b.decision()
    assert b.entry.phase == "align" and b.entry.counts["gated"] == 2
    b.decision()
    assert b.entry.phase == "unload" and b.entry.counts["recover"] == 1
    b.until("open")
    assert b.entry.tries[0] == 1


def test_partial_support_shortens_follow_without_certifying_wrist(monkeypatch):
    b = pilot(monkeypatch, "preserve")
    b.until("align")
    b.support.depth.update = lambda obs, k: dict(b.current, left_probe_mm=None)
    assert b.step(probe=True) == "follow"
    assert b.entry.counts["preserve"] == 1
    assert np.linalg.norm(b.entry.goal[0]-b.entry.pos[0]) == pytest.approx(.75*.065)
    assert not b.support.tests and not b.support.pending


def test_low_confidence_identical_to_baseline(monkeypatch):
    b = pilot(monkeypatch, None)
    baseline = Bench()
    for _ in range(140):
        assert b.step() == baseline.step()
        for key in ("base_pose_world", "controller_target", "grasp_pose_base"):
            np.testing.assert_array_equal(b.obs[key], baseline.obs[key])
    assert b.entry.counts["low_confidence"] > 0 and b.entry.counts["applied"] == 0


def test_model_cannot_shortcut_probes_or_continuous_support(monkeypatch):
    b = pilot(monkeypatch, "lift", "center")
    b.until("align")
    b.until("test", left=True)
    for _ in range(8):
        b.step(left=True, move=False)
    assert not b.support.tests
    b.until("lower", left=True)
    b.until("align", left=True)
    b.until("verify", left=True, right=True)
    assert len(b.support.tests) == 2 and b.support.started is None
    for _ in range(15):
        assert b.step(left=True, right=True, sustained=False) == "verify"
    assert b.step(left=True, right=True, sustained=True) == "elbow"
    assert b.entry.counts["applied"] == 0
