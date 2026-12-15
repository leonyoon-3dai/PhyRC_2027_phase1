"""Exercise the private-to-public boundary with synthetic CPU evidence only."""
import json
from pathlib import Path
import tarfile
from unittest.mock import Mock
from zipfile import ZipFile

import numpy as np
from PIL import Image, ImageFont
import pytest

from participant.score_first import check_zip, offline_package, offline_publish, offline_trial, pilot, publish
from participant.score_first.check_zip import digest, read
from participant.table_pickup_pilot.eval_isaac import rgbd_file


def put(path, **data):
    path.write_text(json.dumps(data))


def make_release(tmp_path, version):
    source, revision = tmp_path / "source.tar", "b" * 40
    folder = offline_package.SOURCE
    advised = version == "offline-02"
    extras = ("advised_entry", "advised_package", "wrist_mlp") if advised else ()
    with tarfile.open(source, "w", format=tarfile.PAX_FORMAT, pax_headers={"comment": revision}) as tar:
        for name in (*offline_package.MODULES, "offline_trial", "offline_package", *extras):
            tar.add(folder / f"{name}.py", arcname=f"participant/score_first/{name}.py")
        tar.add(offline_trial.RUNNER, arcname="participant/table_pickup_pilot/eval_isaac.py")
    candidate = tmp_path / "candidate.zip"
    checkpoint = None
    if advised:
        from participant.score_first import advised_package, wrist_mlp
        checkpoint = tmp_path / "model.npz"
        wrist_mlp.WristMLP(np.zeros((wrist_mlp.INPUTS, wrist_mlp.HIDDEN)), np.zeros(wrist_mlp.HIDDEN),
                           np.zeros((wrist_mlp.HIDDEN, 4)), np.zeros(4)).save(checkpoint)
        advised_package.build(candidate, checkpoint)
    else:
        offline_package.build(candidate)
    with ZipFile(candidate) as z:
        bundle = tmp_path / "bundle"
        z.extractall(bundle)
        files = {k: digest(bundle / k) for k in z.namelist()}
    name, command = pilot.runner_args(18207, 3000)
    run = tmp_path / name
    run.mkdir()
    put(run / "launch.json", version="offline", purpose="development", run=name, seed=18207, steps=3000,
        command=command + ["--record-rgbd"], image=check_zip.BASE, cp3=check_zip.CP3, files=files,
        runner_sha256=digest(offline_trial.RUNNER), launcher_sha256=digest(Path(offline_trial.__file__)),
        zip_sha256=digest(candidate))
    resource = dict(wall_s=500, finished_kst="2026-12-15T15:20:01+09:00", gpu_peak_mib=12000)
    put(run / "resources.json", **resource)
    put(run / "trial.json", complete=True, steps=3000, sim_s=150., inference_s=dict(n=3000),
        inference_total_s=0., sim_plus_inference_s=150., **resource)
    return dict(run=run, revision=revision, source_archive=source, candidate=candidate,
                version=version, checkpoint=checkpoint)


@pytest.fixture
def release(tmp_path):
    return make_release(tmp_path, "offline-01")


@pytest.fixture
def advised(tmp_path):
    return make_release(tmp_path, "offline-02")


