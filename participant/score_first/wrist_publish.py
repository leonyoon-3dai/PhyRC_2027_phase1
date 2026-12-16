"""Stage one verified wrist exercise's public video, poster and unscored gallery row.

python -m participant.score_first.wrist_publish RUN

Only RUN/publication is created. Gallery merging is a separate operation.
"""
import argparse
from datetime import datetime, timedelta
from functools import lru_cache
from io import BytesIO
import json
import math
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

import h5py
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import astra63, publish
from .check_zip import CP3, digest, read
from .free_clock import valid_duration
from .wrist_stream import ADVANCE, CAPTURE, TEST, FOCUS, horizon

STRATEGIES = {"alternate": "교대", "unload": "장력 완화", "cuff": "한쪽 소매 탐색",
              "cuff-align": "소매 정렬", "cuff-release": "소매 장력 완화", "cuff-diagonal": "소매 대각 정렬",
              "cuff-balance": "좌우 독립 전진",
              "exit-left": "A 왼쪽 소매 통과 시도", "exit-right": "B 오른쪽 소매 통과 시도",
              "lift-left": "A 중앙 윗겹 지지와 왼손 소매", "lift-right": "B 중앙 윗겹 지지와 오른손 소매",
              "band-left": "A 왼쪽 밑단 정리 후 소매 접근", "band-right": "B 오른쪽 밑단 정리 후 소매 접근",
              "free-left": "A 양쪽 파지 해제 후 왼쪽 소매", "free-right": "B 양쪽 파지 해제 후 오른쪽 소매",
              "pair-left": "A 왼쪽 소매 근접 협업", "pair-right": "A 오른쪽 소매 근접 협업",
              "grip-left": "B 왼쪽 소매 재파지 연습", "grip-right": "B 오른쪽 소매 재파지 연습"}


