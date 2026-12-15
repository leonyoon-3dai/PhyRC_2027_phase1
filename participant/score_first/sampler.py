"""Best-effort host telemetry for a single operator pilot on Linux."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from threading import Event, Thread
import time


PROC = Path("/proc")
CGROUP = Path("/sys/fs/cgroup")
DEV_BLOCK = Path("/sys/dev/block")
GPU_QUERY = ("timestamp,memory.used,memory.free,utilization.gpu,utilization.memory,"
             "power.draw,temperature.gpu,clocks.sm,clocks.mem,pstate")


def _notice(message, error=None):
    # Paths, arguments and exception text may contain private data.
    detail = f" ({type(error).__name__})" if error else ""
    print(f"Performance sampler {message}{detail}", file=sys.stderr, flush=True)


def _container(name):
    runner = ("approach_sim.py" if name.startswith("approach-") else
              "wrist_sim.py" if name.startswith("wrist-") else "pilot.py")
    target = f"/project/participant/{name}/{runner}".encode()
    for proc in PROC.glob("[0-9]*"):
        try:
            if (proc/"comm").read_bytes().strip() != b"python.sh":
                continue
            if target not in (proc/"cmdline").read_bytes().split(b"\0"):
                continue
            for line in (proc/"cgroup").read_text().splitlines():
                if line.startswith("0::/"):
                    path = Path(line[4:])
                    if path.parts and not path.is_absolute() and ".." not in path.parts:
                        return CGROUP/path
        except OSError:
            # Other processes can be unreadable or exit during the scan.
            continue
    return None


def _devices(output):
    dev = output.stat().st_dev
    disk = (DEV_BLOCK/f"{os.major(dev)}:{os.minor(dev)}").resolve()
    if (disk/"partition").exists():
        disk = disk.parent
    routes = (r.split() for r in _optional_lines(PROC/"net/route")[1:])
    net = next((r[0] for r in routes if r[1] == "00000000"), "eth0")
    return disk.name, net


def _optional_lines(path):
    try:
        return path.read_text().splitlines()
    except FileNotFoundError:
        return []


def _host(output, disk, net):
    lines = (PROC/"stat").read_text().splitlines()
    cpu = [int(v) for v in lines[0].split()[1:9]]  # guest ticks already included in user/nice
    hz = os.sysconf("SC_CLK_TCK")
    mem = {k.rstrip(":"): int(v)*1024 for k, v, *_ in
           (line.split() for line in (PROC/"meminfo").read_text().splitlines())}
    devices = (line.split() for line in _optional_lines(PROC/"diskstats"))
    io = next((d for d in devices if d[2] == disk), None)
    interfaces = (line.split(":", 1) for line in _optional_lines(PROC/"net/dev")[2:])
    nic = next((values.split() for name, values in interfaces if name.strip() == net), None)
    # Linux diskstats reports sectors of 512 bytes even on 4K drives.
    return dict(vcpus=sum(line.startswith("cpu") for line in lines)-1,
                host_cpu_s=sum(cpu)/hz, idle_s=cpu[3]/hz, iowait_s=cpu[4]/hz, steal_s=cpu[7]/hz,
                total=mem["MemTotal"], avail=mem["MemAvailable"], swap=mem["SwapTotal"]-mem["SwapFree"],
                read=int(io[5])*512 if io else None, write=int(io[9])*512 if io else None,
                busy_ms=int(io[12]) if io else None, rx=int(nic[0]) if nic else None,
                tx=int(nic[8]) if nic else None, disk_free=shutil.disk_usage(output).free,
                load1=os.getloadavg()[0], ctx_switch=next(int(line.split()[1]) for line in lines
                                                        if line.startswith("ctxt ")))


def _sim(group):
    def counters(name):
        return {k: int(v) for k, v in (line.split() for line in (group/name).read_text().splitlines())}

    cpu = counters("cpu.stat")
    mem = counters("memory.stat")
    ram = int((group/"memory.current").read_text())
    peak = group/"memory.peak"
    throttle = cpu.get("throttled_usec")
    io = group/"io.stat"
    read = write = None
    if io.exists():
        devices = [dict(field.split("=") for field in line.split()[1:])
                   for line in io.read_text().splitlines()]
        read = sum(int(d.get("rbytes", 0)) for d in devices)
        write = sum(int(d.get("wbytes", 0)) for d in devices)
    return dict(sim_cpu_s=cpu["usage_usec"]/1e6,
                sim_throttle_s=throttle/1e6 if throttle is not None else None,
                sim_ram=ram, sim_peak=int(peak.read_text()) if peak.exists() else None,
                sim_anon=mem["anon"], sim_file=mem["file"], sim_shm=mem["shmem"],
                sim_active=ram-mem.get("inactive_file", 0), sim_read=read, sim_write=write)


def _progress(run, port):
    # Only directory entries. Neither images nor request/response contents are inputs.
    frames = (run/"result/frames").glob("[0-9][0-9][0-9][0-9].jpg")
    mailbox = os.listdir(port)
    return dict(k=max((int(f.stem) for f in frames), default=-1),
                req=max((int(n[:4]) for n in mailbox if re.fullmatch(r"[0-9]{4}\.npz", n)), default=-1),
                replies=sum(bool(re.fullmatch(r"[0-9]{4}\.json", n)) for n in mailbox))


def _collect(run, entry, output, stop):
    try:
        token = (entry/"port.txt").read_text().strip()
        if not re.fullmatch("[0-9a-f]{32}", token):
            raise ValueError("Invalid port")
        port = output/("v9port-"+token)
        devices = _devices(output)
        group = None
        with (run/"performance-samples.jsonl").open("x", buffering=1) as stream:
            deadline = time.monotonic()
            while not stop.is_set():
                first = group is None
                if first:
                    group = _container(run.name)
                if group is not None:
                    try:
                        row = dict(t=time.time(), mono=time.monotonic(), **_progress(run, port),
                                   **_host(output, *devices), **_sim(group))
                    except FileNotFoundError:
                        if not group.exists():  # The simulator exited between samples.
                            return
                        raise
                    if first:
                        missing = [k for k, v in row.items() if v is None and k != "sim_peak"]
                        if missing:
                            _notice("missing counters " + ", ".join(missing))
                    print(json.dumps(row, separators=(",", ":")), file=stream)
                deadline += 1
                stop.wait(max(0, deadline-time.monotonic()))
            if group is None:
                _notice("could not locate simulator cgroup")
    except Exception as error:
        _notice("stopped collecting host data", error)


def _start_gpu(run):
    with (run/"performance-gpu.csv").open("x") as stream:
        return subprocess.Popen(
            ["stdbuf", "-oL", "nvidia-smi", "-i", "0", "--query-gpu="+GPU_QUERY,
             "--format=csv,nounits", "-l", "1"],
            stdout=stream, stderr=subprocess.DEVNULL, env=dict(os.environ, TZ="UTC"))


def _stop_gpu(proc):
    if proc.poll() is not None:
        _notice("GPU collection exited early")
        return
    proc.terminate()
    try:
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=3)
        _notice("GPU collection required forced shutdown")


@contextmanager
def monitor(run: Path, entry: Path, output: Path):
    """Wrap simulate inside actor_service. Telemetry must never mask pilot failures."""
    stop = Event()
    worker = Thread(target=_collect, args=(run, entry, output, stop), daemon=True)
    gpu = None
    try:
        gpu = _start_gpu(run)
    except Exception as error:
        _notice("could not start GPU collection", error)
    try:
        worker.start()
    except Exception as error:
        _notice("could not start host collection", error)
    try:
        yield
    finally:
        stop.set()
        if gpu is not None:
            try:
                _stop_gpu(gpu)
            except Exception as error:
                _notice("could not stop GPU collection", error)
        if worker.is_alive():
            worker.join(timeout=3)
            if worker.is_alive():
                _notice("host collection shutdown timed out")
