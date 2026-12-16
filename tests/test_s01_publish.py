"""Synthetic CPU-only publication checks for S01. No simulator or private data."""
from datetime import datetime, timedelta
import json
from pathlib import Path
import shutil
import subprocess
import tarfile

import numpy as np
from PIL import Image, ImageFont
import pytest

from participant.score_first import check_zip, offline_trial, pilot, publish, s01_publish as export
from participant.score_first import s01_trial, submission_package, wrist_mlp
from participant.score_first.check_zip import digest, read
from participant.table_pickup_pilot.eval_isaac import rgbd_file


def release(tmp_path, monkeypatch, seed):
    weights, candidate = tmp_path/"mlp.npz", tmp_path/"s01.zip"
    wrist_mlp.WristMLP(np.zeros((wrist_mlp.INPUTS, wrist_mlp.HIDDEN)), np.zeros(wrist_mlp.HIDDEN),
                       np.zeros((wrist_mlp.HIDDEN, 4)), np.zeros(4)).save(weights)
    submission_package.build(candidate, weights)
    source, code = tmp_path/"source.tar", "a"*40
    paths = (*submission_package.sources(), Path(s01_trial.__file__), Path(offline_trial.__file__),
             offline_trial.RUNNER)
    with tarfile.open(source, "w", format=tarfile.PAX_FORMAT, pax_headers={"comment": code}) as tar:
        for path in paths:
            tar.add(path, arcname=str(path.relative_to(publish.ROOT)))
    root, peer = tmp_path/"one", tmp_path/"two"
    for tree in (root, peer):
        (tree/"output").mkdir(parents=True)
    monkeypatch.setattr(check_zip, "capture", lambda *args: "synthetic-image")
    monkeypatch.setattr(publish, "FONT", Path(ImageFont.truetype("DejaVuSans.ttf", 16).path))
    n = s01_trial.STEPS[seed]
    run, _ = offline_trial.reserve(root, peer, candidate, seed, steps=n, s01=(weights, code))
    launch = read(run/"launch.json")
    result = run/"result"
    episode = result/"episodes"/"synthetic"
    episode.mkdir(parents=True)
    metadata = dict(source_commit=check_zip.CP3, seed=seed, prefix_steps=0, stage_instruction=None,
                    policy_sha256=launch["files"]["policy.py"])
    write = offline_trial.write
    items = dict(pickup=dict(points=5., achieved_at_episode_s=14.9), first_sleeve=dict(points=0.))
    write(episode/"result.json", dict(valid=True, metadata=metadata, reason=f"fixed_{n}_action_horizon",
          result=dict(raw_points=5., final_score=0., success=False, score_items=items, private="excluded")))
    with (episode/"samples.jsonl").open("w") as stream:
        for i in range(n+1):
            print(json.dumps(dict(time_s=i/20, gripper_holding=[False]*2, gripper_lifted=[False]*2,
                                  pickup_diagnostics=[dict(attached=False)]*2)), file=stream)
    np.savez(result/"actions.npz", actions=np.zeros((n, 2, 9), np.float32), inference_s=np.zeros(n))
    with rgbd_file(result/"rgbd.hdf5", n) as trace:
        trace.attrs.update(complete=True, n_obs=n+1, n_actions=n)
        trace["simulation_time_s"][:] = np.arange(n+1)/20
    frames = result/"frames"
    frames.mkdir()
    Image.new("RGB", (1280, 256), "#125682").save(frames/"0000.jpg")
    for i in range(4, n+1, 4):
        (frames/f"{i:04d}.jpg").hardlink_to(frames/"0000.jpg")
    start = datetime.fromisoformat(launch["started_kst"])
    resources = dict(wall_s=500., finished_kst=(start+timedelta(seconds=500)).isoformat())
    write(run/"resources.json", resources)
    write(result/"timing.json", dict(actions=n, seed=seed, prefix_steps=0, stage_instruction=None,
                                    inference_s=0., policy_load_s=.1, loop_wall_s=490.))
    write(run/"quantitative.json", pilot.analyze(run))
    (run/"sim.log").write_text('WristStage {"stage":"left","step":1500}\n'
                               'WristStage {"stage":"wrists","step":1800,"hold_intervals":10}\n'
                               'WristStage {"stage":"elbows","step":2100}\n' if n == 3000 else "")
    write(run/"trial.json", dict(complete=True, steps=n, sim_s=n/20, inference_s=dict(n=n), inference_total_s=0.,
                                sim_plus_inference_s=n/20, policy_load_s=.1, loop_wall_s=490.,
                                **resources, **s01_trial.evidence(run)))
    return dict(run=run, revision=code, source_archive=source, candidate=candidate, checkpoint=weights)


