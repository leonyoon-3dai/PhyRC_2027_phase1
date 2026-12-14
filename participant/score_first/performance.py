"""Summarize host samples by public request boundary without reading policy inputs.

Samples span the visible portion of a run. Use timing.analyze for the complete
run's wall-clock decomposition. This is a one-device utilization measurement,
not a multi-instance benchmark or a per-process GPU allocation measurement.
"""
from bisect import bisect_left
from collections import defaultdict
import csv
from datetime import datetime, timezone
import json
import math
from pathlib import Path

MIB = 1024**2
GIB = 1024**3
GPU = ("gpu_mib", "gpu_free_mib", "gpu_pct", "gpu_memory_busy_pct",
       "gpu_watts", "gpu_temp_c", "sm_mhz", "memory_mhz")


def number(x):
    try:
        value = float(x)
        return value if math.isfinite(value) else None
    except (TypeError, ValueError):
        return None


def gpu_rows(stream):
    rows = []
    for row in csv.reader(stream, skipinitialspace=True):
        if not row or row[0] == "timestamp":
            continue
        if len(row) != len(GPU)+2:
            raise ValueError("Unexpected GPU CSV layout")
        stamp = datetime.strptime(row[0], "%Y/%m/%d %H:%M:%S.%f").replace(tzinfo=timezone.utc)
        readings = dict(zip(GPU, map(number, row[1:-1])))
        rows.append((stamp.timestamp(), readings))
    if any(a[0] >= b[0] for a, b in zip(rows, rows[1:])):
        raise ValueError("Expected one GPU in timestamp order")
    return rows


def summary(values):
    """Sample statistics. Percentiles use linear interpolation between observations."""
    data = sorted(v for v in values if v is not None)
    if not data:
        return None

    def quantile(q):
        pos = q*(len(data)-1)
        lo = int(pos)
        return data[lo] + (pos-lo)*(data[math.ceil(pos)]-data[lo])

    return dict(n=len(data), mean=sum(data)/len(data), p50=quantile(.5),
                p95=quantile(.95), min=data[0], max=data[-1])


def classify(a, b, steps):
    if b["k"] < 0:
        return "startup"
    if a["k"] >= steps:
        return "shutdown"
    if (a["k"] < 0 or b["k"] >= steps or a["req"] != b["req"]
            or a["replies"] != b["replies"]):
        return "transition"
    if a["req"] >= 0:
        return "actor_wait"
    return "simulation"


def interval(a, b, gpu):
    dt = b["mono"]-a["mono"]

    def change(key):
        if a.get(key) is not None and b.get(key) is not None and b[key] >= a[key]:
            return b[key]-a[key]
        return None

    def rate(key, unit=1):
        diff = change(key)
        return diff/(dt*unit) if diff is not None else None

    def amount(key, unit=GIB):
        return b[key]/unit if b.get(key) is not None else None

    cpu = change("host_cpu_s")

    def fraction(key):
        seconds = change(key)
        return 100*seconds/cpu if cpu and seconds is not None else None

    idle, io, steal = (fraction(k) for k in ("idle_s", "iowait_s", "steal_s"))
    busy = max(0, 100-idle-io-steal) if None not in (idle, io, steal) else None
    return dict(**gpu, host_cpu_pct=busy, host_io_wait_pct=io, host_steal_pct=steal,
                sim_cores=rate("sim_cpu_s"), sim_throttled_s_per_s=rate("sim_throttle_s"),
                host_available_gib=amount("avail"), host_unavailable_gib=(b["total"]-b["avail"])/GIB,
                swap_mib=amount("swap", MIB), sim_ram_gib=amount("sim_ram"), sim_active_gib=amount("sim_active"),
                sim_anon_gib=amount("sim_anon"), sim_shm_gib=amount("sim_shm"), sim_file_gib=amount("sim_file"),
                disk_read_mib_s=rate("read", MIB), disk_write_mib_s=rate("write", MIB),
                sim_read_mib_s=rate("sim_read", MIB), sim_write_mib_s=rate("sim_write", MIB),
                disk_busy_pct=rate("busy_ms", 10), disk_free_gib=amount("disk_free"),
                rx_mib_s=rate("rx", MIB), tx_mib_s=rate("tx", MIB), load1=b.get("load1"))


