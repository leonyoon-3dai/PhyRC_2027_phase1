"""Offline ZIP and launch checks. No model, simulator or recorded run needed."""
import hashlib
import json
import shutil
from zipfile import ZipFile

import pytest

from participant.score_first import operator_identity, package, pilot, publish, series, v9_service


@pytest.fixture
def candidate(tmp_path, monkeypatch):
    monkeypatch.setattr(publish, "ROOT", tmp_path)
    gallery = tmp_path/publish.GALLERY
    gallery.mkdir(parents=True)
    (gallery/"latest.json").write_text('{"runs":[]}')
    directory = tmp_path/"direct-v9-18"
    archive = directory.with_suffix(".zip")
    package.package(archive, entry="v9-operator")
    with ZipFile(archive) as z:
        z.extractall(directory)
    return directory


def launch(candidate):
    return pilot.v9_launch(candidate, candidate.parent/"runs", 18207, 1800, "밑단 개방")


@pytest.mark.parametrize("steps, other", [(2400, 3000), (3000, 2400)])
def test_extended_candidate_binds_horizon_before_launch(candidate, tmp_path, steps, other):
    extended = tmp_path/"direct-v9-21"
    archive = extended.with_suffix(".zip")
    sha = package.package(archive, entry="v9-operator", operator_steps=steps)
    assert package.package(tmp_path/"same.zip", entry="v9-operator", operator_steps=steps) == sha
    with ZipFile(archive) as z:
        z.extractall(extended)
    record = pilot.v9_launch(extended, tmp_path/"runs", 18207, steps, "손목 유지")
    assert record["zip_sha256"] == sha != launch(candidate)["zip_sha256"]
    assert record["operator"]["steps"] == steps
    with pytest.raises(ValueError, match="current host"):
        launch(extended)
    with pytest.raises(ValueError, match="current host"):
        pilot.v9_launch(extended, tmp_path/"runs", 18207, other, "손목 유지")
    with pytest.raises(ValueError, match="current host"):
        pilot.v9_launch(candidate, tmp_path/"runs", 18207, steps, "손목 유지")
    assert not (tmp_path/"runs").exists()