def gallery(tmp_path):
    dest = tmp_path/"gallery"
    (dest/"media").mkdir(parents=True)
    offline_trial.write(dest/"policy.json", {"runs": [{"id": "offline-12-18207"}]})
    return dest


def test_cli_renders_and_stages_public_allowlist_only(tmp_path, monkeypatch):
    args = release(tmp_path, monkeypatch, 42)
    dest = gallery(tmp_path)
    run = args["run"]
    cli = [str(run), "--revision", args["revision"], "--source-archive", str(args["source_archive"]),
           "--checkpoint", str(args["checkpoint"]), "--zip", str(args["candidate"])]
    export.main(["prepare", *cli])
    row = read(run/"publication/row.json")
    assert row["pickup_points"] == row["raw_points"] == 5 and row["first_sleeve_points"] == 0
    assert row["pickup_s"] == 14.9 and row["wall_s"] == 500 and not row["controller_stages_s"]
    assert row["sim_s"] == 30 and row["final_score"] == 0 and not row["success"]
    assert not list((dest/"media").iterdir())
    export.main(["stage", *cli, "--gallery", str(dest)])
    entry = export.stage(gallery=dest, **args)
    assert set(entry) == {"id", "seed", "sim_s", "video", "finished_kst", "video_sha256", "poster_sha256"}
    assert read(dest/"policy.json") == {"runs": [{"id": "offline-12-18207"}, entry]}
    assert entry["id"] == "s01-42" and entry["video"] == "media/s01-42.mp4"
    assert digest(dest/entry["video"]) == row["video_sha256"]
    assert digest(dest/"media/s01-42-poster.jpg") == row["poster_sha256"]
    (dest/entry["video"]).write_bytes(b"changed")
    with pytest.raises(ValueError, match="Conflicting"):
        export.stage(gallery=dest, **args)


def test_long_run_keeps_controller_stages_separate_from_score(tmp_path, monkeypatch):
    args = release(tmp_path, monkeypatch, 18207)
    row, _, _ = export.prepare(**args)
    assert row["id"] == "s01-18207" and row["sim_s"] == 150
    assert row["controller_stages_s"] == dict(left=75, wrists=90, elbows=105)
    assert row["first_sleeve_points"] == 0 and row["raw_points"] == 5
    (args["run"]/"result/frames/3000.jpg").write_bytes(b"changed")
    with pytest.raises(ValueError, match="Changed publication"):
        export.prepare(**args)


def test_inconsistent_evidence_does_not_stage(tmp_path, monkeypatch):
    args = release(tmp_path, monkeypatch, 26385)
    dest = gallery(tmp_path)
    with pytest.raises(ValueError, match="revision"):
        export.stage(gallery=dest, **{**args, "revision": "b"*40})
    (args["run"]/"sim.log").write_bytes(b"stale")
    with pytest.raises(ValueError, match="Changed S01"):
        export.stage(gallery=dest, **args)
    assert not (args["run"]/"publication").exists() and not list((dest/"media").iterdir())


@pytest.mark.skipif(not shutil.which("node"), reason="Gallery JavaScript test needs Node")
def test_gallery_only_accepts_matching_s01_development_videos():
    html = (publish.ROOT/publish.GALLERY/"policy.html").read_text()
    labels = html[html.index("const practice ="):html.index("const speed =")]
    reader = html[html.index("async function read("):html.index("async function refresh(")]
    script = """
const runs = [42,26385,18207].map(seed => ({
  seed,id:'s01-'+seed,sim_s:seed===18207?150:30,video:'media/s01-'+seed+'.mp4'
}));
runs.push(...[{preview:true},{seed:18207},{sim_s:150},{video:'media/other.mp4'},
              {seed:80131,id:'s01-80131',video:'media/s01-80131.mp4'}].map(x => ({...runs[0], ...x})));
const fetch = async () => ({ok:true,json:async () => ({runs})});
read('policy.json').then(rows => console.log(JSON.stringify(rows.map(title))));
"""
    result = subprocess.check_output(["node", "-e", labels+reader+script])
    assert json.loads(result) == ["S01 · 배치 42", "S01 · 배치 26385", "S01 · 배치 18207"]
