import json

from participant.initial_experiment import clean_host


def store(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


def test_migration_requeues_only_unfinished_trials_and_training(tmp_path):
    root = tmp_path / "phyrc-initial"
    dest = root / "restored-interruptions" / "test-migration"
    queue = root / "actor/A-heldout-t1"
    primary = tmp_path / "phyrc-cp3"
    secondary = tmp_path / "phyrc-cp3-secondary"
    for stage, outcome in [(2, None), (3, False)]:
        tag = f"dev-t{stage}-18207"
        run = primary / "output/initial-runs" / f"initial_A_astra_t{stage}"
        store(run / "launch.json", {"condition": "A", "model": "astra", "stage": stage, "seed": 18207})
        store(
            queue / (tag + ".json"),
            {"condition": "A", "model": "astra", "stage": stage, "seed": 18207, "status": "running"},
        )
        (queue / (tag + ".log")).write_text(str(run) + "\n")
        if outcome is not None:
            store(run / "result/start-check.json", {"eligible": outcome})

    q = root / "queue-A-formal"
    stem = "smolvla-t2-80131"
    q.mkdir()
    run = secondary / "output/initial-runs/initial_A_smolvla_t2"
    store(run / "launch.json", {"condition": "A", "model": "smolvla", "stage": 2, "seed": 80131})
    (q / (stem + ".log")).write_text(str(run) + "\n")
    store(q / (stem + ".started"), {"pid": 12345})
    valid = q / "pi05-t2-92821.completed"
    valid.write_text("/unmodified/success-or-failure-which-finished\n")
    store(root / "B-smol/metrics.json", {"training_finished_utc": None})
    store(root / "B-pi05/metrics.json", {"training_finished_utc": "2026-12-10T20:00:00"})

    clean_host.reconcile(tmp_path, dest)
    assert not (queue / "dev-t2-18207.json").exists()
    assert (dest / "phyrc-initial/actor/A-heldout-t1/dev-t2-18207.json").exists()
    assert json.loads((queue / "dev-t3-18207.json").read_text())["status"] == "invalid"
    assert not (q / (stem + ".started")).exists()
    assert (dest / "phyrc-initial/queue-A-formal" / (stem + ".started")).exists()
    assert valid.read_text().startswith("/unmodified/")
    assert (run / "launch.json").is_file()  # the old GPU run remains available as evidence
    assert (dest / "phyrc-initial/B-smol/metrics.json").exists()
    assert (root / "B-pi05/metrics.json").exists()
    clean_host.reconcile(tmp_path, dest)
    assert (dest / "phyrc-initial/actor/A-heldout-t1/dev-t2-18207.json").exists()


def test_turn_fixture_schedule_is_restored_once_only_for_an_unfinished_registration(tmp_path, monkeypatch):
    from subprocess import CompletedProcess

    root = tmp_path / "phyrc-initial"
    turn = root / "formal-fixtures/t5-80131-from-verified-t3"
    monkeypatch.setattr(clean_host, "ROOT", root)
    table = ["42 * * * * keep-existing-job"]

    def fake_run(argv, **kwargs):
        if argv == ["crontab", "-l"]:
            return CompletedProcess(argv, 0, "\n".join(table) + "\n", "")
        if argv == ["crontab", "-"]:
            table[:] = kwargs["input"].splitlines()
        return CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(clean_host.subprocess, "run", fake_run)
    clean_host.install_schedules()
    assert not any("phyrc-80131-t5-registered" in line for line in table)
    store(turn / "job.json", {})
    clean_host.install_schedules()
    assert not any("phyrc-80131-t5-registered" in line for line in table)
    (turn / "job.py").write_text("pass")
    clean_host.install_schedules()
    clean_host.install_schedules()
    line, = [line for line in table if "phyrc-80131-t5-registered" in line]
    assert line.startswith(f"*/2 * * * * test -f {turn}/terminal.json || ")
    assert f"{turn}/job.py worker" in line
    table.remove(line)
    store(turn / "terminal.json", {"phase": "verified"})
    clean_host.install_schedules()
    assert not any("phyrc-80131-t5-registered" in line for line in table)
    assert "42 * * * * keep-existing-job" in table