def test_deterministic_operator_identity_and_duplicate_detection(candidate, tmp_path):
    record = launch(candidate)
    files = record["operator"]["files"]
    assert {"operator_host.py", "operator_sensors.py", "operator_context.md",
            "hand_evidence.py", "rim_observation.py", "tip_sections.py", "arm_center.py",
            "wrist.py", "guide.py", "hands.py",
            "facing.py", "policy.py", "middle.py", "hem.py", "v9_service.py"} <= files.keys()
    identity = hashlib.sha256(json.dumps(files, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    assert (candidate/"policy.py").read_bytes() == (
        (package.SOURCE/"direct.py").read_bytes() + f'\nOPERATOR_FILES_SHA256 = "{identity}"\n'.encode())
    other = tmp_path/"direct-v9-19"
    assert package.package(other.with_suffix(".zip"), entry="v9-operator") == record["zip_sha256"]
    with ZipFile(other.with_suffix(".zip")) as z:
        z.extractall(other)
    previous = tmp_path/"runs/dev18207_previous"
    previous.mkdir(parents=True)
    (previous/"launch.json").write_text(json.dumps(dict(record, **series.fingerprint(candidate))))
    with pytest.raises(FileExistsError, match="Already launched"):
        launch(other)


@pytest.mark.parametrize("name", ["operator_context.md", "operator_sensors.py", "hand_evidence.py",
                                  "rim_observation.py", "wrist.py", "guide.py", "codex_client.py"])
def test_stale_host_rejected_before_run(candidate, tmp_path, monkeypatch, name):
    original = operator_identity.digest
    monkeypatch.setattr(operator_identity, "digest", lambda p: "0"*64 if p.name == name else original(p))
    with pytest.raises(ValueError, match="current host"):
        launch(candidate)
    assert not (tmp_path/"runs").exists()
    updated = package.package(tmp_path/"updated.zip", entry="v9-operator")
    assert updated != original(candidate.with_suffix(".zip"))


@pytest.mark.parametrize("member", ["policy.py", "v9_port.py"])
def test_matching_archive_and_directory_cannot_override_bridge(candidate, member):
    with (candidate/member).open("a") as stream:
        stream.write("\n# modified\n")
    with ZipFile(candidate.with_suffix(".zip"), "w") as archive:
        for path in candidate.iterdir():
            archive.write(path, path.name)
    with pytest.raises(ValueError, match="current host"):
        launch(candidate)


@pytest.mark.parametrize("changed", ["operator", "files", "zip_sha256", "copy"])
def test_actor_checks_launch_before_creating_port(candidate, tmp_path, changed):
    entry = tmp_path/"participant"
    entry.mkdir()
    record = dict(launch(candidate), **series.fingerprint(candidate))
    candidate.rename(entry/"bundle")
    path = tmp_path/"launch.json"
    path.write_text(json.dumps(record))
    v9_service.check_operator_launch(tmp_path, entry, v9_service.operator_manifest())
    if changed == "copy":
        (entry/"bundle/policy.py").write_text("pass")
    else:
        record[changed] = None
        path.write_text(json.dumps(record))
    with pytest.raises(ValueError, match="[Oo]perator"):
        with v9_service.actor_service(tmp_path, entry, tmp_path, operator=True):
            pytest.fail("An unverified operator reached dispatch")
    assert not (entry/"port.txt").exists()


def test_changed_host_during_dispatch_is_unverified(candidate, tmp_path, monkeypatch):
    entry = tmp_path/"participant"
    entry.mkdir()
    record = dict(launch(candidate), **series.fingerprint(candidate))
    candidate.rename(entry/"bundle")
    (tmp_path/"launch.json").write_text(json.dumps(record))
    monkeypatch.setattr(v9_service, "mkdtemp", lambda **kwargs: tmp_path)
    monkeypatch.setattr(v9_service, "serve", lambda *args: None)
    with pytest.raises(ValueError, match="changed during dispatch"):
        with v9_service.actor_service(tmp_path, entry, tmp_path, operator=True):
            monkeypatch.setattr(operator_identity, "digest", lambda p: "0"*64)
    evidence = json.loads((tmp_path/"guide-decisions.json").read_bytes())
    assert not evidence["verified"]
    assert evidence["operator"] == record["operator"]


def test_cuff_variants_pin_plan_sources_and_horizon(candidate, tmp_path, monkeypatch):
    hashes = set()
    for number, plan in enumerate(("cuff-align", "cuff-release", "cuff-diagonal"), 28):
        directory = tmp_path/f"direct-v9-{number}"
        archive = directory.with_suffix(".zip")
        with pytest.raises(ValueError, match="duration"):
            package.package(archive, entry="v9-operator", operator_steps=2400, operator_plan=plan)
        sha = package.package(archive, entry="v9-operator", operator_steps=3000, operator_plan=plan)
        assert package.package(tmp_path/f"{plan}.zip", entry="v9-operator",
                               operator_steps=3000, operator_plan=plan) == sha
        hashes.add(sha)
        with ZipFile(archive) as z:
            z.extractall(directory)
        launch = pilot.v9_launch(directory, tmp_path/"runs", 18207, 3000, "소매 탐색")
        assert launch["operator"] == v9_service.operator_manifest(3000, plan)
        assert launch == pilot.v9_launch(directory, tmp_path/"runs", 42, 3000, "소매 탐색")
        assert {"cuff_search.py", "cuff_window.py", "upper_entry.py", "offline_entry.py",
                "operator_identity.py", "wrist_recheck.py", "history.py", "operator_context.md",
                "operator_progress.py", "retention.py"} <= launch["operator"]["files"].keys()
        runner = package.SOURCE.parent/"table_pickup_pilot/eval_isaac.py"
        record = launch | series.fingerprint(directory) | dict(
            steps=3000, guide_model="gpt-6.3-astra", guide_effort="ultra",
            runner_sha256=operator_identity.digest(runner))
        entry = tmp_path/plan
        entry.mkdir()
        shutil.copyfile(runner, entry/"pilot.py")
        directory.rename(entry/"bundle")
        path = tmp_path/"launch.json"
        path.write_text(json.dumps(record))
        assert v9_service.check_operator_launch(tmp_path, entry) == (3000, launch["operator"])
        for field in ("guide_model", "guide_effort", "runner_sha256"):
            path.write_text(json.dumps(record | {field: "changed"}))
            with pytest.raises(ValueError, match="model or simulator runner"):
                v9_service.check_operator_launch(tmp_path, entry)
        other = "cuff-align" if number != 28 else "cuff-release"
        record["operator"] = v9_service.operator_manifest(3000, other)
        path.write_text(json.dumps(record))
        with pytest.raises(ValueError, match="bundle"):
            v9_service.check_operator_launch(tmp_path, entry)
        path.write_text(json.dumps(record | dict(operator=launch["operator"])))
    assert len(hashes) == 3
    original = operator_identity.digest
    monkeypatch.setattr(operator_identity, "digest", lambda p: "0"*64 if p.name == "cuff_search.py" else original(p))
    with pytest.raises(ValueError, match="changed during dispatch"):
        v9_service.check_operator_launch(tmp_path, entry, launch["operator"])
