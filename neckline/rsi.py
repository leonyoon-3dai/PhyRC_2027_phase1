"""Unattended CP3 research loop, using a frozen controller and bounded experiment search."""
from __future__ import annotations

import argparse
import contextlib
import fcntl
from itertools import count
import os
from pathlib import Path
import re
import shutil
import signal
import sys
import time

from . import advisor, lineage, pair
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
        if self.deadline is not None and time.time() >= self.deadline:
            return "time_limit"
        if shutil.disk_usage(self.base).free < 2 * 2**30:
            return "low_disk"
        return ""

    def guard(self, new=False, prefix=0):
        reason = self.reason()
        # Reserve both RGB-D traces and an overhead margin as prefixes grow.
        reserve = max(32 * 2**30, (prefix+1201) * 2 * 3_200_000)
        if not reason and new and shutil.disk_usage(self.base).free < reserve:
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
    if "parent" in plan:
        record.update(objective=plan["objective"], from_trial=ref_of(plan["parent"]))
    for key, r in results.items():
        if (r.get("verified") is not True or r.get("plan_sha256") != sha(folder / "plan.json")
                or r["strategy"] != plan["lanes"][key]
                or r.get("video_sha256") != sha(folder / key / "video.mp4")):
            raise ValueError("Unverified lane or changed evidence")
        record["observed"][key] = {k: r.get(k) for k in
                                   ("reason", "pull_sets", "gain_mm", "travel_mm", "max_decisions")}
        if r.get("prefix"):
            if (r["prefix"]["pair"], r["prefix"]["lane"]) != (folder.name, key):
                raise ValueError("Branch belongs to a different lane")
            candidates.append(lineage.candidate(folder.parents[1], r["prefix"]))
    return row, record, candidates


def ref_of(parent):
    return {k: parent[k] for k in ("pair", "lane")}


def rank(hit):
    return (hit["points"], "second_sleeve" in hit["items"], "neck" in hit["items"],
            -hit["parent"]["step"])


def route(hit, history):
    if not hit:
        return None
    count = sum(h.get("from_trial") == ref_of(hit["parent"]) for h in history)
    return lineage.objective(hit["items"], hit["first_arm"], count)


def restart(base, source):
    """Recover a verified handoff even if the previous night ended during review."""
    saved = read(base / "rsi" / "leader.json", {})
    if not saved:
        return None, advisor.first_plan(), []
    if saved["source"] != source:
        raise ValueError("The saved branch uses a different initial replay")
    best = lineage.candidate(base, saved["parent"])
    history = saved["history"][-48:]
    pending = saved.get("next_plan")
    if pending and pending.get("parent") == best["parent"]:
        advisor.validate_plan(pending)
        if pending["objective"] != route(best, history):
            raise ValueError("Wrong next objective")
        return best, pending, history
    target = route(best, history)
    if not target:
        return best, None, history
    # The last review may have timed out. Use one bounded comparison from
    # the saved posture until the next Ultra review.
    a = best["setting"]
    b = dict(a, angle="flat" if a["angle"] != "flat" else "down")
    plan = dict(lanes=dict(A=a, B=b), parent=best["parent"], objective=target,
                hypothesis="저장한 자세를 재현한 뒤 다음 착의 동작의 방향 비교",
                lesson="", cue="support")
    return best, plan, history


