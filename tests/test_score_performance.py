from io import StringIO
import json

import pytest

from participant.score_first import performance as p


def row(i, step, req, replies):
    return dict(t=2+i, mono=10+i, k=step, req=req, replies=replies, vcpus=14, host_cpu_s=14*i,
                idle_s=10*i, iowait_s=.5*i, steal_s=.5*i, sim_cpu_s=2*i,
                total=70*p.GIB, avail=58*p.GIB, sim_ram=7*p.GIB, swap=2*p.MIB, sim_peak=8*p.GIB,
                sim_write=p.MIB*i, busy_ms=10*i, tx=p.MIB*i, read=24*p.MIB*i)


def test_phase_edges_and_idle_gpu(tmp_path):
    rows = [row(0, -1, -1, 0), row(1, -1, -1, 0), row(2, 0, 0, 0),
            row(3, 0, 0, 0), row(4, 0, -1, 1), row(5, 4, -1, 1),
            row(6, 4, -1, 1), row(7, 8, -1, 1), row(8, 8, -1, 1)]
    (tmp_path/"performance-samples.jsonl").write_text("".join(json.dumps(r)+"\n" for r in rows))
    (tmp_path/"launch.json").write_text('{"steps":8}')
    (tmp_path/"performance-gpu.csv").write_text("timestamp, fields\n"+"".join(
        f"1970/01/01 00:00:0{t}.040, 9310, 39204, {load}, 5, 71.08, 40, 2500, N/A, P0\n"
        for t, load in [(4, 0), (6, 60), (7, 80)]))
    report = p.analyze(tmp_path)
    assert report["matched_gpu_intervals"] == 3 and report["sim_cgroup_peak_gib"] == 8
    phases = report["phases"]
    assert phases["transition"]["intervals"] == 3
    assert phases["actor_wait"]["metrics"]["gpu_pct"]["mean"] == 0
    assert phases["startup"]["intervals"] == phases["shutdown"]["intervals"] == 1
    metrics = phases["simulation"]["metrics"]
    assert metrics["host_cpu_pct"]["mean"] == pytest.approx(300/14)
    assert metrics["sim_cores"]["max"] == 2
    assert metrics["disk_busy_pct"]["mean"] == metrics["sim_write_mib_s"]["p50"] == 1
    assert metrics["gpu_pct"] == dict(n=2, min=60, mean=70, p50=70, p95=79, max=80)
    assert metrics["memory_mhz"] is None and metrics["host_available_gib"]["min"] == 58
    assert phases["sampled"]["metrics"]["gpu_pct"]["n"] == 3


def test_gaps_resets_and_missing_metrics():
    rows = [row(0, 0, 0, 0), row(3, 0, -1, 1), row(4, 4, -1, 1)]
    rows[2].update(sim_cpu_s=1, sim_write=None)
    report = p.summarize(rows, [], 10)
    assert report["matched_gpu_intervals"] == 0 and report["skipped_intervals"] == 1
    metrics = report["phases"]["simulation"]["metrics"]
    assert metrics["sim_cores"] is None and metrics["sim_write_mib_s"] is None
    assert "gpu_pct" not in metrics
    with pytest.raises(ValueError):
        p.summarize(rows[:1], [], 10)
    with pytest.raises(ValueError):
        p.gpu_rows(StringIO("not a real gpu row"))
    with pytest.raises(ValueError):
        p.gpu_rows(StringIO("1970/01/01 00:00:01.000,11,10,22,34,22,21,55,56,P0\n"*2))


def test_overlap_uses_observed_pairs_only():
    trace = {0: ("simulation", 65), 1: ("actor_wait", 0), 3: ("actor_wait", None),
             4: ("simulation", 56)}
    same, shift, late = p.overlap(trace, (0, 1, 4, 5))
    assert same["n"] == 4 and same["sum_gpu_over_100"] == 2
    assert shift["different_phases"] == 2 and shift["gpu_pairs"] == 1
    assert late["n"] == late["both_sim"] == late["sum_gpu_over_100"] == 1


def test_direct_pilot_monitor_and_report_order(tmp_path, monkeypatch):
    from contextlib import contextmanager
    import sys
    from participant.score_first import pilot, sampler, v9_service
    candidate = tmp_path/"direct-v9-17"
    candidate.mkdir()
    (candidate/"entry.txt").write_text("v9-operator")
    (tmp_path/"participant").mkdir()
    (tmp_path/"output").mkdir()
    monkeypatch.setattr(sys, "argv", ["pilot", "--official", str(tmp_path), "--steps", "1800",
                                      "--candidate", str(candidate)])
    monkeypatch.setattr(pilot, "check_source", lambda root: None)
    monkeypatch.setattr(pilot, "capture", lambda *a: "test")
    monkeypatch.setattr(pilot, "v9_launch", lambda *a: {"version": "v9-17"})
    events = []

    @contextmanager
    def actor(run, entry, output, operator):
        assert operator
        events.append("actor")
        yield
        events.append("verify")

    @contextmanager
    def profile(run, entry, output):
        assert entry.name == run.name and output == tmp_path/"output"
        events.append("monitor")
        yield
        events.append("stop")

    monkeypatch.setattr(v9_service, "actor_service", actor)
    monkeypatch.setattr(sampler, "monitor", profile)
    monkeypatch.setattr(pilot, "simulate", lambda *args: events.append("simulate"))
    monkeypatch.setattr(p, "save", lambda run: events.append("save"))
    pilot.main()
    assert events == ["actor", "monitor", "simulate", "stop", "verify", "save"]
