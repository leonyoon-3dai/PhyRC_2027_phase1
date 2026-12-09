"""Sample host-wide CPU, memory and NVIDIA counters during the single-GPU pilot."""

import argparse
import csv
import signal
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

import psutil


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--interval", type=float, default=5)
    args = parser.parse_args()
    if args.interval <= 0:
        parser.error("--interval must be positive")
    running = True

    def stop(_signal, _frame):
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    gpu_fields = ("utilization.gpu", "memory.used", "power.draw")
    psutil.cpu_percent()
    with args.output.open("x", newline="", buffering=1) as handle:
        writer = csv.writer(handle)
        writer.writerow(("utc", "cpu_pct", "host_ram_used_gib", "host_ram_available_gib",
                         "gpu_pct", "gpu_memory_mib", "gpu_power_w"))
        while running:
            timestamp = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
            ram = psutil.virtual_memory()
            try:
                response = subprocess.check_output(
                    ["nvidia-smi", "-i", "0", "--query-gpu=" + ",".join(gpu_fields),
                     "--format=csv,noheader,nounits"], timeout=4, text=True)
                gpu = [x.strip() for x in response.strip().split(",")]
            except (OSError, subprocess.SubprocessError):
                gpu = [""] * len(gpu_fields)
            writer.writerow((timestamp, psutil.cpu_percent(),
                             round((ram.total - ram.available) / 2**30, 3),
                             round(ram.available / 2**30, 3), *gpu))
            time.sleep(args.interval)


if __name__ == "__main__":
    main()
