"""Stage one completed policy practice, keeping any local diagnosis separate.

python -m participant.score_first.approach_publish RUN

Only RUN/publication is created. Gallery merging is a separate operation.
"""
import argparse
from datetime import datetime, timedelta
from functools import lru_cache
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

import h5py
from PIL import Image, ImageDraw, ImageFont

from participant.table_pickup_pilot import eval_isaac as pilot
from . import publish, wrist_publish, wrist_slot, wrist_verify
from .approach_sim import MEASURED, horizon, verify_reviews
from .check_zip import digest
from .v9_host import _observation


START = {"before-entry": "손목 진입 직전", "after-turn": "회전 직후"}


def _finished(run, launch, end, hashes):
    started = datetime.fromisoformat(launch["started_kst"])
    if started.utcoffset() != timedelta(hours=9):
        raise ValueError("Invalid KST launch")
    elapsed = wrist_verify._seconds(end["elapsed_s"])
    path = run/"trial.json"
    if "purpose" not in launch and not path.exists() and not path.is_symlink():
        return started + timedelta(seconds=elapsed)
    # A host reservation must be closed successfully, even when the simulator
    # has already written a complete trace and its final frame.
    trial = wrist_verify._read(path)
    finished = datetime.fromisoformat(trial["finished_kst"])
    if (launch["purpose"] != "development-approach" or launch["cp3"] != wrist_slot.CP3
            or launch["steps"] != horizon(launch["variant"]) or trial["complete"] is not True
            or any(trial.get(k) != value for k, value in hashes.items())
            or wrist_verify._canonical({k: trial[k] for k in end}) != wrist_verify._canonical(end)
            or finished.utcoffset() != timedelta(hours=9) or finished < started
            or wrist_verify._seconds(trial["wall_s"]) < elapsed):
        raise ValueError("Inconsistent host practice record")
    return finished


def _row(run):
    launch_path, end_path = run/"launch.json", run/"result/completion.json"
    launch, end = wrist_verify._read(launch_path), wrist_verify._read(end_path)
    kind, variant, parent_step = launch["kind"], launch["variant"], launch["parent_step"]
    if (not re.fullmatch("approach-[0-9a-f]{12}", run.name) or launch["run"] != run.name
            or not re.fullmatch("dev18207_[0-9a-f]{12}", launch["parent"])
            or kind not in START or not isinstance(variant, str) or not variant.strip()
            or type(parent_step) is not int or not 80 < parent_step <= 3000
            or not re.fullmatch("[0-9a-f]{40}", launch["code"])
            or any(not re.fullmatch("[0-9a-f]{64}", launch[key])
                   for key in ("receipt_sha256", "reference_sha256", "zip_sha256"))):
        raise ValueError("Invalid policy practice launch")
    extra = {}
    if variant in MEASURED or "ordinal" in launch:
        from .measured_trial import LABELS, validate
        comparison = validate(launch, practice=True)
        title = f"R{comparison.ordinal} · {LABELS[comparison.model]} · 손목 진입 연습"
        if variant.startswith("bridge-carry"):
            title = f"R{comparison.ordinal} · RGB-D + MLP · 팔꿈치 접근 연습"
        extra = dict(ordinal=comparison.ordinal, model=comparison.model)
    else:
        title = f"정책 연습 · {START[kind]}부터 {end['steps']//20}초"
    steps = end["steps"]
    if (end["status"] != "complete" or end["check"]["accepted"] is not True
            or type(steps) is not int or not 0 < steps <= horizon(variant)
            or end["sim_s"] != steps/20 or not isinstance(end["summary"], dict)):
        raise ValueError("Expected a completed, accepted policy practice")
    trace = wrist_publish._file(run/"result/rgbd.hdf5")
    hashes = dict(launch_sha256=digest(launch_path), completion_sha256=digest(end_path), trace_sha256=digest(trace))
    finished = _finished(run, launch, end, hashes)
    with h5py.File(trace, "r") as file:
        fields, _ = wrist_verify._trace(file, steps, horizon(variant))
        verify_reviews(pilot, launch, end, fields["gripper_close_command"])
        for i in range(steps+1):
            obs = _observation({key: field[i] for key, field in fields.items()})
        if wrist_slot.obs_hash(obs) != end["observation_sha256"]:
            raise ValueError("Final public observation differs")

    # Keep the restore diagnostics and policy telemetry private.
    return dict(id=run.name, run=run.name, seed=18207, title=title, **extra,
                video=f"media/{run.name}.mp4", verified=True, scored=False, valid=None,
                raw_points=None, first_sleeve_points=None, success=None, result_sha256=None,
                branch="approach", branch_status="complete", kind=kind, variant=variant,
                parent=launch["parent"], parent_step=parent_step, steps=steps, sim_s=steps/20,
                elapsed_s=end["elapsed_s"], finished_kst=finished.isoformat(), code=launch["code"],
                zip_sha256=launch["zip_sha256"], receipt_sha256=launch["receipt_sha256"],
                reference_sha256=launch["reference_sha256"], **hashes)


