"""Verify one S01 reset run, render locally and optionally stage its compact gallery entry.

Both prepare and stage require the same launch evidence. Stage takes the gallery
directory, writes only policy.json and the two public media files, and does no Git
or network operations. Acquisition metrics remain in RUN/publication/row.json.
"""
import argparse
from datetime import datetime, timedelta
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from . import offline_publish, offline_trial, publish, s01_trial
from .check_zip import digest
from .wrist_verify import _canonical, _check, _read, _seconds


PUBLIC = ("id", "seed", "sim_s", "video", "video_sha256", "poster_sha256", "finished_kst")


def _stages(log, steps):
    """Report only logged controller milestones. These do not award CP3 points."""
    stages = {}
    with log.open("rb") as stream:
        for line in stream:
            if not line.startswith(b"WristStage "):
                continue
            event = json.loads(line.removeprefix(b"WristStage "), object_pairs_hook=offline_trial._unique)
            step, kind = event["step"], event["stage"]
            _check(type(step) is int and 0 <= step < steps and kind in ("left", "candidate", "wrists", "elbows"),
                   "Unexpected S01 controller milestone")
            if kind == "wrists":
                _check(event["hold_intervals"] >= 10, "Insufficient simultaneous support")
            if kind == "elbows":
                _check("wrists" in stages and stages["wrists"] < step/20, "Missing prior wrist support")
            stages.setdefault(kind, step/20)
    return stages


def _frames(run, steps):
    """Bind cached media to all five public camera views, including the terminal frame."""
    frames = run / "result/frames"
    _check(not frames.is_symlink(), "Linked public frames")
    hashes = hashlib.sha256()
    for step in range(0, steps+1, publish.FRAME_STRIDE):
        frame = frames / f"{step:04d}.jpg"
        _check(frame.is_file() and not frame.is_symlink(), "Missing or linked public frame")
        hashes.update(bytes.fromhex(digest(frame)))
    return hashes.hexdigest()


def prepare(run, *, revision, source_archive, candidate, checkpoint):
    """Bind the CP3 score, timing, controller stages and public montage to the same execution."""
    launch = _read(run / "launch.json")
    s01_trial.verify_source(launch, revision, source_archive, candidate, checkpoint)
    report = s01_trial.verify(run, candidate, checkpoint, revision)
    trial = _read(run / "trial.json")
    seed, steps = launch["seed"], launch["steps"]
    _check(launch["release"] == "S01" and launch["run"] == run.name and s01_trial.STEPS.get(seed) == steps
           and report["valid"] is True and trial["complete"] is True and trial["steps"] == steps,
           "Expected a completed S01 development trial")
    start, end = (datetime.fromisoformat(t) for t in (launch["started_kst"], trial["finished_kst"]))
    _check(start.utcoffset() == end.utcoffset() == timedelta(hours=9) and end >= start,
           "Inconsistent S01 completion time")
    key = f"s01-{seed}"
    title = "S01 · 파지부터 팔꿈치 방향 착의 시도" if seed == 18207 else "S01 · 양쪽 파지 확인"
    pickup = report["score_items"]["pickup"]
    row = dict(id=key, run=run.name, title=title, seed=seed, sim_s=steps/20,
               finished_kst=trial["finished_kst"], valid=True, video=f"media/{key}.mp4",
               code=revision, zip_sha256=launch["zip_sha256"], result_sha256=report["result_sha256"],
               raw_points=report["raw_points"], success=report["success"], final_score=report["final_score"],
               pickup_points=pickup["points"], pickup_s=pickup["achieved_at_episode_s"],
               first_sleeve_points=report["score_items"]["first_sleeve"]["points"],
               wall_s=_seconds(trial["wall_s"]), inference_total_s=_seconds(report["inference_total_s"]),
               controller_stages_s=_stages(run / "sim.log", steps), frames_sha256=_frames(run, steps))
    out = run / "publication"
    _check(not any(p.is_symlink() for p in (out, out/"row.json", out/"media", out/row["video"],
                                             out/f"media/{key}-poster.jpg")), "Linked S01 publication")
    return offline_publish.render_publication(run, row, steps)


def stage(run, *, gallery, **evidence):
    """Add the verified item exactly once. Never stage private metrics or overwrite media."""
    row, video, poster = prepare(run, **evidence)
    item = {k: row[k] for k in PUBLIC}
    media, index = gallery / "media", gallery / "policy.json"
    _check(media.is_dir() and not media.is_symlink(), "Missing or linked gallery media folder")
    files = [(p, media / p.name, row[k]) for p, k in ((video, "video_sha256"), (poster, "poster_sha256"))]
    fd = os.open(gallery, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        data = _read(index)
        rows = data["runs"]
        prior = [r for r in rows if r["id"] == item["id"]]
        if prior:
            _check(_canonical(prior) == _canonical([item]) and all(
                target.is_file() and not target.is_symlink() and digest(target) == sha
                for _, target, sha in files), "Conflicting prior S01 publication")
            return item
        with TemporaryDirectory(dir=gallery) as folder:
            temp = Path(folder)
            for src, target, sha in files:
                _check(not target.exists() and not target.is_symlink(), "Existing gallery media")
                shutil.copyfile(src, temp / src.name)
                _check(digest(temp / src.name) == sha, "S01 gallery copy mismatch")
            rows.append(item)
            replacement = temp / index.name
            replacement.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2)+"\n")
            added = []
            try:
                for src, target, _ in files:
                    os.link(temp / src.name, target)
                    added.append(target)
                os.replace(replacement, index)
            except OSError:
                for target in added:
                    target.unlink()
                raise
    finally:
        os.close(fd)
    return item


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("prepare", "stage"))
    parser.add_argument("run", type=Path)
    parser.add_argument("--zip", required=True, type=Path, dest="candidate")
    parser.add_argument("--checkpoint", required=True, type=Path)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--source-archive", required=True, type=Path)
    parser.add_argument("--gallery", type=Path)
    args = vars(parser.parse_args(argv))
    mode, gallery = args.pop("mode"), args.pop("gallery")
    if (mode == "stage") != (gallery is not None):
        parser.error("Provide --gallery only for stage")
    row = stage(gallery=gallery, **args) if mode == "stage" else prepare(**args)[0]
    print(row["id"], mode, "verified")


if __name__ == "__main__":
    main()
