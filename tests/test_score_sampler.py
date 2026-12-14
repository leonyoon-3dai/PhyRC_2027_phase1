import json
import os
from pathlib import Path
import subprocess
from threading import Event
from unittest.mock import Mock

import pytest

from participant.score_first import sampler


@pytest.fixture
def pilot(tmp_path, monkeypatch):
    run, entry, output = tmp_path/"run", tmp_path/"entry", tmp_path/"output"
    proc, group = tmp_path/"proc", tmp_path/"cgroup/simulator"
    token = "a"*32
    port = output/("v9port-"+token)
    for path in (run/"result/frames", entry, port, proc/"net", proc/"101", group):
        path.mkdir(parents=True)
    (entry/"port.txt").write_text(token)
    (proc/"101/comm").write_text("python.sh\n")
    (proc/"101/cmdline").write_bytes(b"wrapper\0/project/participant/run/pilot.py\0--private\0secret\0")
    (proc/"101/cgroup").write_text("0::/simulator\n")
    (proc/"stat").write_text("cpu  100 50 40 200 30 10 20 5 70 5\ncpu0 0\ncpu1 0\nctxt 120\n")
    (proc/"meminfo").write_text("MemTotal: 8 kB\nMemAvailable: 2 kB\nSwapTotal: 6 kB\nSwapFree: 5 kB\n")
    (proc/"diskstats").write_text("8 0 sda 1 2 3 4 5 6 7 8 9 10 11\n")
    (proc/"net/dev").write_text("header\nheader\n eth0: 123 0 0 0 0 0 0 0 456 0 0 0 0 0 0 0\n")
    (group/"cpu.stat").write_text("usage_usec 2350000\nthrottled_usec 500000\n")
    (group/"memory.current").write_text("8192\n")
    (group/"memory.stat").write_text("anon 20\nfile 100\nshmem 10\ninactive_file 64\n")
    (group/"io.stat").write_text("8:0 rbytes=9 wbytes=2\n7:0 \n7:1 rbytes=11 wbytes=13\n")
    monkeypatch.setattr(sampler, "PROC", proc)
    monkeypatch.setattr(sampler, "CGROUP", group.parent)
    monkeypatch.setattr(sampler, "_devices", lambda _: ("sda", "eth0"))
    return run, entry, output


@pytest.mark.parametrize(("file", "data"), [
    ("comm", "python\n"),
    ("cmdline", "wrapper\0/project/participant/other/pilot.py\0"),
    ("cmdline", "wrapper\0--script=/project/participant/run/pilot.py\0"),
    ("cgroup", "0::/\n"),
    ("cgroup", "0::/../other\n"),
])
def test_only_exact_simulator_process(pilot, file, data):
    assert sampler._container("run") == sampler.CGROUP/"simulator"
    (sampler.PROC/"101"/file).write_text(data)
    assert sampler._container("run") is None


def test_output_partition_and_default_route(tmp_path, monkeypatch):
    dev = tmp_path.stat().st_dev
    partition = tmp_path/"nvme0n1/nvme0n1p2"
    partition.mkdir(parents=True)
    (partition/"partition").write_text("2")
    (tmp_path/f"{os.major(dev)}:{os.minor(dev)}").symlink_to(partition)
    (tmp_path/"net").mkdir()
    (tmp_path/"net/route").write_text("Iface Destination\nen0 00112233\nen1 00000000\n")
    monkeypatch.setattr(sampler, "PROC", tmp_path)
    monkeypatch.setattr(sampler, "DEV_BLOCK", tmp_path)
    assert sampler._devices(tmp_path) == ("nvme0n1", "en1")