def evidence(run):
    # Sparse HDF5 allocation exercises the real shape, timing and synchronization
    # checks without requiring any simulator or private episode data.
    n = 3000
    result = run / "result"
    episode = result / "episodes/synthetic"
    episode.mkdir(parents=True)
    metadata = dict(source_commit=check_zip.CP3, seed=18207, prefix_steps=0, stage_instruction=None,
                    policy_sha256=read(run / "launch.json")["files"]["policy.py"])
    put(episode / "result.json", valid=True, metadata=metadata,
        result=dict(raw_points=0.0, success=False, score_items=dict(first_sleeve=dict(points=0.0)),
                    private="excluded"))
    with (episode / "samples.jsonl").open("w") as stream:
        for i in range(n + 1):
            print(json.dumps(dict(time_s=i / 20, gripper_holding=[False] * 2, gripper_lifted=[False] * 2,
                                  pickup_diagnostics=[dict(attached=False)] * 2)), file=stream)
    np.savez(result / "actions.npz", actions=np.zeros((n, 2, 9), np.float32), inference_s=np.zeros(n))
    with rgbd_file(result / "rgbd.hdf5", n) as trace:
        trace.attrs.update(complete=True, n_obs=n + 1, n_actions=n)
        trace["simulation_time_s"][:] = np.arange(n + 1) / 20
    frames = result / "frames"
    frames.mkdir()
    Image.new("RGB", (1280, 256), "#25637a").save(frames / "0000.jpg")
    for i in range(4, n + 1, 4):
        (frames / f"{i:04d}.jpg").hardlink_to(frames / "0000.jpg")
    put(run / "quantitative.json", **pilot.analyze(run))


def test_verified_751_frames_and_public_fields_only(release, monkeypatch):
    run = release["run"]
    evidence(run)
    monkeypatch.setattr(publish, "FONT", Path(ImageFont.truetype("DejaVuSans.ttf", 16).path))
    monkeypatch.setattr(offline_package, "SOURCE", run / "not-the-release")
    row, video, poster = offline_publish.prepare(**release)
    assert row == read(run / "publication/row.json")
    assert row["id"] == "offline-01-18207" and row["code"] == release["revision"]
    assert not any(k.startswith("mlp_") for k in row)
    assert row["sim_s"] == 150 and row["valid"] and row["success"] is False
    assert row["first_sleeve_points"] == row["raw_points"] == 0
    assert video == run / "publication/media/offline-01-18207.mp4"
    assert poster.name == "offline-01-18207-poster.jpg"
    assert digest(video) == row["video_sha256"] and digest(poster) == row["poster_sha256"]
    assert not {"private", "command", "files", "inference_s", "gpu_peak_mib"} & row.keys()
    assert set((run / "publication").rglob("*")) == {video, poster, video.parent, run / "publication/row.json"}
    monkeypatch.setattr(publish, "render", Mock(side_effect=AssertionError("No second render")))
    assert offline_publish.prepare(**release) == (row, video, poster)
    put(run / "publication/row.json", **dict(row, success=True))
    with pytest.raises(ValueError, match="Changed publication"):
        offline_publish.prepare(**release)
    (run / "result/frames/3000.jpg").unlink()
    with pytest.raises(ValueError, match="Incomplete"):
        offline_publish.prepare(**release)


@pytest.mark.parametrize("change", ["revision", "runner_sha256", "launcher_sha256", "files", "zip_sha256",
                                    "candidate", "command", "purpose", "steps", "version", "complete", "score"])
def test_no_staging_when_evidence_changes(release, change, monkeypatch):
    run = release["run"]
    launch = read(run / "launch.json")
    if change == "revision":
        release["revision"] = "a" * 40
    elif change == "candidate":
        with ZipFile(release["candidate"], "a") as z:
            z.comment = b"repack"
    elif change == "command":
        launch["command"].extend(["--prefix", "old.npy"])
    elif change == "files":
        launch["files"]["wrist_control/offline_policy.py"] = "0" * 64
    elif change == "complete":
        put(run / "trial.json", complete=False)
    elif change == "score":
        put(run / "quantitative.json", valid=True, raw_points=50)
        monkeypatch.setattr(pilot, "analyze", lambda run: dict(valid=True, raw_points=0))
    elif change == "version":
        release["version"] = "v9-01"
    else:
        launch[change] = "wrong"
    put(run / "launch.json", **launch)
    with pytest.raises(ValueError):
        offline_publish.prepare(**release)
    assert not (run / "publication").exists()


def test_failed_encoder_leaves_no_partial_publication(release, monkeypatch):
    monkeypatch.setattr(offline_publish, "check_run", lambda *args: (
        dict(raw_points=0, success=False, result_sha256="a" * 64, score_items=dict(first_sleeve=dict(points=0))),
        "2026-12-15T15:20:01+09:00"))
    monkeypatch.setattr(publish, "render", Mock(side_effect=RuntimeError("encoding failed")))
    with pytest.raises(RuntimeError, match="encoding failed"):
        offline_publish.prepare(**release)
    assert not (release["run"] / "publication").exists()


