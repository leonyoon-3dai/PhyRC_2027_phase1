import json
import os

import pytest

from participant.initial_experiment import continuity_snapshot as snapshot


def test_queue_pointer_and_excluded_session_data(tmp_path):
    queue = tmp_path / "queue-A-t1"
    queue.mkdir()
    ref = (
        "/data/phyrc-cp3-secondary/output/initial-runs/initial_A_smolvla_t2_s18207_0000"
    )
    (queue / "smolvla.log").write_text(ref + "\nprivate stderr must be excluded\n")
    (queue / "arbitrary.log").write_text("unstructured process output")
    (queue / "trial.started").write_text("marker")
    private = queue / "codex_home"
    private.mkdir()
    (private / "auth.json").write_text("{}")
    files = list(snapshot.candidates(queue))
    assert {p.name for p in files} == {"smolvla.log", "trial.started"}
    archive = tmp_path / "queue.tar"
    snapshot.archive_group(archive, files, tmp_path)
    import tarfile

    with tarfile.open(archive) as reader:
        assert (
            reader.extractfile("queue-A-t1/smolvla.log").read() == (ref + "\n").encode()
        )


def test_only_sealed_trial_is_complete(tmp_path):
    result = tmp_path / "result"
    ep = result / "episodes/one"
    ep.mkdir(parents=True)
    (ep / "result.json").write_text("{}")
    (result / "actions.npz").touch()
    assert not snapshot.source_boundary(tmp_path)["result_and_actions"]
    (result / "timing.json").write_text('{"actions":1200}')
    assert snapshot.source_boundary(tmp_path)["result_and_actions"]


def test_install_resumes_between_top_level_moves(tmp_path):
    dest = tmp_path / "mount"
    scratch = dest / "phyrc-continuity"
    scratch.mkdir(parents=True)
    (dest / "lost+found").mkdir()
    txn = dest / ".phyrc-restore"
    staged = txn / "expanded"
    staged.mkdir(parents=True)
    (txn / "request.json").write_text(
        json.dumps({"repository_args": ["--snapshot", "abc"]})
    )
    (txn / "receipt.json").write_text('{"snapshot":"abc"}')
    (staged / "runtime").mkdir()
    (staged / "phyrc-initial").mkdir()
    (staged / "restore-receipt.json").write_text('{"snapshot":"abc"}')
    inodes = {d.name: d.stat().st_ino for d in staged.iterdir()}
    (txn / "install.json").write_text(json.dumps(inodes))
    os.rename(staged / "runtime", dest / "runtime")
    snapshot.install_restore(dest, scratch, ["--snapshot", "abc"], None)
    assert (dest / "phyrc-initial").is_dir() and not txn.exists()
    assert json.loads((dest / "restore-receipt.json").read_text())["snapshot"] == "abc"
    with pytest.raises(ValueError):
        snapshot.install_restore(dest, scratch, ["--snapshot", "other"], None)