def run(base, limit, hours, *, interval=3, budget=None):
    continuous = limit == hours == 0
    if not continuous and not (1 <= limit <= 48 and .01 <= hours <= 24):
        raise ValueError("Use 1..48 pairs and 0.01..24 hours")
    started = time.time()
    budget = budget or Budget(base, None if continuous else started + hours * 3600)
    root = base / "rsi"
    root.mkdir(mode=0o700, exist_ok=True)
    campaign = root / str(time.time_ns())
    campaign.mkdir(mode=0o700)
    site = init_gallery(base)
    status = dict(status="checking", reason="", pair="", best=None, lesson="", completed=0,
                  limit=limit, started=started, deadline=budget.deadline)
    history, hits = [], []
    plan = advisor.first_plan()

    def publish(stage, reason=""):
        status.update(status=stage, updated=time.time(), reason=reason)
        write(campaign / "status.json", status)
        write(root / "status.json", status)
        doc = read(site / "gallery.json")
        write(site / "gallery.json", dict(doc, rsi=status, updated=status["updated"]))
        print(stage, status["pair"], reason, flush=True)

    def save():
        memory = dict(history=history, hits=hits, next_plan=plan)
        write(campaign / "memory.json", memory)
        if continuous:
            write(root / "continuous.json", dict(memory, source=hardware.get("source"),
                                                 blocked=blocked, completed=status["completed"]))
        if best:
            write(root / "leader.json", dict(parent=best["parent"], history=history[-48:],
                                              source=hardware.get("source"), next_plan=plan))

    first = number(base)
    blocked = 0
    failure = "preflight_error"
    try:
        publish("checking")
        budget.guard(new=True)
        hardware = pair.check(base, f"n{first:02d}")
        saved = read(root / "continuous.json", {}) if continuous else {}
        if saved:
            if saved["source"] != hardware.get("source"):
                raise ValueError("Continuous run has a different replay source")
            hits = [lineage.candidate(base, h["parent"]) for h in saved["hits"]]
            best = max(hits, key=rank, default=None)
            history, blocked = saved["history"], saved["blocked"]
            status["completed"] = saved["completed"]
            plan = saved["next_plan"]
            if plan:
                advisor.validate_plan(plan)
                if plan.get("parent"):
                    parent_hit = lineage.candidate(base, plan["parent"])
                    if plan["objective"] != route(parent_hit, history):
                        raise ValueError("Wrong saved objective")
            else:
                _, plan, _ = restart(base, hardware.get("source"))
        else:
            best, plan, history = restart(base, hardware.get("source"))
            if best:
                hits.append(best)
        if continuous and plan is None:
            plan = advisor.first_plan()
        if best:
            status["best"] = {k: best[k] for k in ("pair", "lane", "points")}
            if plan is None:
                raise Halt("all_awards")
        version = advisor.probe(campaign, budget)
        write(campaign / "setup.json", dict(hardware=hardware, cli=version, pid=os.getpid(),
                                            started=started, deadline=budget.deadline))
        for i in count() if continuous else range(limit):
            budget.guard(new=True, prefix=plan.get("parent", {}).get("step", 0))
            status["objective"] = plan.get("objective")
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
            best = max(hits, key=rank, default=None)
            if best:
                status["best"] = {k: best[k] for k in ("pair", "lane", "points")}
            status["completed"] += 1
            # One peer can supply a verified branch even if its partner failed.
            # Keep the strongest trajectory when a continuation makes no progress.
            blocked = (blocked + 1 if not wins and all(not r["max_decisions"]
                                         for r in record["observed"].values()) else 0)
            # At full credit keep the record, then independently retest the
            # last missing milestone from the strongest earlier prefix.
            eligible = [h for h in hits if h["points"] < lineage.TOTAL] if continuous else hits
            target_hit = max(eligible, key=rank, default=None)
            if best and blocked >= 2 and plan.get("parent"):
                # Try a different verified seed if this one can no longer be replayed.
                others = [h for h in eligible if h["parent"] != plan["parent"]]
                # If there is no alternate prefix, generate a fresh first
                # sleeve experiment without discarding the previous high score.
                target_hit = max(others, key=rank, default=None)
                blocked = 0
            target = route(target_hit, history)
            complete = best and best["points"] == lineage.TOTAL
            terminal = "" if continuous else ("all_awards" if complete else "prefix_blocked" if blocked >= 2
                        else "pair_limit" if i+1 == limit else "")
            plan = None
            save()
            budget.guard()
            publish("analyzing")
            failure = "model_error"
            review, plan = advisor.review(folder, history, target_hit["setting"] if target_hit else None,
                                          budget, final=terminal in ("all_awards", "prefix_blocked"),
                                          continuous=continuous,
                                          parent=target_hit["parent"] if target_hit else None,
                                          objective=target)
            record.update(lesson=review["lesson"])
            status.update(lesson=review["lesson"])
            row["review"] = {k: review[k] for k in ("lesson", "hypothesis")}
            write(folder / "summary.json", row)
            update(site, row)
            save()
            if terminal or not plan:
                raise Halt(terminal or "no_new_plan")
        raise Halt("pair_limit")
    except (Halt, KeyboardInterrupt) as exc:
        reason = str(exc) if isinstance(exc, Halt) else "interrupted"
        publish("finished" if reason in ("time_limit", "pair_limit", "all_awards",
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
        deadline = time.time() + args.hours * 3600 if args.hours else None
        if deadline is not None and os.environ.get("NECKLINE_SUPERVISED") == "1":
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