def prior(step, reason):
    selected = "lift" if reason == "applied" else None
    return "WristPrior " + json.dumps(dict(step=step, hand="left", reason=reason, applied=selected,
                                         predicted="lift" if reason != "no_history" else None,
                                         allowed=["lift"] if selected else [])) + "\n"


@pytest.mark.parametrize("reasons, expected", [
    ([], (0, 0, 0)),
    (["no_history", "gated", "low_confidence"], (3, 2, 0)),
    (["no_history", "applied", "gated", "low_confidence", "applied"], (5, 4, 2)),
])
def test_advised_publication_counts_even_when_no_advice_applies(advised, monkeypatch, reasons, expected):
    run = advised["run"]
    evidence(run)
    events = "".join(prior(i + 700, reason) for i, reason in enumerate(reasons))
    (run / "sim.log").write_text("private log\n" + events + "PILOT-COMPLETE {}\n")
    monkeypatch.setattr(offline_package, "SOURCE", run / "not-the-release")

    def render(frames, video, poster, row, count, *, duration_s):
        assert count == 751 and duration_s == 150
        video.write_bytes(b"video")
        poster.write_bytes(b"poster")

    monkeypatch.setattr(publish, "render", render)
    monkeypatch.setattr(publish, "verify", lambda video, poster, count: dict(
        video_sha256=digest(video), poster_sha256=digest(poster)))
    row, movie, poster = offline_publish.prepare(**advised)
    assert row["id"] == "offline-02-18207" and "MLP" in row["title"]
    assert movie.name == "offline-02-18207.mp4" and poster.name == "offline-02-18207-poster.jpg"
    assert row["valid"] is True and row["success"] is False
    assert (row["mlp_decisions"], row["mlp_inferences"], row["mlp_applied"]) == expected
    raw = (run / "publication/row.json").read_text()
    assert not any(key in raw for key in ("checkpoint", "model.npz", "private log", "WristPrior", "predicted"))


def test_advised_requires_the_matching_private_checkpoint(advised, tmp_path):
    from participant.score_first.wrist_mlp import WristMLP

    with pytest.raises(ValueError, match="checkpoint"):
        offline_publish.prepare(**dict(advised, checkpoint=None))
    with pytest.raises(ValueError, match="checkpoint"):
        offline_publish.prepare(**dict(advised, version="offline-01"))
    model = WristMLP.load(advised["checkpoint"])
    model.params[-1][1] = 4.
    wrong = tmp_path / "other.npz"
    model.save(wrong)
    with pytest.raises(ValueError, match="Candidate ZIP"):
        offline_publish.prepare(**dict(advised, checkpoint=wrong))
    assert not (advised["run"] / "publication").exists()


def test_advised_rejects_an_unrecognized_archived_packager(advised, tmp_path):
    other = tmp_path / "other.py"
    other.write_text("raise AssertionError('must never execute archived code')\n")
    with tarfile.open(advised["source_archive"], "a") as archive:
        archive.add(other, arcname="participant/score_first/advised_package.py")
    with pytest.raises(ValueError, match="advised packager"):
        offline_publish.prepare(**advised)


@pytest.mark.parametrize("content", [
    prior(702, "gated"),
    "WristPrior {malformed}\nPILOT-COMPLETE {}\n",
    prior(701, "applied") + prior(701, "gated") + "PILOT-COMPLETE {}\n",
    prior(3000, "gated") + "PILOT-COMPLETE {}\n",
])
def test_unverified_optional_activity_is_not_reported_as_zero(tmp_path, content):
    log = tmp_path / "sim.log"
    assert offline_publish.mlp_activity(log, 3000) == {}
    log.write_text(content)
    assert offline_publish.mlp_activity(log, 3000) == {}
