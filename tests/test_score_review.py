"""Run the real blind packet and review checks with a mocked CPU-only reviewer."""

import json
from unittest.mock import MagicMock

from PIL import Image
import pytest

from participant.collection import codex_actor
from participant.score_first import review as r


@pytest.fixture
def pilot(tmp_path, monkeypatch):
    def make(seed=42, guide=True):
        run = tmp_path / f"dev{seed}_abc"
        frames = run / "result/frames"
        frames.mkdir(parents=True)
        for i in range(0, 1201, 100):
            Image.new("RGB", (8, 8), (0, i // 10, 1)).save(frames / f"{i:04d}.jpg")
        launch = dict(seed=seed, run=run.name, purpose="development", cp3=r.pilot.CP3, steps=1200)
        r.score.write(run / "launch.json", launch)
        (run / "sim.log").write_text("Transfer step=900 phase=guide" if guide else "Transfer step=601 phase=carry")
        q = dict(valid=True, result_sha256="result-digest", independent_review="missing")
        r.score.write(run / "quantitative.json", q)
        monkeypatch.setattr(r.pilot, "analyze", lambda _: q)
        actor = MagicMock()
        invoke = actor.return_value.__enter__.return_value.invoke
        invoke.return_value = dict(model="gpt-6.3-astra", effort="ultra", cli_version="codex-cli 0.177.4",
                                   cli_usage_model="gpt-6.3-astra", response_model=None,
                                   wall_s=1, usage={}, prompt_sha256="prompt",
                                   decision=dict(verdict="occluded", timestamps_s=[5, 60], observation="가림"))
        monkeypatch.setattr(codex_actor, "Actor", actor)
        return run, invoke
    return make


@pytest.mark.parametrize("seed,guide", [(42, False), (18207, True), (26385, True)])
def test_blind_and_reuse(pilot, seed, guide):
    run, invoke = pilot(seed, guide)
    record = r.review(run)
    assert record["stage"] == (5 if guide else 2)
    assert record["decision"]["verdict"] == "occluded"
    assert record["result_sha256"] == "result-digest"
    assert record == r.read(run / "independent.json") == r.review(run)
    assert (run / "independent.json").stat().st_mode & 0o077 == 0
    invoke.assert_called_once()
    prompt, images, _ = invoke.call_args.args
    assert run.name not in prompt and "result-digest" not in prompt
    assert len(images) == 13 and all(p.name == f"frame-{i:02d}.png" for i, p in enumerate(images))


@pytest.mark.parametrize("change", ["source", "mapping", "receipt", "measurements", "launch", "judge"])
def test_stale_rejected_without_rejudging(pilot, change):
    run, invoke = pilot()
    r.review(run)
    packet = run / "independent-review"
    if change == "source":
        Image.new("RGB", (8, 8), "red").save(run / "result/frames/0100.jpg")
    elif change == "mapping":
        path = packet / "private-key.json"
        member, = r.read(path)
        path.write_text(json.dumps([{**member, "seed": 26385}]))
    elif change == "launch":
        path = run / "launch.json"
        path.write_text(json.dumps({**r.read(path), "files": {"policy.py": "other"}}))
    elif change == "judge":
        next((packet / "packets").glob("*/review.json")).unlink()
    else:
        (run / ("independent.json" if change == "receipt" else "quantitative.json")).write_text("{}")
    with pytest.raises(ValueError):
        r.review(run)
    invoke.assert_called_once()


def test_resume_after_timeout(pilot):
    run, invoke = pilot()
    invoke.side_effect = TimeoutError
    with pytest.raises(TimeoutError):
        r.review(run)
    assert not (run / "independent.json").exists()
    invoke.side_effect = None
    assert r.review(run)["stage"] == 5
    assert invoke.call_count == 2


def test_completed_legacy_receipt_is_read_only(pilot):
    run, invoke = pilot()
    r.review(run)
    receipt = run / "independent.json"
    case = next((run / "independent-review/packets").glob("*/review.json"))
    for path in (receipt, case):
        record = r.read(path)
        record.update(model="gpt-6.2-sol", cli_version="codex-cli 0.166.0")
        del record["cli_usage_model"], record["response_model"]
        path.write_text(json.dumps(record))
    assert r.review(run)["model"] == "gpt-6.2-sol"
    receipt.unlink()
    with pytest.raises(ValueError, match="Unexpected review model"):
        r.review(run)
    invoke.assert_called_once()


@pytest.mark.parametrize("change", [
    {"model": "gpt-6.2-sol"}, {"effort": "medium"}, {"cli_usage_model": "gpt-6.2-astra"},
    {"response_model": "other"}, {"cli_version": "codex-cli 0.166.0"},
])
def test_new_review_requires_verified_astra63(pilot, change):
    run, invoke = pilot()
    invoke.return_value.update(change)
    with pytest.raises(ValueError, match="Unexpected review model"):
        r.review(run)
    assert not (run / "independent.json").exists()
