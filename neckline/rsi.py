"""Unattended CP3 research loop, using a frozen controller and bounded experiment search."""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import os
from pathlib import Path
import re
import shutil
import signal
import sys
import time

from . import advisor, pair
from .results import BASE, LANES, init_gallery, read, sha, update, write


class Halt(Exception):
    """An explicit end to the campaign, not a request for operator confirmation."""


class Budget:
    def __init__(self, base, deadline):
        self.base, self.deadline = base, deadline
        self.interrupted = False

    def reason(self):
        if self.interrupted:
            return "interrupted"
        if (self.base / "STOP").exists():
            return "stop_requested"
        if time.time() >= self.deadline:
            return "time_limit"
        if shutil.disk_usage(self.base).free < 2 * 2**30:
            return "low_disk"
        return ""

    def guard(self, new=False):
        reason = self.reason()
        if not reason and new and shutil.disk_usage(self.base).free < 32 * 2**30:
            reason = "low_disk"
        if reason:
            raise Halt(reason)

    def is_set(self):
        return bool(self.reason())

    def wait(self, seconds):
        end = time.monotonic() + seconds
        while not self.is_set():
            delay = end - time.monotonic()
            if delay <= 0:
                return False
            time.sleep(min(delay, .25))
        return True


def number(base):
    used = [int(match[1]) for path in (base / "runs").glob("n*")
            if (match := re.fullmatch(r"n(\d{1,10})", path.name))]
    return max(used, default=0) + 1


def summarize(folder, plan):
    """Recompute the comparison, then keep the ranking local to the scheduler."""
    from .results import compare
    results = {key: read(folder / key / "result.json") for key in LANES}
    row = read(folder / "summary.json")
    verdict = compare(results)["decision"]
    if (row["decision"] != verdict or verdict == "unverified" or
            read(folder / "plan.json") != plan):
        raise ValueError("Pair result does not agree with its plan and observations")
    candidates = []
    record = dict(pair=folder.name, lanes=plan["lanes"], hypothesis=plan["hypothesis"],
                  cue=plan["cue"], observed={})
    for key, r in results.items():
        if (r.get("verified") is not True or r.get("plan_sha256") != sha(folder / "plan.json")
                or r["strategy"] != plan["lanes"][key]
                or r.get("video_sha256") != sha(folder / key / "video.mp4")):
            raise ValueError("Unverified lane or changed evidence")
        record["observed"][key] = {k: r.get(k) for k in
                                   ("reason", "pull_sets", "gain_mm", "travel_mm", "max_decisions")}
        if verdict in ("A", "B", "tie") and r["new_sleeve"] >= 5:
            candidates.append(dict(pair=folder.name, lane=key, points=r["new_sleeve"],
                                   setting=plan["lanes"][key]))
    return row, record, candidates


def goal(hits):
    """Two separate valid comparisons must earn a first sleeve with the same controls."""
    return any(a["pair"] != b["pair"] and a["setting"] == b["setting"]
               for i, a in enumerate(hits) for b in hits[:i])


