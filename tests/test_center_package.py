"""Check standalone geometry releases, source binding and publication on CPU."""
from pathlib import Path
import subprocess
import sys
import tarfile
from zipfile import ZipFile

import pytest

from participant.score_first import center_package, check_zip, feed_package, low_package, offline_package
from participant.score_first import roll_package, settled_package, tracked_package
from participant.score_first import offline_publish as publication
from participant.score_first import offline_trial as trial
from participant.score_first.check_zip import digest, read
from test_offline_publish import evidence, put
from test_offline_trial import setup


def test_repeatable_isolated_center_policy(tmp_path):
    target = tmp_path / "center.zip"
    assert center_package.build(target) == digest(target) == center_package.build(tmp_path / "repeat.zip")
    assert digest(target) != low_package.build(tmp_path / "low.zip")
    with pytest.raises(FileExistsError):
        center_package.build(target)
    with ZipFile(target) as archive:
        names = {"policy.py", "wrist_control/__init__.py"}
        names.update(f"wrist_control/{name}.py" for name in (*offline_package.MODULES, "upper_entry", "center_entry"))
        assert archive.namelist() == sorted(names)
    folder = tmp_path / "isolated"
    check_zip.extract(target, folder)
    script = """
import importlib.util, sys
from pathlib import Path
import numpy as np
spec = importlib.util.spec_from_file_location("adapter", Path("policy.py").resolve())
adapter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(adapter)
p = adapter.load_policy(None, None, None)
from wrist_control.center_entry import CenterEntry
from wrist_control.upper_entry import UpperEntry
for _ in range(2):
    p.reset()
    assert p.entry is None and p.entry_factory is CenterEntry
    tips = np.array([[.17, 0., 1.15], [-.17, 0., 1.15]])
    limbs = tips[:, None]+np.array([[0., 0., 0.], [0., -.06, -.04], [0., -.25, -.16]])
    e = p.entry_factory(tips, limbs, np.array([0., 1., 0.]), p.approach.geo)
    assert isinstance(e, UpperEntry) and not e.upper
    assert not e.done and e.phase == "present" and e.lifts == 0
assert not any(k.startswith("participant.") for k in sys.modules)
assert not {"torch", "transformers", "h5py"} & sys.modules.keys()
"""
    subprocess.run([sys.executable, "-I", "-B", "-c", script], cwd=folder, check=True)


GEOMETRY = {"offline-06": center_package, "offline-07": roll_package,
            "offline-08": feed_package, "offline-09": tracked_package, "offline-10": settled_package}


@pytest.fixture(params=GEOMETRY)
def release(setup, tmp_path, request):
    version = request.param
    packager = GEOMETRY[version]
    root, peer, _ = setup
    candidate = tmp_path / "geometry.zip"
    packager.build(candidate)
    run, _ = trial.reserve(root, peer, candidate, 18207)
    source, revision = tmp_path / "source.tar", "c" * 40
    files = [Path(packager.__file__), Path(offline_package.__file__), Path(trial.__file__), trial.RUNNER,
             *(offline_package.SOURCE / (name + ".py") for name in (*offline_package.MODULES, *packager.EXTRA))]
    with tarfile.open(source, "w", format=tarfile.PAX_FORMAT, pax_headers={"comment": revision}) as archive:
        for path in files:
            archive.add(path, arcname=path.relative_to(offline_package.SOURCE.parents[1]))
    return dict(run=run, revision=revision, source_archive=source, candidate=candidate, version=version)


def test_archived_publication_excludes_models_and_low_policy(release, monkeypatch):
    run = release["run"]
    launch = read(run / "launch.json")
    assert launch["image"] == check_zip.BASE and "chunk" not in launch
    assert "wrist_control/low_entry.py" not in launch["files"]
    evidence(run)
    resources = dict(wall_s=500, finished_kst="2026-12-15T18:33:00+09:00", gpu_peak_mib=12000)
    put(run / "resources.json", **resources)
    put(run / "trial.json", complete=True, steps=3000, sim_s=150., inference_s=dict(n=3000),
        inference_total_s=0., sim_plus_inference_s=150., **resources)

    def render(frames, video, poster, row, count, *, duration_s):
        video.write_bytes(b"video")
        poster.write_bytes(b"poster")

    monkeypatch.setattr(publication.publish, "render", render)
    monkeypatch.setattr(publication.publish, "verify", lambda movie, cover, count: dict(
        video_sha256=digest(movie), poster_sha256=digest(cover)))
    monkeypatch.setattr(offline_package, "SOURCE", run / "not-the-release")
    row, movie, poster = publication.prepare(**release)
    version = release["version"]
    label = {"offline-06": "중앙 정렬", "offline-07": "집게 회전", "offline-08": "입구 폭",
             "offline-09": "높이 차이", "offline-10": "양쪽 집게가 멈춘 뒤 높이 보정"}[version]
    assert row["id"] == version + "-18207" and label in row["title"]
    assert not any(k.startswith(("chunk", "mlp")) for k in row)
    assert movie.name == version + "-18207.mp4" and poster.name == version + "-18207-poster.jpg"
    for version in {"offline-01", "offline-05", *GEOMETRY} - {release["version"]}:
        with pytest.raises(ValueError, match="policy disagree"):
            publication.prepare(**dict(release, version=version))
    with pytest.raises(ValueError, match="checkpoint"):
        publication.prepare(**dict(release, checkpoint=run))


@pytest.mark.parametrize("name", ["package", "entry", "upper_entry"])
def test_altered_source_rejected_without_running_it(release, tmp_path, name):
    package = GEOMETRY[release["version"]]
    if name == "package":
        name = Path(package.__file__).stem
    elif name == "entry":
        name = package.EXTRA[-1]
    changed = tmp_path / "changed.py"
    changed.write_text("raise AssertionError('archived code must not run')\n")
    with tarfile.open(release["source_archive"], "a") as archive:
        archive.add(changed, arcname=f"participant/score_first/{name}.py")
    with pytest.raises(ValueError, match="packager|Candidate ZIP"):
        publication.prepare(**release)
    assert not (release["run"] / "publication").exists()