def _file(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Missing or unsafe {path.name}")
    return path


def _replayed(run, steps, planned):
    """The host can abandon the recorded approach well before its planned end."""
    if type(planned) is not int or not 10 <= planned < CAPTURE or (run/"events").is_symlink():
        raise ValueError("Invalid recorded approach")
    step = 0
    while step < steps:
        event = read(_file(run/"events"/f"{step:04d}.json"))
        if event["absolute_step"] != step:
            raise ValueError("Misplaced approach event")
        if event["phase"] == "capture" and step:
            break
        count = min(20, planned-step, steps-step)
        if event["phase"] != "prefix" or count <= 0 or event["executed"] != count:
            raise ValueError("Invalid replay boundary")
        step += count
    return step


def _row(run):
    launch_path = _file(run/"launch.json")
    verified_path = _file(run/"verified.json")
    qc = read(verified_path)
    if qc.get("verified") is not True or qc["launch_sha256"] != digest(launch_path):
        raise ValueError("Unverified or changed wrist launch")
    launch = read(launch_path)
    meta = launch["meta"]
    mode, variant = meta["mode"], meta["variant"]
    key = run.name
    if (mode not in ("capture", "advance") or not re.fullmatch(f"wrist-{mode}-[0-9a-f]{{12}}", key)
            or launch["run"] != key or launch["purpose"] != "development-wrist-reset"
            or launch["cp3"] != CP3 or not re.fullmatch("[0-9a-f]{40}", launch["code"])
            or launch["guide_model"] != astra63.MODEL or launch["guide_effort"] != astra63.EFFORT
            or not re.fullmatch("dev18207_[0-9a-f]{12}", meta["parent"])):
        raise ValueError("Expected a development wrist branch")
    steps, status, at = qc["steps"], qc["status"], qc["advance_at"]
    end = read(_file(run/"result/completion.json"))
    if (type(steps) is not int or type(end["steps"]) is not int or steps != end["steps"]
            or end["status"] != status or end["sim_s"] != steps/20):
        raise ValueError("Branch completion differs from verification")
    replayed = 0
    if mode == "capture":
        if (variant != "rebuild" or meta["limit"] != CAPTURE or at is not None
                or not (status == "save" and 0 < steps <= CAPTURE or status == "miss" and steps == CAPTURE)):
            raise ValueError("Invalid wrist capture")
        replayed = _replayed(run, steps, launch["proof"]["prefix_steps"])
        outcome = "자세 저장" if status == "save" else "저장 조건 미충족"
        title = f"손목 재구성 · 기록 동작 재생 · {outcome}"
    elif variant in FOCUS:
        replayed, planned = qc["replay_steps"], meta["prefix_steps"]
        if (type(replayed) is not int or type(planned) is not int or not 0 <= replayed <= planned
                or not re.fullmatch("wrist-capture-[0-9a-f]{12}", meta["capture"])
                or not re.fullmatch("wrist-advance-[0-9a-f]{12}", meta["resume"])
                or meta["limit"] != planned+TEST+horizon(variant)):
            raise ValueError("Invalid sleeve preparation")
        if (status == "complete" and type(at) is int and replayed <= at <= replayed+TEST
                and valid_duration(variant, steps-at)):
            outcome = f"{(steps-at)//20}초 연습"
        elif status == "rejected" and at is None and (steps == replayed+TEST or steps == replayed == 0):
            outcome = "시작 자세 미확인 · 연습 미실시"
        else:
            raise ValueError("Invalid focused sleeve duration")
        title = f"V10 {STRATEGIES[variant]} · {outcome}"
    else:
        if (variant not in STRATEGIES or meta["limit"] != TEST+horizon(variant)
                or not re.fullmatch("wrist-capture-[0-9a-f]{12}", meta["capture"])):
            raise ValueError("Invalid wrist restore")
        durations = range(ADVANCE, horizon(variant)+1, 600)
        if status == "complete" and type(at) is int and 0 < at <= TEST and steps-at in durations:
            outcome = f"복원 후 손목 재확인 · {(steps-at)//20}초 연습"
        elif status == "rejected" and at is None and steps in (0, TEST):
            outcome = ("복원 검사 미통과" if not steps else "복원 후 재확인 미통과") + " · 연습 미실시"
        else:
            raise ValueError("Invalid recheck or V10 duration")
        title = f"V10 {STRATEGIES[variant]} · {outcome}"

    if digest(_file(run/"result/rgbd.hdf5")) != qc["trace_sha256"]:
        raise ValueError("Changed wrist trace")
    started = datetime.fromisoformat(launch["started_kst"])
    seconds = read(_file(run/"wall.json"))["seconds"]
    if started.utcoffset() != timedelta(hours=9) or not math.isfinite(seconds) or seconds < 0:
        raise ValueError("Invalid KST launch or wall time")
    finished = started + timedelta(seconds=seconds)
    # The gallery seeks on the 5 Hz grid. Record the exact 20 Hz end separately.
    return dict(id=key, run=key, seed=18207, title=title, video=f"media/{key}.mp4",
                code=launch["code"], finished_kst=finished.isoformat(), verified=True,
                valid=None, scored=False, raw_points=None, success=None, first_sleeve_points=None,
                zip_sha256=None, result_sha256=None, verified_sha256=digest(verified_path),
                branch=mode, branch_status=status, variant=variant, parent=meta["parent"],
                capture=meta.get("capture") if mode == "advance" else None,
                steps=steps, replay_steps=replayed, advance_at=at, duration_s=steps/20,
                sim_s=(steps//publish.FRAME_STRIDE)/5)


def _frames(run, steps):
    """Bind each JPEG to the verified public RGB dataset using wrist_sim's encoder."""
    folder = run/"result/frames"
    ticks = range(0, steps+1, publish.FRAME_STRIDE)
    if (folder.is_symlink() or not folder.is_dir()
            or {p.name for p in folder.iterdir()} != {f"{k:04d}.jpg" for k in ticks}):
        raise ValueError("Unexpected public frame sequence")
    with h5py.File(run/"result/rgbd.hdf5", "r") as trace:
        if not isinstance(trace.get("rgb", getlink=True), h5py.HardLink):
            raise ValueError("Missing or linked public RGB dataset")
        rgb = trace["rgb"]
        if (not isinstance(rgb, h5py.Dataset) or rgb.is_virtual or rgb.external
                or rgb.shape != (steps+1, 5, 256, 256, 3) or rgb.dtype != np.uint8):
            raise ValueError("Unexpected public camera layout")
        for step in ticks:
            image = Image.fromarray(np.concatenate(rgb[step], axis=1))
            buffer = BytesIO()
            image.save(buffer, format="JPEG", quality=92)
            if _file(folder/f"{step:04d}.jpg").read_bytes() != buffer.getvalue():
                raise ValueError(f"Public frame {step} differs from verified RGB")
            yield step, buffer.getvalue()


def _phase(row, step):
    if row["branch"] == "capture":
        if step < row["replay_steps"] or row["replay_steps"] == row["steps"]:
            return "기록 동작 재생"
        return "새 동작으로 자세 조정"
    if row["steps"] == 0:
        return "복원 검사 미통과"
    at = row["advance_at"]
    if row.get("variant") in FOCUS:
        if step < row["replay_steps"]:
            return "팔꿈치 접근 자세 재구성"
        if at is None or step < at:
            return "양팔과 밑단 위치 확인"
    if at is None or step < at:
        return "복원 후 양손목 재확인"
    duration = (row["steps"]-at)//20
    return f"V10 연습  {(step-at)/20:.2f} / {duration}초"


def _render(frames, video, poster, row):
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
    label(582, 18, "공개 영상   /   3배속", 17, mint)
    draw.line((8, 54, 760, 54), fill="#40546a")
    for _, x, y, name in publish.VIEWS:
        label(x+7, y-25, name, fill=muted)
    label(20, 367, "개발 배치  18207", 21)
    label(20, 399, "분기 실험 · 채점 없음", 17, muted)
    draw.line((20, 463, 227, 463), fill="#40546a")
    label(20, 483, "분기 경과 시간", fill=muted)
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
            draw.rectangle((16, 425, 247, 458), fill=back)
            label(20, 431, _phase(row, step), 18, mint)
            draw.rectangle((16, 504, 247, 565), fill=back)
            label(19, 514, f"{step/20:.1f}", 35)
            label(132, 528, f"/ {row['duration_s']:g}초", 19, muted)
            if i == len(frames)*2//3:
                canvas.save(poster, quality=90, optimize=True)
            pipe.stdin.write(canvas.tobytes())
        pipe.stdin.close()
        if pipe.wait():
            raise RuntimeError("Wrist montage encoding failed")


def prepare(run):
    """Return (row, video, poster). Never overwrite a previous export."""
    run = Path(run)
    out = run/"publication"
    if any(path.is_symlink() for path in (run, run/"result", out, out/"media")):
        raise ValueError("Unsafe branch path")
    try:
        row = _row(run)
    except (KeyError, TypeError, AttributeError, OverflowError) as exc:
        raise ValueError("Malformed branch record") from exc
    # Keep the verified compressed images, so the encoder never reopens input files.
    frames = list(_frames(run, row["steps"]))
    video, poster = out/row["video"], out/"media"/f"{row['id']}-poster.jpg"
    if out.exists():
        row.update(publish.verify(_file(video), _file(poster), len(frames)))
        if read(_file(out/"row.json")) != row:
            raise ValueError("Changed wrist publication evidence")
    else:
        with TemporaryDirectory(dir=run) as temp:
            stage = Path(temp)/"publication"
            media = stage/"media"
            media.mkdir(parents=True)
            _render(frames, media/video.name, media/poster.name, row)
            row.update(publish.verify(media/video.name, media/poster.name, len(frames)))
            with (stage/"row.json").open("x", encoding="utf-8") as stream:
                json.dump(row, stream, ensure_ascii=False, allow_nan=False, indent=2)
                stream.write("\n")
            stage.rename(out)
    return row, video, poster


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    print(json.dumps(prepare(parser.parse_args().run)[0], ensure_ascii=False, allow_nan=False))
