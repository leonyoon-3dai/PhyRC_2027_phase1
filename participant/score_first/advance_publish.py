"""Verify restored left-hand, forearm or elbow practice and stage only its five public camera views.

The local diagnostic stays private. A rejected reset has evidence for the
archive but no actions or gallery item.
"""
import argparse
import fcntl
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from . import advance_trial, approach_publish, publish, wrist_publish
from .check_zip import digest
from .s01_publish import PUBLIC as VIDEO_FIELDS
from .wrist_verify import _canonical, _check, _read


PUBLIC = (*VIDEO_FIELDS, "scored")


def verify(run, *, revision, source_archive, candidate, checkpoint):
    """Bind the exact controller sources, launch, trial and local CP3 result."""
    run = Path(run).absolute()
    launch = _read(run / "launch.json")
    _check(launch["run"] == run.name, "Mismatched practice run")
    advance_trial.verify_source(launch, revision, source_archive, candidate, checkpoint)
    proof = advance_trial.verify(run, candidate, checkpoint, revision)
    diagnostic = proof["diagnostic"]
    active = proof["status"] == "complete"
    _check(proof["practice"] is proof["verified"] is True and diagnostic["leaderboard_eligible"] is False
           and diagnostic["valid"] is active and proof["steps"] == (advance_trial.STEPS if active else 0),
           "Unexpected practice diagnosis")
    return proof


def prepare(run, *, revision, source_archive, candidate, checkpoint):
    """Prepare a verified montage locally. Never replace an existing export."""
    run = Path(run).absolute()
    proof = verify(run, revision=revision, source_archive=source_archive,
                   candidate=candidate, checkpoint=checkpoint)
    _check(proof["status"] == "complete", "A rejected reset has no video")
    launch, trial = _read(run / "launch.json"), _read(run / "trial.json")
    key, steps = run.name, proof["steps"]
    release = f"R{proof['ordinal']}"
    aim = "팔꿈치 접근 연습" if int(launch["variant"][-2:]) < 10 else "한쪽 소매 연습"
    title = f"{release} · {proof['source'].upper()} 복원 · {aim}"
    if launch["kind"] == "left":
        _check(launch["source"] == proof["source"] == "r70" and launch["parent_step"] == 420,
               "Expected the R70 left-hand pose at 21 seconds")
        side = "왼쪽" if int(launch["variant"][-2:]) % 2 == 0 else "오른쪽"
        title = f"{release} · R70 21초 왼손 지지 · {side} 소매 연습"
    special = {"advance-30": "집게 이동량 보정", "advance-31": "왼손 안쪽 재파지",
               "advance-32": "R88 진입 후 몸판 장력 완화", "advance-33": "두 손목 사이 몸판 재파지"}
    if launch["variant"] in special:
        title = f"{release} · {proof['source'].upper()} 복원 · {special[launch['variant']]}"
    row = dict(id=key, run=key, seed=18207, title=title, release=release,
               ordinal=proof["ordinal"], model=proof["model"], variant=proof["variant"],
               source=proof["source"], kind=launch["kind"], parent=launch["parent"],
               parent_step=launch["parent_step"], branch="approach", branch_status="complete",
               steps=steps, sim_s=steps/20, elapsed_s=trial["elapsed_s"], wall_s=trial["wall_s"],
               finished_kst=trial["finished_kst"], code=revision, zip_sha256=proof["zip_sha256"],
               launch_sha256=trial["launch_sha256"], completion_sha256=trial["completion_sha256"],
               trace_sha256=trial["trace_sha256"], trial_sha256=digest(run / "trial.json"),
               score_sha256=proof["score_sha256"], verified=True, scored=False,
               raw_points=None, first_sleeve_points=None, success=None, result_sha256=None, valid=None,
               video=f"media/{key}.mp4")
    out = run / "publication"
    video, poster = out / row["video"], out / f"media/{key}-poster.jpg"
    if out.exists():
        _check({p.name for p in out.iterdir()} == {"row.json", "media"}
               and {p.name for p in (out / "media").iterdir()} == {video.name, poster.name},
               "Unexpected practice publication contents")
        row.update(publish.verify(video, poster, steps//4+1))
        _check(_canonical(_read(out / "row.json")) == _canonical(row), "Changed practice export")
    else:
        frames = list(wrist_publish._frames(run, steps))
        with TemporaryDirectory(dir=run) as folder:
            temp = Path(folder) / "publication"
            (temp / "media").mkdir(parents=True)
            movie, cover = temp / row["video"], temp / "media" / poster.name
            approach_publish._render(frames, movie, cover, dict(row, diagnostic_label="정책 연습 · 로컬 진단"))
            row.update(publish.verify(movie, cover, len(frames)))
            (temp / "row.json").write_text(json.dumps(row, ensure_ascii=False, allow_nan=False, indent=2)+"\n")
            temp.rename(out)
    return row, video, poster


def stage(run, *, gallery, **evidence):
    """Merge one accepted practice under the directory lock shared with lane B."""
    row, video, poster = prepare(run, **evidence)
    item = {k: row[k] for k in PUBLIC}
    gallery = Path(gallery).absolute()
    media, index = gallery / "media", gallery / "policy.json"
    _check(media.resolve() == media and media.is_dir() and index.is_file() and not index.is_symlink(),
           "Missing or linked gallery")
    files = [(src, media / src.name, row[key])
             for src, key in ((video, "video_sha256"), (poster, "poster_sha256"))]
    fd = os.open(gallery, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        data = _read(index)
        prior = [r for r in data["runs"] if r["id"] == item["id"]]
        if prior:
            _check(_canonical(prior) == _canonical([item]) and all(
                path.is_file() and not path.is_symlink() and digest(path) == sha
                for _, path, sha in files), "Conflicting prior practice")
            return item
        with TemporaryDirectory(dir=gallery) as folder:
            temp = Path(folder)
            for src, target, sha in files:
                _check(not target.exists() and not target.is_symlink(), "Existing gallery media")
                shutil.copyfile(src, temp / src.name)
                _check(digest(temp / src.name) == sha, "Changed practice gallery copy")
            data["runs"].append(item)
            replacement = temp / index.name
            replacement.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2)+"\n")
            added = []
            try:
                for src, target, _ in files:
                    os.link(temp / src.name, target)
                    added.append(target)
                os.replace(replacement, index)
            except OSError:
                for path in added:
                    path.unlink()
                raise
    finally:
        os.close(fd)
    return item


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("verify", "prepare", "stage"))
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
    if mode == "stage":
        stage(gallery=gallery, **args)
    elif mode == "prepare":
        prepare(**args)
    else:
        verify(**args)
    print(args["run"].name, mode, "verified")


if __name__ == "__main__":
    main()
