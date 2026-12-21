"""One pair only. Check by default. Never submit, push, or restart an earlier run."""
import argparse
import contextlib
import fcntl
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time
from threading import Thread

from .results import BASE, LANES, init_gallery, pair_name, read, snapshot, update, write


def command(base, name, lane):
    return [sys.executable, "-m", "neckline.worker", "--base", str(base),
            "--pair", name, "--lane", lane]


def gpu():
    rows = subprocess.check_output(
        ["nvidia-smi", "--query-gpu=name,memory.used,memory.total", "--format=csv,noheader,nounits"],
        text=True).strip().splitlines()
    if len(rows) != 1:
        raise RuntimeError("Use a single L40 or L40S host")
    model, used, total = (s.strip() for s in rows[0].split(","))
    if model.split()[-1] not in ("L40", "L40S"):
        raise RuntimeError(f"Expected L40 or L40S, found {model}")
    return {"model": model, "used_mib": int(used), "total_mib": int(total)}


def can_overlap(stats):
    # Approximate the cost of a second process. Defer only B on a busy host.
    return 2 * stats["used_mib"] <= .85 * stats["total_mib"]


def check(base, name):
    receipt = read(base / "ready.json")
    if (receipt["seed"], receipt["capture_steps"], receipt["prefix_steps"]) != (18207, 2895, 767):
        raise ValueError("Unexpected replay source")
    if (base / "runs" / name).exists():
        raise FileExistsError(f"Pair {name} already exists. Preserve it and choose a fresh ID.")
    hardware = gpu()
    print(hardware, "Free disk GiB", shutil.disk_usage(base).free // 2**30, flush=True)
    for lane in LANES:
        subprocess.run(command(base, name, lane) + ["--check-only"], check=True)
    return {**hardware, "source": receipt["replay_sha256"], "image": receipt["image_id"]}


def stop(children):
    for proc in children.values():
        if proc.poll() is None:
            proc.send_signal(signal.SIGINT)
    for proc in children.values():
        try:
            proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def run(base, name, hardware, *, serial=False, interval=3, plan=None, guard=None):
    folder = base / "runs" / name
    if plan is not None:
        from .advisor import validate_plan
        validate_plan(plan)
    folder.mkdir(parents=True, exist_ok=False)
    if plan is not None:
        write(folder / "plan.json", plan)
    target = init_gallery(base)
    state = {"started": time.time(), "mode": "serial" if serial else "parallel",
             "lanes": {"A": "queued", "B": "queued"}, "hardware": hardware,
             "code": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()}
    children = {}
    lanes = state["lanes"]

    def publish(final=False):
        write(folder / "pair.json", state)
        row = snapshot(folder, target, state, final=final)
        update(target, row)
        return row

    def launch(key):
        print(f"{name} / {key} starting", flush=True)
        with (folder / f"{key}.log").open("xb") as log:
            argv = command(base, name, key)
            if plan is not None:
                argv.append("--rsi")
            children[key] = subprocess.Popen(argv, stdout=log,
                                             stderr=subprocess.STDOUT, start_new_session=True)
        lanes[key] = "running"
        state[f"start_{key}"] = time.time()

    try:
        if guard:
            guard()
        launch("A")
        while True:
            if guard:
                guard()
            for key, proc in children.items():
                if lanes[key] == "running" and proc.poll() is not None:
                    lanes[key] = "closed" if proc.returncode == 0 and (
                        folder / key / "result.json").is_file() else "error"
                    print(f"{key} / {lanes[key]} / {folder / (key + '.log')}", flush=True)
            if lanes["B"] == "queued":
                if lanes["A"] == "error":
                    lanes["B"] = "skipped"
                elif lanes["A"] == "closed":
                    launch("B")
                elif state["mode"] == "parallel":
                    progress = read(folder / "A/progress.json", {})
                    if progress.get("step", 0) > 0:
                        stats = gpu()
                        state["before_B"] = stats
                        if can_overlap(stats):
                            launch("B")
                        else:
                            state["mode"] = "memory_wait"
                            print("Insufficient parallel VRAM margin. B follows A.", flush=True)
            publish()
            if all(s not in ("running", "queued") for s in lanes.values()):
                break
            time.sleep(interval)
    finally:
        stop(children)
        for key in LANES:
            if lanes[key] in ("running", "queued"):
                lanes[key] = "interrupted"
        state["finished"] = time.time()
        summary = publish(final=True)
        write(folder / "summary.json", summary)
        print(f"{summary['decision']} / {folder / 'summary.json'}", flush=True)
    return 0 if all(s == "closed" for s in lanes.values()) else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, default=BASE)
    parser.add_argument("--pair", type=pair_name, default="n01")
    parser.add_argument("--run", action="store_true", help="Run exactly one new pair")
    parser.add_argument("--serial", action="store_true", help="Use A then B on a busy host")
    parser.add_argument("--init-gallery", action="store_true", help="Only prepare the local site")
    parser.add_argument("--port", type=int, help="Loopback gallery during this run")
    args = parser.parse_args()
    base = args.base.resolve()
    if args.init_gallery:
        if args.run:
            parser.error("Choose --init-gallery or --run")
        print(init_gallery(base))
        return 0
    with contextlib.ExitStack() as stack:
        for key in ("prepare", "pair"):
            lock = stack.enter_context((base / f"{key}.lock").open("a"))
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        hardware = check(base, args.pair)
        if not args.run:
            print("Pair checks passed. No simulator started.")
            return 0
        if args.port:
            from .serve import ThreadingHTTPServer, Viewer
            server = stack.enter_context(ThreadingHTTPServer(("127.0.0.1", args.port), Viewer))
            server.root = init_gallery(base)
            Thread(target=server.serve_forever, daemon=True).start()
            stack.callback(server.shutdown)
            print(f"Live during run: http://127.0.0.1:{args.port}", flush=True)
        return run(base, args.pair, hardware, serial=args.serial)


if __name__ == "__main__":
    sys.exit(main())
