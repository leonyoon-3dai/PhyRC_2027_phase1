"""Verify paired chunk launches and publication with local, synthetic evidence."""
from contextlib import nullcontext
import json
from pathlib import Path
import tarfile
from zipfile import ZipFile

import pytest

from participant.score_first import chunk_package, offline_package, offline_publish as publication
from participant.score_first import offline_trial as trial
from participant.score_first.check_zip import digest, read
from test_offline_publish import evidence, put
from test_offline_trial import args, setup


def event(step, kind="act", used=True, phase="lift"):
    return "WristChunk " + json.dumps(dict(step=step, phase=phase, kind=kind, used=used)) + "\n"


@pytest.fixture
def candidate(setup, tmp_path, monkeypatch):
    root, peer, _ = setup
    # Only the launch and release checks are exercised. Model files are opaque
    # byte strings, never imported or deserialized by the host.
    folder = tmp_path / "checkpoint"
    (folder / "processor").mkdir(parents=True)
    for name in ("model.pt", "model.safetensors", "bundle.json", "config.json", "norm.json",
                 *("processor/" + n for n in chunk_package.PROCESSOR)):
        (folder / name).write_text("private synthetic data")

    def build(kind):
        archive = tmp_path / (kind + ".zip")
        chunk_package.build(archive, kind, folder)
        command = args(root, archive, peer=peer) + ["--chunk", kind, "--checkpoint", str(folder)]
        return command, archive, folder

    monkeypatch.setattr(trial.sampler, "monitor", lambda *a: nullcontext())
    monkeypatch.setattr(trial.performance, "analyze", lambda run: {})
    return build


def release(tmp_path, archive, folder, kind, run):
    source, revision = tmp_path / "source.tar", "a" * 40
    files = [Path(chunk_package.__file__), Path(offline_package.__file__), Path(trial.__file__),
             trial.RUNNER, *chunk_package.sources(kind),
             *(offline_package.SOURCE / (name + ".py") for name in offline_package.MODULES)]
    with tarfile.open(source, "w", format=tarfile.PAX_FORMAT, pax_headers={"comment": revision}) as tar:
        for path in files:
            tar.add(path, arcname=path.relative_to(offline_package.SOURCE.parents[1]))
    return dict(run=run, revision=revision, source_archive=source, candidate=archive, checkpoint=folder,
                version="offline-03" if kind == "act" else "offline-04")


@pytest.mark.parametrize("kind, label", [("act", "ACT"), ("smol", "SmolVLA")])
def test_chunk_trial_and_publication(candidate, setup, tmp_path, monkeypatch, kind, label):
    root, peer, _ = setup
    command, archive, folder = candidate(kind)

    def simulate(tree, run, cmd, image):
        assert tree == root and image == "phyrc-initial-smol:cp3"
        assert cmd[-3:] == ["--steps", "3000", "--record-rgbd"]
        evidence(run)
        put(run / "result/timing.json", actions=3000, prefix_steps=0, stage_instruction=None,
            inference_s=0., policy_load_s=.01, loop_wall_s=40.)
        put(run / "resources.json", finished_kst="2026-12-15T14:11:00+09:00", wall_s=60.)
        (run / "sim.log").write_text(event(600, kind) + event(603, kind, False) + "PILOT-COMPLETE {}\n")

    def render(frames, movie, cover, row, count, *, duration_s):
        assert count == 751 and duration_s == 150
        movie.write_bytes(b"video")
        cover.write_bytes(b"poster")

    monkeypatch.setattr(trial.pilot, "simulate", simulate)
    monkeypatch.setattr(publication.publish, "render", render)
    monkeypatch.setattr(publication.publish, "verify", lambda movie, cover, count: dict(
        video_sha256=digest(movie), poster_sha256=digest(cover)))
    trial.main(command)
    run, = (root / "output/score-first").iterdir()
    launch, status = read(run / "launch.json"), read(run / "trial.json")
    for log in (launch, status):
        assert log["chunk"] == kind and log["image"] == trial.CHUNK_IMAGE and log["image_id"] == "image-id"
    assert launch["zip_sha256"] == digest(archive)
    assert all(digest(root / "participant" / run.name / "bundle" / key) == sha
               for key, sha in launch["files"].items())
    with pytest.raises(FileExistsError):
        trial.main(args(peer, archive, peer=root) + command[-4:])
    info = release(tmp_path, archive, folder, kind, run)
    row, _, _ = publication.prepare(**info)
    assert row["id"] == info["version"] + "-18207" and label in row["title"]
    assert row["chunk_kind"] == kind and row["chunk_inferences"] == 2 and row["chunk_applied"] == 1
    assert not {"image_id", "checkpoint", "files", "mlp_applied", "phase"} & row.keys()
    with pytest.raises(ValueError, match="disagree"):
        publication.prepare(**dict(info, version="offline-04" if kind == "act" else "offline-03"))
    with pytest.raises(ValueError, match="checkpoint"):
        publication.prepare(**dict(info, checkpoint=None))
    put(run / "trial.json", **dict(status, image_id="another"))
    with pytest.raises(ValueError, match="image"):
        publication.prepare(**info)
    put(run / "trial.json", **status)
    put(run / "launch.json", **dict(launch, image=trial.check_zip.BASE))
    with pytest.raises(ValueError, match="launch"):
        publication.prepare(**info)
    (folder / ("model.pt" if kind == "act" else "model.safetensors")).write_bytes(b"other")
    with pytest.raises(ValueError, match="Candidate ZIP"):
        publication.prepare(**info)