def _render(frames, video, poster, row):
    """Use the gallery's camera layout and clock, with a restored-start caption."""
    back, text, mint, muted = "#112134", "#f6fbff", "#73ebd2", "#a0bad0"
    canvas = Image.new("RGB", publish.SIZE, back)
    draw = ImageDraw.Draw(canvas)

    @lru_cache
    def font(size):
        face = ImageFont.truetype(str(publish.FONT), size)
        if publish.FONT.name == "phyrc-NotoSansKR.ttf":
            face.set_variation_by_axes([600])
        return face

    def label(x, y, value, size=17, fill=text):
        draw.text((x, y), value, font=font(size), fill=fill, anchor="lt")

    draw.rectangle((8, 11, 76, 45), fill=mint)
    label(22, 19, "CP3", 21, back)
    label(90, 15, row["title"], 21)
    label(582, 18, "공개 영상   /   3배속", fill=mint)
    draw.line((8, 54, 760, 54), fill="#40546a")
    for _, x, y, name in publish.VIEWS:
        label(x+7, y-25, name, fill=muted)
    label(20, 367, "개발 배치  18207", 21)
    source = f"원본 {row['parent_step']/20:g}초에서 복원"
    if row["variant"].startswith("bridge-carry"):
        source = "R70 왼손 지지 21초 복원" if row["parent_step"] == 420 else "R12 손목 앞 44.2초 복원"
    label(20, 401, source, fill=muted)
    label(20, 431, row.get("diagnostic_label", "정책 연습 · 채점 없음"), 17, mint)
    draw.line((20, 463, 227, 463), fill="#40546a")
    label(20, 483, "연습 경과 시간", fill=muted)
    label(20, 580, "카메라 5대   ·   5 Hz", fill=muted)
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", "768x624", "-r", "15", "-i", "-", "-an", "-c:v", "libx264",
           "-crf", "20", "-threads", "4", "-pix_fmt", "yuv420p", "-movflags", "+faststart", video]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as pipe:
        for i, (step, jpeg) in enumerate(frames):
            with Image.open(BytesIO(jpeg)) as strip:
                for view, x, y, _ in publish.VIEWS:
                    tile = strip.crop((256*view, 0, 256*(view+1), 256))
                    canvas.paste(tile.resize((248, 248)), (x, y))
            draw.rectangle((16, 504, 247, 565), fill=back)
            label(19, 514, f"{step/20:.1f}", 35)
            label(132, 528, f"/ {row['sim_s']:g}초", 19, muted)
            if i == len(frames)*2//3:
                canvas.save(poster, quality=90, optimize=True)
            pipe.stdin.write(canvas.tobytes())
        pipe.stdin.close()
        if pipe.wait():
            raise RuntimeError("Policy practice montage encoding failed")


def prepare(run):
    """Return (row, video, poster), verifying prior exports without overwriting."""
    run = Path(run)
    out = run/"publication"
    if any(path.is_symlink() for path in (run, run/"result", out, out/"media")):
        raise ValueError("Unsafe practice path")
    try:
        row = _row(run)
        # Render only the exact JPEG bytes checked against the five public cameras.
        frames = list(wrist_publish._frames(run, row["steps"]))
    except (KeyError, TypeError, AttributeError, OverflowError, OSError) as exc:
        raise ValueError("Malformed practice evidence") from exc
    video, poster = out/row["video"], out/"media"/f"{run.name}-poster.jpg"
    if out.exists():
        row.update(publish.verify(wrist_publish._file(video), wrist_publish._file(poster), len(frames)))
        if wrist_verify._canonical(wrist_verify._read(out/"row.json")) != wrist_verify._canonical(row):
            raise ValueError("Changed practice publication evidence")
    else:
        with TemporaryDirectory(dir=run) as temp:
            stage = Path(temp)/"publication"
            media = stage/"media"
            media.mkdir(parents=True)
            movie, cover = media/video.name, media/poster.name
            rendered = row
            if wrist_verify._read(run/"launch.json").get("local_sleeve_diagnostic"):
                from .approach_score import audit
                local = audit(run)
                if wrist_verify._read(run/"sleeve-score.json") != local or not local["valid"]:
                    raise ValueError("Cannot display unverified sleeve credit")
                label = f"로컬 · 최종 소매 추가 {local['continuation_sleeve_points']:g}점"
                rendered = dict(row, diagnostic_label=label)
            _render(frames, movie, cover, rendered)
            row.update(publish.verify(movie, cover, len(frames)))
            (stage/"row.json").write_text(json.dumps(row, ensure_ascii=False, allow_nan=False, indent=2)+"\n",
                                          encoding="utf-8")
            stage.rename(out)
    return row, video, poster


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    row, _, _ = prepare(parser.parse_args(argv).run)
    print(json.dumps(row, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
