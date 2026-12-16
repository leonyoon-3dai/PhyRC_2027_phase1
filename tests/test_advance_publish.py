"""Local synthetic CP3 evidence and an isolated practice gallery."""
import json
from pathlib import Path
import tarfile

from PIL import ImageFont
import pytest

from participant.score_first import advance_publish as export, advance_trial, publish
from participant.score_first.check_zip import digest
from test_advance_trial import CODE, closed, reserve, setup
from test_continuous_trial import continuous


def evidence(s, tmp_path, monkeypatch, accepted, *, start=None):
    run = reserve(s) if start is None else reserve(s, *start)
    closed(run, tmp_path, monkeypatch, accepted=accepted, elbows=accepted)
    source = tmp_path / "source.tar"
    with tarfile.open(source, "w", pax_headers={"comment": CODE}) as out:
        for path in advance_trial.sources():
            out.add(path, arcname=path.relative_to(advance_trial.HERE.parents[1]))
    return dict(run=run, revision=CODE, source_archive=source, candidate=s.archive, checkpoint=s.weights)


def test_verified_practice_gallery_excludes_diagnostic_and_preserves_other_lane(setup, tmp_path, monkeypatch):
    monkeypatch.setattr(publish, "FONT", Path(ImageFont.truetype("DejaVuSans.ttf", 16).path))
    args = evidence(setup, tmp_path, monkeypatch, True)
    run = args["run"]
    row, movie, poster = export.prepare(**args)
    assert row["id"] == run.name and row["sim_s"] == 60 and row["release"] == "R87"
    assert row["verified"] and not row["scored"] and row["raw_points"] is None
    assert row["first_sleeve_points"] is row["valid"] is row["success"] is None
    assert row["source"] == "r82" and row["kind"] == "wrists"
    assert row["score_sha256"] == digest(run / "sleeve-score.json")
    gallery = tmp_path / "gallery"
    (gallery / "media").mkdir(parents=True)
    prior = {"id": "s03-18207", "video": "media/s03-18207.mp4"}
    index = gallery / "policy.json"
    index.write_text(json.dumps({"runs": [prior]}))
    item = export.stage(gallery=gallery, **args)
    assert set(item) == {"id", "video", "seed", "sim_s", "finished_kst", "scored", "video_sha256", "poster_sha256"}
    assert not item["scored"] and item["video"] == f"media/{run.name}.mp4"
    assert digest(gallery / item["video"]) == digest(movie)
    assert digest(gallery / "media" / poster.name) == digest(poster)
    assert export.stage(gallery=gallery, **args) == item
    assert json.loads(index.read_bytes())["runs"] == [prior, item]
    (gallery / item["video"]).write_bytes(b"other")
    with pytest.raises(ValueError, match="Conflicting"):
        export.stage(gallery=gallery, **args)
    (run / "result/frames/0000.jpg").write_bytes(b"other")
    with pytest.raises(ValueError):
        export.prepare(**args)


def test_rejected_reset_stays_verifiable_without_a_video(setup, tmp_path, monkeypatch):
    args = evidence(setup, tmp_path, monkeypatch, False)
    proof = export.verify(**args)
    assert proof["status"] == "rejected" and not proof["diagnostic"]["valid"]
    with pytest.raises(ValueError, match="no video"):
        export.prepare(**args)
    assert not (args["run"] / "publication").exists()
    with pytest.raises(ValueError, match="revision"):
        export.verify(**dict(args, revision="7"*40))
    (args["run"] / "sleeve-score.json").write_text("{}")
    with pytest.raises(ValueError, match="diagnosis"):
        export.verify(**args)


@pytest.mark.parametrize("accepted", [False, True])
def test_left_start_uses_r70_caption_and_never_publishes_local_score(continuous, tmp_path, monkeypatch, accepted):
    monkeypatch.setattr(publish, "FONT", Path(ImageFont.truetype("DejaVuSans.ttf", 16).path))
    args = evidence(continuous, tmp_path, monkeypatch, accepted, start=("r70", 88, "advance-26"))
    proof = export.verify(**args)
    assert proof["source"] == "r70" and not proof["diagnostic"]["leaderboard_eligible"]
    assert proof["diagnostic"]["valid"] is accepted
    if not accepted:
        with pytest.raises(ValueError, match="no video"):
            export.prepare(**args)
        assert not (args["run"] / "publication").exists()
        return
    row, _, _ = export.prepare(**args)
    assert row["title"] == "R88 · R70 21초 왼손 지지 · 왼쪽 소매 연습"
    assert row["kind"] == "left" and row["parent_step"] == 420 and row["steps"] == 1200
    assert row["sim_s"] == 60 and row["parent"] == "dev18207_56ad4fbf4e27"
    gallery = tmp_path / "gallery"
    (gallery / "media").mkdir(parents=True)
    (gallery / "policy.json").write_text('{"runs":[]}')
    item = export.stage(gallery=gallery, **args)
    assert set(item) == set(export.PUBLIC) and item["id"] == row["id"]
    assert not item["scored"] and item["seed"] == 18207 and item["sim_s"] == 60
    assert not {"diagnostic", "score_sha256", "raw_points", "first_sleeve_points"} & item.keys()
