"""A host snapshot for the observatory. CPU percentages use successive samples."""
import os
from pathlib import Path
import shutil


def available_cpus(proc, cgroup):
    try:
        affinity = len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        affinity = os.cpu_count()
    limits = [float(affinity)] if affinity else []
    # A process can be limited by its own cgroup or any ancestor. Container cgroup
    # namespaces may map the current group directly to the mount root.
    paths = [cgroup]
    try:
        unified = next(line[3:] for line in (proc / 'self/cgroup').read_text().splitlines()
                       if line.startswith('0::'))
        parts = Path(unified).parts
        if '..' not in parts:
            current = cgroup / unified.lstrip('/')
            while current != cgroup:
                paths.append(current)
                current = current.parent
    except (OSError, StopIteration):
        pass
    for path in paths:
        try:
            quota, period = (path / 'cpu.max').read_text().split()
            if quota != 'max' and int(quota) > 0 and int(period) > 0:
                limits.append(int(quota) / int(period))
        except (OSError, ValueError):
            pass
    return min(limits) if limits else None


def snapshot(workspace, previous=None, *, proc=Path('/proc'), cgroup=Path('/sys/fs/cgroup')):
    cpu = None
    busy = iowait = None
    try:
        fields = (proc / 'stat').read_text().splitlines()[0].split()
        if fields[0] == 'cpu' and len(fields) >= 6:
            # guest and guest_nice are already included in user and nice.
            ticks = [int(v) for v in fields[1:9]]
            cpu = (sum(ticks), ticks[3], ticks[4])
        if previous is not None and cpu is not None:
            elapsed, idle, waiting = (new - old for new, old in zip(cpu, previous))
            if elapsed > 0 and idle >= 0 and waiting >= 0 and idle + waiting <= elapsed:
                busy = round(100 * (elapsed - idle - waiting) / elapsed, 2)
                iowait = round(100 * waiting / elapsed, 2)
    except (OSError, IndexError, ValueError):
        pass
    memory = {}
    try:
        for line in (proc / 'meminfo').read_text().splitlines():
            key, _, value = line.partition(':')
            if key in ('MemAvailable', 'MemTotal'):
                magnitude, units = value.split()
                if units == 'kB':
                    memory[key] = int(magnitude) * 1024
    except (OSError, ValueError):
        pass
    try:
        loads = os.getloadavg()
    except (AttributeError, OSError):
        loads = (None, None, None)
    try:
        disk = shutil.disk_usage(workspace)
    except OSError:
        disk = None
    host = dict(
        cpu_busy_pct=busy,
        cpu_iowait_pct=iowait,
        load_1m=loads[0],
        load_5m=loads[1],
        load_15m=loads[2],
        allocated_vcpus=available_cpus(proc, cgroup),
        ram_available_bytes=memory.get('MemAvailable'),
        ram_total_bytes=memory.get('MemTotal'),
        workspace_free_bytes=disk.free if disk else None,
        workspace_total_bytes=disk.total if disk else None,
    )
    return host, cpu
