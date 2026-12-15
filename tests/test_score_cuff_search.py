"""The new permission is scoped to verified wrist support."""
import numpy as np
import pytest

from participant.score_first import cuff_search, operator_host, operator_progress, wrist_branch, wrist_stream
from test_score_operator_progress import choice, observation, report, views


@pytest.fixture(params=wrist_stream.CUFF_VARIANTS)
def trial(monkeypatch, request):
    class Window:
        side = "right"
        sampled_hem = None

        def boundary(self, obs, step):
            return np.full((2, 5), np.nan)

        def __init__(self, ref):
            assert ref is anchor

        def observe(self, obs, step):
            self.step = step

        def report(self):
            return dict(side=self.side)
    monkeypatch.setattr(cuff_search, "CuffWindow", Window)
    anchor = observation()
    p = operator_progress.OperatorProgress()
    p.reference = anchor
    wrist_stream.configure_advance(p, request.param)
    d = p.dressing_factory()
    assert d.observe(anchor, 1)
    return d


def command(d, stage, step, *, hand_views=2, grips=(0, 0), **changes):
    cams = views()
    cams.update(right_hand=[0, 2][:hand_views], left_hand=[0, 1][:hand_views])
    obs = observation()
    assert d.observe(obs, step)
    result = report(**(dict(left_elbow="short", right_elbow="unknown") | changes))
    d.command(choice(stage, result, grip=grips), obs, step, cams)


def test_cue_allows_early_search_only_in_cuff_variants(trial):
    assert "cuff" in wrist_branch.VARIANTS
    sources = wrist_branch.source_hashes()
    assert {"cuff_window.py", "upper_entry.py", "offline_entry.py", "cuff_search.py"} <= sources.keys()
    for variant in ("alternate", "unload"):
        p = operator_progress.OperatorProgress()
        wrist_stream.configure_advance(p, variant)
        a = p.dressing_factory()
        assert "cuff_search" not in a.packet(views()) and "sleeve" not in a.allowed()
        assert "cuff_search" not in wrist_stream.briefing("advance", "left", variant)
    assert "cuff_search" in wrist_stream.briefing("advance", "left", "cuff")
    d = trial.packet(views())
    assert d["cuff_search"]["target"] == "right"
    assert set(d["allowed"]) == {"elbow", "review", "recover", "sleeve"}
    assert not d["release_options"] and not d["confirmed"]
    assert "sleeve" in operator_host.schema_for({"dressing": d})["properties"]["stage"]["enum"]
    with pytest.raises(ValueError, match="regrasp"):
        command(trial, "sleeve", 2, grips=(-1, 0), release="R0")


@pytest.mark.parametrize("side", ["left", "right"])
def test_require_own_two_views_and_repeat_without_later_permissions(trial, side):
    trial.window.side = side
    other = "left" if side == "right" else "right"
    both = dict(left_exit="through", right_exit="through")
    for step in (2, 3):
        command(trial, "sleeve", step, hand_views=1, **both)
    assert not any(k.endswith("_exit") for k in trial.pending)
    command(trial, "sleeve", 4, **both)
    assert side+"_exit" not in trial.confirmed
    trial.window.side = None
    command(trial, "review", 9, **both)
    assert side+"_exit" in trial.confirmed and other+"_exit" not in trial.confirmed
    assert set(trial.allowed()) == {"elbow", "review", "recover"}
    assert not trial.releases(views())
    command(trial, "review", 10)
    assert side+"_exit" not in trial.confirmed


def test_expired_cue_and_occlusion_cannot_force_motion_or_exit(trial):
    command(trial, "sleeve", 2, right_exit="through")
    trial.window.side = None
    command(trial, "review", 4, right_exit="unknown")
    command(trial, "review", 7, right_exit="through")
    assert "right_exit" not in trial.confirmed
    command(trial, "review", 43, right_exit="through")
    assert "right_exit" not in trial.confirmed and "right_exit" not in trial.pending
    with pytest.raises(ValueError, match="Unavailable"):
        command(trial, "sleeve", 44)
    obs = observation()
    obs["gripper_close_command"][0] = False
    assert not trial.observe(obs, 45)


@pytest.mark.parametrize("variant", wrist_stream.CUFF_VARIANTS)
def test_cuff_recheck_keeps_grips_and_requires_both_fresh_tests(variant):
    p = operator_progress.OperatorProgress()
    wrist_stream.configure_advance(p, variant)
    bad = choice("retain")
    bad["segments"] += choice("retain", grip=(0, -1))["segments"]
    with pytest.raises(ValueError, match="Opening"):
        p.command(bad, {})
    with pytest.raises(ValueError, match="retention"):
        p.command(choice("elbow", second_hand="unknown"), {"elbow_allowed": True})
    with pytest.raises(ValueError, match="retention"):
        p.command(choice("elbow"), {"elbow_allowed": True, "tests": {}})


def test_practice_strategies_share_evidence_and_keep_distinct_guidance():
    prompts = set()
    for variant in ("cuff-align", "cuff-release", "cuff-diagonal"):
        assert variant in wrist_branch.VARIANTS
        progress = operator_progress.OperatorProgress()
        wrist_stream.configure_advance(progress, variant)
        d = progress.dressing_factory()
        assert isinstance(d, cuff_search.ResponseDressing)
        assert d.packet(views())["cuff_search"]["response"]["strategy"] == variant
        assert set(d.allowed()) == {"review", "recover", "elbow"}
        assert "cuff_search" not in wrist_stream.briefing("recheck", "right", variant)
        text = wrist_stream.briefing("advance", "right", variant)
        assert cuff_search.response_brief(variant) in text and "last_probe" in text
        prompts.add(text)
    assert len(prompts) == 3
    with pytest.raises(ValueError, match="Unknown cuff"):
        cuff_search.response_brief("unknown")