def test_launch_requires_matching_kind_checkpoint_and_zip(candidate, setup):
    root, _, _ = setup
    command, archive, folder = candidate("act")
    for extra in (["--chunk", "act"], ["--checkpoint", str(folder)], ["--image", trial.CHUNK_IMAGE]):
        with pytest.raises(SystemExit):
            trial.main(args(root, archive) + extra)
    with pytest.raises(ValueError, match="Python-only"):
        trial.main(args(root, archive))
    with pytest.raises(ValueError, match="Candidate ZIP"):
        trial.main(args(root, archive) + ["--chunk", "smol", "--checkpoint", str(folder)])
    with pytest.raises(ValueError, match="folder"):
        trial.main(command[:-1] + [str(folder / "model.pt")])
    with ZipFile(archive, "a") as z:
        z.comment = b"repack"
    with pytest.raises(ValueError, match="Candidate ZIP"):
        trial.main(command)
    assert not (root / "output/score-first").exists()
    trial.pilot.simulate.assert_not_called()


def test_docker_image_id_change_invalidates_run(candidate, setup):
    root, _, _ = setup
    command, _, _ = candidate("act")
    trial.check_zip.capture.side_effect = ["before", "after"]
    trial.pilot.simulate.side_effect = None
    with pytest.raises(ValueError, match="image changed"):
        trial.main(command)
    run, = (root / "output/score-first").iterdir()
    assert read(run / "trial.json")["complete"] is False


@pytest.mark.parametrize("name", ["score_first/chunk_package.py", "score_first/offline_policy.py",
                                  "score_first/chunk_smol.py", "table_pickup_pilot/smol_model.py",
                                  "table_pickup_pilot/smol.Dockerfile", "table_pickup_pilot/smol-requirements.txt"])
def test_changed_archived_build_input_is_never_executed(candidate, setup, tmp_path, name):
    root, _, _ = setup
    _, archive, folder = candidate("smol")
    run, _ = trial.reserve(root, None, archive, 18207, chunk="smol", checkpoint=folder)
    info = release(tmp_path, archive, folder, "smol", run)
    other = tmp_path / "changed_source.py"
    other.write_text("raise AssertionError('must never execute release code')\n")
    with tarfile.open(info["source_archive"], "a") as tar:
        tar.add(other, arcname="participant/" + name)
    with pytest.raises(ValueError, match="Chunk build source"):
        publication.prepare(**info)
    assert not (run / "publication").exists()


@pytest.mark.parametrize("events", [event(20, used=1), event(30, kind="smol"), event(20) + event(20),
                                    event(3000), event(-1), event(20, phase=""), "WristChunk broken\n"])
def test_incomplete_or_inconsistent_counts_omitted(tmp_path, events):
    log = tmp_path / "sim.log"
    assert publication.chunk_activity(log, 3000, "act") == {}
    log.write_text(event(2))
    assert publication.chunk_activity(log, 3000, "act") == {}
    log.write_text(events + "PILOT-COMPLETE {}\n")
    assert publication.chunk_activity(log, 3000, "act") == {}
    log.write_text("PILOT-COMPLETE {}\n")
    assert publication.chunk_activity(log, 3000, "act") == dict(chunk_inferences=0, chunk_applied=0)