def test_samples_start_on_container_and_use_only_filenames(pilot, monkeypatch):
    run, entry, output = pilot
    port = output/("v9port-"+(entry/"port.txt").read_text())
    for name in ("0000.json", "0040.npz", "initial.npz", "0041.part", "0040.tmp"):
        (port/name).write_bytes(b"secret")
    for name in ("0004.jpg", "0036.jpg", "partial.jpg"):
        (run/"result/frames"/name).write_bytes(b"secret")
    group = sampler.CGROUP/"simulator"
    find = Mock(side_effect=[None, group])
    monkeypatch.setattr(sampler, "_container", find)
    monkeypatch.setattr(sampler.os, "sysconf", lambda key: 100)
    stop = Mock()
    stop.is_set.side_effect = [False, False, False, True]
    sampler._collect(*pilot, stop)
    raw = (run/"performance-samples.jsonl").read_text()
    assert not any(s in raw for s in ("secret", "private", "python", "a"*32))
    rows = [json.loads(line) for line in raw.splitlines()]
    assert len(rows) == find.call_count == 2
    for row in rows:
        for key in ("t", "mono", "disk_free", "load1"):
            assert row.pop(key) >= 0
        assert row == dict(
            k=36, req=40, replies=1, vcpus=2, host_cpu_s=4.55, idle_s=2, iowait_s=.3,
            steal_s=.05, ctx_switch=120, total=8192, avail=2048, swap=1024,
            read=3*512, write=7*512, busy_ms=10, rx=123, tx=456,
            sim_cpu_s=2.35, sim_throttle_s=.5, sim_ram=8192, sim_peak=None,
            sim_anon=20, sim_file=100, sim_shm=10, sim_active=8128, sim_read=20, sim_write=15)
    (group/"memory.peak").write_text("9000")
    assert sampler._sim(group)["sim_peak"] == 9000


def test_missing_counters_are_unknown_not_zero(pilot, capsys):
    (sampler.PROC/"diskstats").unlink()
    (sampler.PROC/"net/dev").unlink()
    (sampler.CGROUP/"simulator/io.stat").unlink()
    (sampler.CGROUP/"simulator/cpu.stat").write_text("usage_usec 1200000\n")
    stop = Mock()
    stop.is_set.side_effect = [False, True]
    sampler._collect(*pilot, stop)
    row = json.loads((pilot[0]/"performance-samples.jsonl").read_text())
    assert row["sim_cpu_s"] == 1.2
    assert all(row[k] is None for k in ("read", "write", "busy_ms", "rx", "tx",
                                        "sim_read", "sim_write", "sim_throttle_s"))
    assert "missing counters" in capsys.readouterr().err


def test_monitor_stops_on_pilot_error(pilot, monkeypatch):
    run, _, _ = pilot
    gpu = Mock()
    gpu.poll.return_value = None
    popen = Mock(return_value=gpu)
    monkeypatch.setattr(sampler.subprocess, "Popen", popen)
    sampled = Event()
    original = sampler._sim

    def sample(group):
        row = original(group)
        sampled.set()
        return row

    monkeypatch.setattr(sampler, "_sim", sample)
    with pytest.raises(RuntimeError, match="pilot error"):
        with sampler.monitor(*pilot):
            assert sampled.wait(3)
            raise RuntimeError("pilot error")
    args, kwargs = popen.call_args
    assert args[0] == [
        "stdbuf", "-oL", "nvidia-smi", "-i", "0",
        "--query-gpu=timestamp,memory.used,memory.free,utilization.gpu,utilization.memory,"
        "power.draw,temperature.gpu,clocks.sm,clocks.mem,pstate", "--format=csv,nounits", "-l", "1"]
    assert kwargs["env"]["TZ"] == "UTC"
    assert Path(kwargs["stdout"].name) == run/"performance-gpu.csv"
    assert kwargs["stdout"].closed
    gpu.terminate.assert_called_once()
    gpu.wait.assert_called_once()
    row = json.loads((run/"performance-samples.jsonl").read_text().splitlines()[0])
    assert (row["k"], row["req"], row["replies"]) == (-1, -1, 0)


def test_unavailable_sources_are_nonfatal_and_redacted(pilot, monkeypatch, capsys):
    _, entry, _ = pilot
    (entry/"port.txt").write_text("../secret")
    monkeypatch.setattr(sampler.subprocess, "Popen", Mock(side_effect=OSError("secret")))
    with sampler.monitor(*pilot):
        pass
    err = capsys.readouterr().err
    assert "GPU" in err and "host" in err and "secret" not in err


def test_never_overwrite_prior_measurements(pilot, monkeypatch, capsys):
    run, _, _ = pilot
    paths = [run/"performance-samples.jsonl", run/"performance-gpu.csv"]
    for path in paths:
        path.write_text("original")
    popen = Mock()
    monkeypatch.setattr(sampler.subprocess, "Popen", popen)
    with sampler.monitor(*pilot):
        pass
    popen.assert_not_called()
    assert all(path.read_text() == "original" for path in paths)
    assert "FileExistsError" in capsys.readouterr().err


def test_gpu_shutdown_is_bounded(capsys):
    proc = Mock()
    proc.poll.return_value = None
    proc.wait.side_effect = [subprocess.TimeoutExpired("test", 3), -9]
    sampler._stop_gpu(proc)
    proc.kill.assert_called_once()
    assert "forced shutdown" in capsys.readouterr().err