def overlap(trace, lags=(0, 30, 60, 120, 300)):
    """Shift a measured trace. This indicates potential contention, not throughput.

    A repeated trace can correlate strongly with itself. Summing device-busy
    percentages does not model scheduling, shared requests or kernel overlap.
    """
    out = []
    for lag in lags:
        paired = [(r, trace[t-lag]) for t, r in trace.items() if t-lag in trace]
        if not paired:
            continue
        loads = [a[1]+b[1] for a, b in paired if None not in (a[1], b[1])]
        out.append(dict(lag_s=lag, n=len(paired),
                        both_sim=sum(a[0] == b[0] == "simulation" for a, b in paired),
                        both_wait=sum(a[0] == b[0] == "actor_wait" for a, b in paired),
                        different_phases=sum(a[0] != b[0] for a, b in paired),
                        gpu_pairs=len(loads), sum_gpu_over_100=sum(x > 100 for x in loads)))
    return out


def summarize(samples, gpu, steps):
    if len(samples) < 2:
        raise ValueError("Need at least two host samples")
    times = [r[0] for r in gpu]
    trace = {}
    bins = defaultdict(list)
    seconds = defaultdict(float)
    skipped = 0
    matched = 0
    for a, b in zip(samples, samples[1:]):
        dt = b["mono"]-a["mono"]
        if not .5 <= dt <= 1.5 or abs(b["t"]-a["t"]-dt) > .25:
            skipped += 1
            continue
        # GPU timestamp is the sampling instant. Keep it within the CPU interval.
        i = bisect_left(times, a["t"])
        nearest = {}
        if i < len(gpu) and times[i] < b["t"]:
            nearest = gpu[i][1]
            matched += 1
        group = classify(a, b, steps)
        if group in ("simulation", "actor_wait"):
            trace[round(a["mono"]-samples[0]["mono"])] = group, nearest.get("gpu_pct")
        values = interval(a, b, nearest)
        for key in ("sampled", group):
            bins[key].append(values)
            seconds[key] += dt
    phases = {}
    for key, rows in bins.items():
        names = sorted(set().union(*(r.keys() for r in rows)))
        metrics = {name: summary(r.get(name) for r in rows) for name in names}
        phases[key] = dict(intervals=len(rows), elapsed_s=seconds[key], metrics=metrics)
    first, last = samples[0], samples[-1]
    peaks = [s["sim_peak"] for s in samples if s.get("sim_peak") is not None]
    return dict(host_samples=len(samples), matched_gpu_intervals=matched, skipped_intervals=skipped,
                start_utc=datetime.fromtimestamp(first["t"], timezone.utc).isoformat(),
                end_utc=datetime.fromtimestamp(last["t"], timezone.utc).isoformat(),
                first_frame=first["k"], first_request=first["req"], last_frame=last["k"],
                vcpus=first["vcpus"], ram_gib=first["total"]/GIB,
                shifted_single_trace=overlap(trace),
                sim_cgroup_peak_gib=max(peaks)/GIB if peaks else None, phases=phases)


def analyze(run: Path):
    steps = json.loads((run/"launch.json").read_bytes())["steps"]
    samples = [json.loads(line) for line in (run/"performance-samples.jsonl").read_bytes().splitlines()]
    with (run/"performance-gpu.csv").open() as f:
        return summarize(samples, gpu_rows(f), steps)


def save(run: Path):
    """Private post-run reports. A missing auxiliary counter cannot suppress a video."""
    import sys
    from participant.score_first import timing
    for filename, reader in (("performance.json", analyze), ("operator-timing.json", timing.analyze)):
        try:
            data = json.dumps(reader(run), allow_nan=False)
            with (run/filename).open("x") as stream:
                stream.write(data+"\n")
        except Exception as exc:
            print(f"Review {filename} separately ({type(exc).__name__})", file=sys.stderr, flush=True)


if __name__ == "__main__":
    from argparse import ArgumentParser
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("run", type=Path)
    print(json.dumps(analyze(cli.parse_args().run), allow_nan=False))
