"""Offline V9 private backup checks. No simulation, network or production files."""
import json
from zipfile import ZipFile

import pytest

from participant.initial_experiment import continuity as c
from participant.score_first import handoff as h
from test_initial_continuity import LocalStore


RUN = "dev18207_0123456789ab"
CANDIDATE = "direct-v9-01"
SPEC = RUN + "=" + CANDIDATE


@pytest.fixture
def data(tmp_path):
    root = tmp_path / "data"
    run = root / h.LANE / RUN
    bundle = root / h.CANDIDATES / CANDIDATE
    run.mkdir(parents=True)
    bundle.mkdir(parents=True)
    (root / "restore-receipt.json").write_bytes(c.encode(h.PARENT))
    files = {"policy.py": b"pass", "entry.txt": b"v9-hem"}
    with ZipFile(bundle.with_suffix(".zip"), "x") as archive:
        for key, value in files.items():
            (bundle / key).write_bytes(value)
            archive.writestr(key, value)
    launch = dict(run=RUN, purpose="development", seed=18207, command=["--record-rgbd"],
                  version="v9-01", steps=1200, cp3=h.OFFICIAL, zip_sha256=c.local_hash(bundle.with_suffix(".zip")),
                  files={k: c.sha(v) for k, v in files.items()})
    (run / "launch.json").write_bytes(c.encode(launch))
    for name in (h.RUN_FILES | h.REQUIRED) - {"launch.json", "quantitative.json"}:
        target = run / name
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(b"{}")
    for name in ("auth.json", "extra.jpg", ".netrc", "token.txt"):
        (run / name).write_bytes(b"do not copy")
    return root


def test_verified_delta_leaves_full_latest_intact(tmp_path, data, monkeypatch):
    store = LocalStore()
    store.commit([(c.LATEST, c.encode(h.PARENT))], "full")
    monkeypatch.setattr(c, "Store", lambda repo: store)
    work = tmp_path / "work"
    out = h.handoff(data, work, "delta", [SPEC])
    got = json.loads((out / "restore.json").read_bytes())
    assert got["readback_objects"] == got["objects"] > 0
    assert json.loads(store.revisions[-1][c.LATEST]) == h.PARENT
    manifest = json.loads(store.revisions[-1][c.manifest_path("delta")])
    assert manifest["metadata"]["parent"] == h.PARENT
    paths = {item["path"] for item in manifest["files"]}
    assert paths == {str(h.LANE / RUN / name) for name in (h.RUN_FILES | h.REQUIRED) - {"quantitative.json"}} | {
        str(h.CANDIDATES / (CANDIDATE + suffix)) for suffix in (".zip", "/policy.py", "/entry.txt")}
    head = store.head()
    h.handoff(data, work, "delta", [SPEC])
    assert store.head() == head


def test_refuse_changed_or_unsafe_evidence(tmp_path, data):
    run = data / h.LANE / RUN
    for i, spec in enumerate(("../" + SPEC, SPEC.replace("18207", "80131"), SPEC + "/..")):
        with pytest.raises(ValueError, match="unique development"):
            h.stage(data, tmp_path / str(i), [spec])
    (run / "sim.log").write_text("hf_" + "x" * 36)
    with pytest.raises(ValueError, match="Credential"):
        h.stage(data, tmp_path / "secret", [SPEC])
    (run / "sim.log").unlink()
    (run / "sim.log").symlink_to(run / "extra.jpg")
    with pytest.raises(ValueError, match="symlink"):
        h.stage(data, tmp_path / "link", [SPEC])
    (run / "sim.log").unlink()
    (run / "sim.log").write_text("ok")
    (data / h.CANDIDATES / CANDIDATE / "policy.py").write_text("changed")
    with pytest.raises(ValueError, match="Candidate mismatch"):
        h.stage(data, tmp_path / "changed", [SPEC])


@pytest.mark.parametrize("steps", [1200, 1800, 2400, 3000])
def test_complete_run_stage_only_preserves_all_frames(tmp_path, data, monkeypatch, steps):
    run = data / h.LANE / RUN
    launch = run / "launch.json"
    launch.write_bytes(c.encode(dict(json.loads(launch.read_bytes()), steps=steps)))
    episode = run / "result/episodes/20261214T012345_678901Z_0123ab"
    episode.mkdir(parents=True)
    (run / "quantitative.json").write_text("{}")
    (episode / "samples.jsonl").write_text("{}\n")
    (episode / "result.json").write_text("{}")
    (run / "result/frames").mkdir()
    for step in range(0, steps+1, 4):
        (run / f"result/frames/{step:04d}.jpg").touch()
    monkeypatch.setattr(c, "Store", lambda repo: pytest.fail("no network staging"))
    out = h.handoff(data, tmp_path / "work", "delta", [SPEC], stage_only=True)
    assert len(list((out / "source" / h.LANE / RUN / "result/frames").glob("*.jpg"))) == steps//4 + 1
    last = run / f"result/frames/{steps:04d}.jpg"
    last.unlink()
    with pytest.raises(ValueError, match="Incomplete 5 Hz"):
        h.stage(data, tmp_path / "truncated", [SPEC])
    last.touch()
    (run / "result/rgbd.hdf5").unlink()
    with pytest.raises(ValueError, match="Missing result/rgbd"):
        h.stage(data, tmp_path / "incomplete", [SPEC])


@pytest.mark.parametrize("entry,member,expected", [
    ("v9-middle", ("middle.py","diagonal.py"), True),
    ("v9-middle", "diagonal.py", False), ("v9-middle", "middle.py", False),
    ("v9-scoop", "diagonal.py", True), ("v9-scoop", "top_grip.py", False),
    ("v9-upper", "top_grip.py", True), ("v9-diagonal", "diagonal.py", True),
    ("v9-upper", "diagonal.py", False), ("v9-hem", "top_grip.py", False),
    ("v9-diagonal", None, False), ("v9-upper", None, False),
])
def test_require_exact_entry_specific_module(tmp_path, data, entry, member, expected):
    bundle = data / h.CANDIDATES / CANDIDATE
    archive = bundle.with_suffix(".zip")
    files = {"policy.py": b"pass", "entry.txt": entry.encode()}
    extras = member if isinstance(member, tuple) else ((member,) if member else ())
    for name in extras:
        files[name] = b"# demo"
    with ZipFile(archive, "w") as z:
        for name, payload in files.items():
            (bundle / name).write_bytes(payload)
            z.writestr(name, payload)
    launch = data / h.LANE / RUN / "launch.json"
    record = json.loads(launch.read_bytes())
    record.update(zip_sha256=c.local_hash(archive), files={k:c.sha(v) for k,v in files.items()})
    launch.write_bytes(c.encode(record))
    dest = tmp_path / 'stage'
    if expected:
        h.stage(data, dest, [SPEC])
        for name in extras:
            assert (dest / h.CANDIDATES / CANDIDATE / name).read_bytes() == files[name]
    else:
        with pytest.raises(ValueError, match="Unexpected candidate members"):
            h.stage(data, dest, [SPEC])


def test_primary_lane_roundtrip_and_ambiguous_run_rejected(tmp_path, data):
    other = h.LANES[1]
    (data / other).mkdir(parents=True)
    (data / h.LANE / RUN).rename(data / other / RUN)
    h.stage(data, tmp_path / "primary", [SPEC])
    assert (tmp_path / "primary" / other / RUN / "launch.json").is_file()
    (data / h.LANE / RUN).mkdir()
    with pytest.raises(ValueError, match="ambiguous"):
        h.stage(data, tmp_path / "duplicate", [SPEC])
