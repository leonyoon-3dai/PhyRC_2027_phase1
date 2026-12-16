"""S03–S16 public media and private verification, using only synthetic CP3 evidence."""
import json
from pathlib import Path
import shutil
import subprocess
import tarfile

import pytest
from PIL import Image, ImageFont

from participant.score_first import offline_trial, publish, candidate_publish as export, candidate_trial
from participant.score_first.check_zip import digest, read
from test_offline_trial import setup
from test_candidate_trial import CODE, bundle, reserve, synthetic_result


@pytest.fixture
def verified(tmp_path, monkeypatch, bundle):
    root, _, candidate, weights = bundle
    run, _ = reserve(bundle, release="S16")
    launch = read(run / "launch.json")
    synthetic_result(root, run, launch["command"], launch["image"])
    # Use the same launch, score samples and tick sequence as the verifier tests.
    # Give the offline camera montage actual RGB strips, including the last frame.
    frames = run / "result/frames"
    Image.new("RGB", (1280, 256), "#125682").save(frames / "0000.jpg")
    for i in range(4, 3001, 4):
        frame = frames / f"{i:04d}.jpg"
        frame.unlink()
        frame.hardlink_to(frames / "0000.jpg")
    monkeypatch.setattr(publish, "FONT", Path(ImageFont.truetype("DejaVuSans.ttf", 16).path))
    (run / "sim.log").write_text('WristStage {"stage":"left","step":1400,"hold_intervals":10}\n'
                                 'WristStage {"stage":"wrists","step":1800,"hold_intervals":10}\n'
                                 'WristStage {"stage":"elbows","step":2300}\n')
    offline_trial.write(run / "trial.json", candidate_trial._summary(run, launch))
    archive = tmp_path / "source.tar"
    with tarfile.open(archive, "w", format=tarfile.PAX_FORMAT, pax_headers={"comment": CODE}) as tar:
        for path in candidate_trial.sources():
            tar.add(path, arcname=str(path.relative_to(publish.ROOT)))
    return dict(run=run, candidate=candidate, checkpoint=weights, source_archive=archive, revision=CODE)


def test_complete_candidate_publication(tmp_path, verified):
    args = verified
    run = args["run"]
    gallery = tmp_path / "gallery"
    (gallery / "media").mkdir(parents=True)
    prior = {"id": "s01-18207", "seed": 18207, "video": "media/s01-18207.mp4"}
    offline_trial.write(gallery / "policy.json", {"runs": [prior]})
    cli = [str(run), "--revision", CODE, "--source-archive", str(args["source_archive"]),
           "--checkpoint", str(args["checkpoint"]), "--zip", str(args["candidate"])]
    export.main(["prepare", *cli])
    row = read(run / "publication/row.json")
    assert row["id"] == "s16-18207" and row["sim_s"] == 150
    assert row["release"] == "S16" and row["variant"] == "advance-07"
    assert row["controller_stages_s"] == dict(left=70., wrists=90., elbows=115.)
    result = read(run / "quantitative.json")
    assert row["raw_points"] == result["raw_points"] == 10 and row["final_score"] == result["final_score"]
    assert row["first_sleeve_points"] == result["score_items"]["first_sleeve"]["points"] == 5
    assert not list((gallery / "media").iterdir())
    export.main(["stage", *cli, "--gallery", str(gallery)])
    public = export.stage(gallery=gallery, **args)
    assert read(gallery / "policy.json")["runs"] == [prior, public]
    assert set(public) == {"id", "seed", "sim_s", "video", "video_sha256", "poster_sha256", "finished_kst"}
    assert public["video"] == "media/s16-18207.mp4"
    assert digest(gallery / public["video"]) == row["video_sha256"]
    assert digest(gallery / "media/s16-18207-poster.jpg") == row["poster_sha256"]
    (gallery / public["video"]).write_bytes(b"altered")
    with pytest.raises(ValueError, match="Conflicting"):
        export.stage(gallery=gallery, **args)
    (run / "result/frames/3000.jpg").unlink()
    with pytest.raises(ValueError):
        export.prepare(**args)


def test_reject_other_runs_and_changed_score(verified):
    run = verified["run"]
    launch = run / "launch.json"
    original = launch.read_bytes()
    for field, value in (("release", "S02"), ("version", "offline"), ("variant", "advance-01"),
                         ("seed", 42), ("steps", 600), ("run", "dev18207_bad")):
        launch.write_text(json.dumps({**json.loads(original), field: value}))
        with pytest.raises(ValueError):
            export.prepare(**verified)
    launch.write_bytes(original)
    with pytest.raises(ValueError, match="revision"):
        export.prepare(**{**verified, "revision": "f"*40})
    episode, = (run / "result/episodes").iterdir()
    with (episode / "samples.jsonl").open("ab") as stream:
        stream.write(b"{}\n")
    with pytest.raises(ValueError):
        export.prepare(**verified)
    assert not (run / "publication").exists()


@pytest.mark.skipif(not shutil.which("node"), reason="Gallery JavaScript test needs Node")
def test_gallery_allows_only_full_candidate_runs_with_matching_media():
    html = (publish.ROOT / publish.GALLERY / "policy.html").read_text()
    labels = html[html.index("const practice ="):html.index("const speed =")]
    reader = html[html.index("async function read("):html.index("async function refresh(")]
    script = """
const item = (id, seed=18207) => ({seed,id,sim_s:150,video:'media/'+id+'.mp4'});
const runs = Array.from({length:17},(_,i) => item('s'+String(i+1).padStart(2,'0')+'-18207'));
runs.push(item('s03-42',42),item('s13-26385',26385),item('s3-18207'),item('s00-18207'));
runs.push(...[{seed:42},{sim_s:60},{preview:true},{video:'media/s01-18207.mp4'}]
             .map(r => ({...item('s03-18207'),...r})));
const fetch = async () => ({ok:true,json:async () => ({runs})});
read('policy.json').then(rows => console.log(JSON.stringify(rows.map(title))));
"""
    assert json.loads(subprocess.check_output(["node", "-e", labels+reader+script])) == [
        f"S{i:02d} · 배치 18207" for i in range(1, 17)]