def run(base, limit, hours, *, interval=3, budget=None):
    if not (1 <= limit <= 48 and .01 <= hours <= 24):
        raise ValueError("Use 1..48 pairs and 0.01..24 hours")
    started = time.time()
    budget = budget or Budget(base, started + hours * 3600)
    root = base / "rsi"
    root.mkdir(mode=0o700, exist_ok=True)
    campaign = root / str(time.time_ns())
    campaign.mkdir(mode=0o700)
    target = init_gallery(base)
    status = dict(status="checking", reason="", pair="", best=None, lesson="", completed=0,
                  limit=limit, started=started, deadline=budget.deadline)
    history, hits = [], []
    plan = advisor.first_plan()

    def publish(stage, reason=""):
        status.update(status=stage, updated=time.time(), reason=reason)
        write(campaign / "status.json", status)
        write(root / "status.json", status)
        doc = read(target / "gallery.json")
        write(target / "gallery.json", dict(doc, rsi=status, updated=status["updated"]))
        print(stage, status["pair"], reason, flush=True)

    def save():
        write(campaign / "memory.json", dict(history=history, hits=hits, next_plan=plan))

    first = number(base)
    blocked = 0
    failure = "preflight_error"
    try:
        publish("checking")
        budget.guard(new=True)
        hardware = pair.check(base, f"n{first:02d}")
        version = advisor.probe(campaign, budget)
        write(campaign / "setup.json", dict(hardware=hardware, cli=version, pid=os.getpid(),
                                            started=started, deadline=budget.deadline))
        for i in range(limit):
            budget.guard(new=True)
            name = f"n{first+i:02d}"
            folder = base / "runs" / name
            status["pair"] = name
            failure = "worker_error"
            publish("running")
            if pair.run(base, name, hardware, interval=interval, plan=plan, guard=budget.guard):
                for k in LANES:
                    progress = read(folder / k / "progress.json", {})
                    if progress.get("reason") in ("max_timeout", "max_error"):
                        failure = "model_error"
                raise RuntimeError(f"Worker failure. Inspect {folder}/A.log and B.log")
            row, record, wins = summarize(folder, plan)
            history.append(record)
            hits.extend(wins)
            best = max(hits, key=lambda h: h["points"], default=None)
            if best:
                status["best"] = {k: best[k] for k in ("pair", "lane", "points")}
            status["completed"] += 1
            blocked = (blocked + 1 if all(not r["max_decisions"]
                                         for r in record["observed"].values()) else 0)
            terminal = ("goal_repeated" if goal(hits) else "prefix_blocked" if blocked >= 2
                        else "pair_limit" if i+1 == limit else "")
            plan = None
            save()
            budget.guard()
            publish("analyzing")
            failure = "model_error"
            review, plan = advisor.review(folder, history, best["setting"] if best else None,
                                          budget, final=bool(terminal))
            record.update(lesson=review["lesson"])
            status.update(lesson=review["lesson"])
            row["review"] = {k: review[k] for k in ("lesson", "hypothesis")}
            write(folder / "summary.json", row)
            update(target, row)
            save()
            if not plan:
                raise Halt(terminal or "no_new_plan")
        raise Halt("pair_limit")
    except (Halt, KeyboardInterrupt) as exc:
        reason = str(exc) if isinstance(exc, Halt) else "interrupted"
        publish("finished" if reason in ("time_limit", "pair_limit", "goal_repeated",
                                         "no_new_plan") else "stopped", reason)
    except Exception:
        if budget.reason():
            publish("finished" if budget.reason() == "time_limit" else "stopped", budget.reason())
        else:
            publish("error", failure)
            raise
    return status


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, default=BASE)
    parser.add_argument("--hours", type=float, default=8)
    parser.add_argument("--pairs", type=int, default=12)
    parser.add_argument("--port", type=int, default=8770)
    args = parser.parse_args(argv)
    base = args.base.resolve(strict=True)
    from .serve import ThreadingHTTPServer, Viewer
    from threading import Thread
    with contextlib.ExitStack() as stack:
        for key in ("prepare", "pair"):
            lock = stack.enter_context((base / f"{key}.lock").open("a"))
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if os.environ.get("NECKLINE_SUPERVISED") != "1":
            server = stack.enter_context(ThreadingHTTPServer(("127.0.0.1", args.port), Viewer))
            server.root = init_gallery(base)
            Thread(target=server.serve_forever, daemon=True).start()
            stack.callback(server.shutdown)
        deadline = time.time() + args.hours * 3600
        if os.environ.get("NECKLINE_SUPERVISED") == "1":
            deadline = min(deadline, float(os.environ["NECKLINE_DEADLINE"]))
        budget = Budget(base, deadline)
        def interrupt(*_):
            budget.interrupted = True
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, interrupt)
        print(f"Loopback only http://127.0.0.1:{args.port}/", flush=True)
        status = run(base, args.pairs, args.hours, budget=budget)
        return 0 if status["status"] == "finished" else 1


if __name__ == "__main__":
    sys.exit(main())
