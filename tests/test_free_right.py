"""Right-side guidance and the existing public observation gates."""
from hashlib import sha256

import pytest

from participant.score_first import free_sleeve, wrist_stream
from test_score_free_sleeve import Run


def test_only_right_advance_gets_the_diagonal_strategy():
    # The left operator and both preparation prompts stay byte-for-byte fixed.
    for stage, side, prior in (
        ("advance", "left", "5d2b7d7796a9b0b30aedd7eb354e82ef1c6ed7fe0a63c198f5031ebee6506916"),
        ("recheck", "left", "19b1e9209e80bc11f8f30d154486a3c7e0f75ea7ab6c17997eeacb5caa92628c"),
        ("recheck", "right", "b8d34e18ab99f153c2331d1f8adf7d26a76e8ba358a4f5ebb71a4b3e72b36b0a"),
    ):
        text = wrist_stream.briefing(stage, side, "free-" + side)
        assert sha256(text.encode()).hexdigest() == prior
    right = wrist_stream.briefing("advance", "right", "free-right")
    assert right.endswith(free_sleeve.briefing("free-right"))
    text = " ".join(right.split())
    for instruction in ("R1 first anchors the outer upper edge", "inner lower lip for R0",
                        "hold R1 still", "5–8 mm R0 stroke", "R0 catch up along the forearm",
                        "moving one jaw at a time", "rim disappears, stop pulling immediately",
                        "jump to a different blue patch is not progress", "reopen R0 alone"):
        assert instruction in text
    for restricted in ("score", "seed", "audit", "reward", "replay"):
        assert restricted not in text.lower()


def test_right_fold_recovery_keeps_verified_r1_and_requires_fresh_r0(monkeypatch):
    run = Run(monkeypatch, side="right")
    run.thread()
    # No arbitrary release just because recovery is listed during threading.
    with pytest.raises(ValueError):
        run.cmd("recover", (-1, 0))
    run.cmd("sleeve", move=.1)
    run.g["offset_mm"][0][2] -= 6
    run.g["pinch_views"][0] = [1]
    packet = run.tick("reassess")
    assert "sleeve" not in packet["allowed"] and packet["exit_reports"] == 0
    with pytest.raises(ValueError):
        run.cmd("recover", (-1, 0), move=.1)
    run.cmd("recover", (-1, 0))
    run.obs["gripper_close_command"][0] = False
    assert run.tick("recover")["grasped"] == [False, True]
    run.cmd("review")
    run.obs["fingertip_origin_distance"][0] = .095
    assert run.tick("choose_second")["close_jaw"] == "R0"
    run.close(0)
    assert not run.tick("verify_second")["purchase_visible"]
    run.cmd("review", check="HOLD-R0")
    run.g["pinch_views"][0] = [1, 3]
    assert run.tick("verify_second")["purchase_visible"]
    run.cmd("review", check="HOLD-R0", views=[1, 3])
    packet = run.tick("thread")
    assert all(packet["grasped"]) and not packet["exit_confirmed"]
