"""Offline-05 standalone, launch and source-archive checks, all CPU-only."""
from contextlib import nullcontext
from pathlib import Path
import subprocess
import sys
import tarfile
from zipfile import ZipFile

import pytest

from participant.score_first import check_zip, low_package, offline_package
from participant.score_first import offline_publish as publication
from participant.score_first import offline_trial as trial
from participant.score_first.check_zip import digest, read
from test_offline_publish import evidence, make_release, put
from test_offline_trial import args, setup


def test_isolated_geometry_policy_zip(tmp_path):
    candidate = tmp_path / "offline-05.zip"
    checksum = low_package.build(candidate)
    assert checksum == digest(candidate) == low_package.build(tmp_path / "repeat.zip")
    assert checksum != offline_package.build(tmp_path / "original.zip")
    with pytest.raises(FileExistsError):
        low_package.build(candidate)
    with ZipFile(candidate) as archive:
        names = {"policy.py", "wrist_control/__init__.py"}
        names.update(f"wrist_control/{name}.py" for name in (*offline_package.MODULES, "upper_entry", "low_entry"))
        assert archive.namelist() == sorted(names)
        assert not any(b"import participant" in archive.read(name) or b"from participant." in archive.read(name)
                       for name in names)
    folder = tmp_path / "isolated"
    check_zip.extract(candidate, folder)
    script = """
import importlib.util, sys
from pathlib import Path
import numpy as np
spec = importlib.util.spec_from_file_location("adapter", Path("policy.py").resolve())
adapter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(adapter)
p = adapter.load_policy(None, None, None)
from wrist_control.low_entry import LowEntry
from wrist_control.upper_entry import UpperEntry
for _ in range(2):
    p.reset()
    assert p.entry is None and p.entry_factory is LowEntry
    tips = np.array([[.17, 0., 1.15], [-.17, 0., 1.15]])
    limbs = tips[:, None]+np.array([[0., 0., 0.], [0., -.06, -.04], [0., -.25, -.16]])
    e = p.entry_factory(tips, limbs, np.array([0., 1., 0.]), p.approach.geo)
    assert isinstance(e, UpperEntry) and not e.upper
    assert not e.retired and e.phase == "present" and e.misses == 0
assert not any(k.startswith("participant.") for k in sys.modules)
assert not {"torch", "transformers", "h5py"} & sys.modules.keys()
"""
    subprocess.run([sys.executable, "-I", "-B", "-c", script], cwd=folder, check=True)


def release(tmp_path, candidate, run):
    source, revision = tmp_path / "source.tar", "e" * 40
    files = [Path(low_package.__file__), Path(offline_package.__file__), Path(trial.__file__), trial.RUNNER,
             *(offline_package.SOURCE / (name + ".py") for name in (*offline_package.MODULES, *low_package.EXTRA))]
    with tarfile.open(source, "w", format=tarfile.PAX_FORMAT, pax_headers={"comment": revision}) as tar:
        for path in files:
            tar.add(path, arcname=path.relative_to(offline_package.SOURCE.parents[1]))
    return dict(run=run, revision=revision, source_archive=source, candidate=candidate, version="offline-05")


def test_unmodified_trial_and_release_from_archived_modules(setup, tmp_path, monkeypatch):
    root, peer, _ = setup
    candidate = tmp_path / "model-free.zip"
    low_package.build(candidate)

    def simulate(tree, run, command, image):
        assert tree == root and image == check_zip.BASE
        assert command[-3:] == ["--steps", "3000", "--record-rgbd"]
        evidence(run)
        put(run / "result/timing.json", actions=3000, prefix_steps=0, stage_instruction=None,
            inference_s=0., policy_load_s=.01, loop_wall_s=50.)
        put(run / "resources.json", finished_kst="2026-12-15T17:13:00+09:00", wall_s=60.)

    def render(frames, video, poster, row, count, *, duration_s):
        assert count == 751 and duration_s == 150
        video.write_bytes(b"video")
        poster.write_bytes(b"poster")

    monkeypatch.setattr(trial.pilot, "simulate", simulate)
    monkeypatch.setattr(trial.sampler, "monitor", lambda *a: nullcontext())
    monkeypatch.setattr(trial.performance, "analyze", lambda run: {})
    monkeypatch.setattr(publication.publish, "render", render)
    monkeypatch.setattr(publication.publish, "verify", lambda movie, cover, count: dict(
        video_sha256=digest(movie), poster_sha256=digest(cover)))
    trial.main(args(root, candidate, peer=peer))
    run, = (root / "output/score-first").iterdir()
    launch = read(run / "launch.json")
    assert launch["image"] == check_zip.BASE and launch["zip_sha256"] == digest(candidate)
    assert "chunk" not in launch and "checkpoint" not in launch
    with pytest.raises(FileExistsError):
        trial.main(args(peer, candidate, peer=root))
    info = release(tmp_path, candidate, run)
    monkeypatch.setattr(offline_package, "SOURCE", tmp_path / "not-the-archived-code")
    row, movie, poster = publication.prepare(**info)
    assert row["id"] == "offline-05-18207" and "밑단" in row["title"]
    assert not any(k.startswith(("chunk", "mlp")) for k in row)
    assert movie.name == "offline-05-18207.mp4" and poster.name == "offline-05-18207-poster.jpg"
    assert publication.prepare(**info)[0] == row
    with pytest.raises(ValueError, match="low entry"):
        publication.prepare(**dict(info, version="offline-01"))
    with pytest.raises(ValueError, match="checkpoint"):
        publication.prepare(**dict(info, checkpoint=tmp_path))


def test_original_policy_is_not_the_low_release(tmp_path):
    original = make_release(tmp_path, "offline-01")
    with pytest.raises(ValueError, match="low entry"):
        publication.prepare(**dict(original, version="offline-05"))


@pytest.mark.parametrize("name", ["low_package", "upper_entry", "low_entry", "offline_policy"])
def test_modified_release_files_never_execute(setup, tmp_path, name):
    root, _, _ = setup
    candidate = tmp_path / "release.zip"
    low_package.build(candidate)
    run, _ = trial.reserve(root, None, candidate, 18207)
    info = release(tmp_path, candidate, run)
    changed = tmp_path / "changed.py"
    changed.write_text("raise AssertionError('archived code must not run')\n")
    with tarfile.open(info["source_archive"], "a") as tar:
        tar.add(changed, arcname=f"participant/score_first/{name}.py")
    with pytest.raises(ValueError, match="packager|Candidate ZIP"):
        publication.prepare(**info)
    assert not (run / "publication").exists()
