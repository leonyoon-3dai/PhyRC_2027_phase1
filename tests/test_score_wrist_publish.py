"""CPU-only branch exports from synthetic camera images and local metadata."""
from io import BytesIO
import json
from pathlib import Path

import h5py
import numpy as np
from PIL import Image, ImageDraw, ImageFont
import pytest

from participant.score_first import publish, wrist_publish as export
from participant.score_first.check_zip import CP3, digest, read


def write(path, **data):
    path.write_text(json.dumps(data), encoding="utf-8")


def branch(tmp_path, status="save", steps=27, at=None, variant="alternate"):
    capture = status in ("save", "miss")
    mode = "capture" if capture else "advance"
    run = tmp_path/"output/wrist-branches"/f"wrist-{mode}-0123456789ab"
    frames = run/"result/frames"
    frames.mkdir(parents=True)
    meta = dict(mode=mode, parent="dev18207_ee22446688aa", variant="rebuild" if capture else variant,
                limit=3000 if capture else (3400 if variant == "cuff-balance" else 2200), lead="left")
    if capture:
        (run/"events").mkdir()
        write(run/"events/0000.json", phase="prefix", absolute_step=0, executed=20)
        write(run/"events/0020.json", phase="capture", absolute_step=20, decision="private")
        proof = dict(prefix_steps=2300)
    else:
        meta.update(capture="wrist-capture-abcdef123456", receipt_sha256="d"*64)
        proof = dict(capture_verification_sha256="c"*64)
    write(run/"launch.json", run=run.name, purpose="development-wrist-reset", cp3=CP3, code="b"*40,
          guide_model="gpt-6.3-astra", guide_effort="ultra", started_kst="2026-12-15T23:59:58+09:00",
          meta=meta, proof=proof, files={"private": "not for the gallery"})
    write(run/"wall.json", seconds=3.5)
    write(run/"result/completion.json", status=status, steps=steps, sim_s=steps/20)
    rgb = np.zeros((5, 256, 256, 3), np.uint8)
    rgb[..., 0] = np.arange(5)[:, None, None]*50
    strip = BytesIO()
    Image.fromarray(np.concatenate(rgb, axis=1)).save(strip, "JPEG", quality=92)
    with h5py.File(run/"result/rgbd.hdf5", "x") as trace:
        trace.attrs.update(complete=True, branch=True, n_obs=steps+1, n_actions=steps, policy_hz=20)
        public = trace.create_dataset("rgb", (steps+1, *rgb.shape), dtype="uint8", chunks=(1, *rgb.shape))
        # Only the short cases exercise the encoder. Sparse traces keep long timing tests cheap.
        if steps < 100:
            for k in range(0, steps+1, 4):
                public[k] = rgb
                (frames/f"{k:04d}.jpg").write_bytes(strip.getvalue())
    write(run/"verified.json", verified=True, steps=steps, status=status, advance_at=at,
          launch_sha256=digest(run/"launch.json"), trace_sha256=digest(run/"result/rgbd.hdf5"))
    return run


@pytest.fixture
def labels(monkeypatch):
    if not publish.FONT.exists():
        monkeypatch.setattr(publish, "FONT", Path(ImageFont.truetype("DejaVuSans.ttf", 16).path))
    seen = []
    original = ImageDraw.ImageDraw.text

    def record(draw, xy, text, **kwargs):
        seen.append(text)
        return original(draw, xy, text, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", record)
    return seen


def test_capture_public_rgb_and_actual_switch(tmp_path, labels):
    run = branch(tmp_path)
    row, video, poster = export.prepare(run)
    assert row == read(run/"publication/row.json")
    assert row["id"] == row["run"] == run.name and row["seed"] == 18207
    assert video == run/"publication"/row["video"]
    assert poster == video.with_name(video.stem+"-poster.jpg")
    assert row["finished_kst"] == "2026-12-16T00:00:01.500000+09:00"
    assert row["duration_s"] == 1.35 and row["sim_s"] == 1.2
    assert row["replay_steps"] == 20 and "재구성" in row["title"] and "자세 저장" in row["title"]
    assert labels.count("기록 동작 재생") == 5 and labels.count("새 동작으로 자세 조정") == 2
    assert "분기 실험 · 채점 없음" in labels and "새 배치에서 시작" not in labels
    assert "private" not in json.dumps(row)
    assert row["verified"] is True and row["scored"] is False
    assert all(row[k] is None for k in ("raw_points", "success", "first_sleeve_points", "zip_sha256"))
    assert publish.verify(video, poster, 7) == {k: row[k] for k in ("video_sha256", "poster_sha256")}
    with Image.open(poster) as img:
        for view, x, y, _ in publish.VIEWS:
            assert img.getpixel((x+95, y+95))[0] == pytest.approx(view*50, abs=5)
    assert export.prepare(run) == (row, video, poster)
    assert labels.count("기록 동작 재생") == 5
    write(run/"publication/row.json", **dict(row, success=True))
    with pytest.raises(ValueError, match="Changed wrist publication"):
        export.prepare(run)
    assert read(run/"publication/row.json")["success"] is True


def test_replay_through_final_boundary_and_retry_check(tmp_path, labels):
    run = branch(tmp_path, steps=20)
    row, video, _ = export.prepare(run)
    assert row["replay_steps"] == row["steps"] and "새 동작으로 자세 조정" not in labels
    (run/"result/frames/0020.jpg").unlink()
    with pytest.raises(ValueError, match="frame sequence"):
        export.prepare(run)
    assert digest(video) == row["video_sha256"]


def test_rejected_restore_has_one_frame_and_no_success(tmp_path, labels):
    run = branch(tmp_path, "rejected", 0)
    row, video, poster = export.prepare(run)
    publish.verify(video, poster, 1)
    assert row["branch"] == "advance" and row["branch_status"] == "rejected"
    assert row["sim_s"] == row["duration_s"] == 0 and row["advance_at"] is None
    assert row["success"] is None and row["raw_points"] is None
    assert "연습 미실시" in row["title"] and "복원 검사 미통과" in labels
    assert all("성공" not in text and "90초" not in text for text in labels)


@pytest.mark.parametrize("variant, label", [
    ("alternate", "교대"), ("unload", "장력 완화"), ("cuff", "한쪽 소매 탐색"),
    ("cuff-align", "소매 정렬"), ("cuff-release", "소매 장력 완화"), ("cuff-diagonal", "소매 대각 정렬"),
    ("cuff-balance", "좌우 독립 전진"),
])
def test_recheck_time_is_separate_from_90_seconds(tmp_path, variant, label):
    row = export._row(branch(tmp_path, "complete", 1823, 23, variant))
    assert label in row["title"] and "복원 후 손목 재확인" in row["title"] and "90초" in row["title"]
    assert row["sim_s"] == 91 and row["duration_s"] == 91.15
    assert row["advance_at"] == 23 and row["replay_steps"] == 0
    assert "재확인" in export._phase(row, 20)
    assert "0.05 / 90초" in export._phase(row, 24)
    assert "89.85 / 90초" in export._phase(row, 1820)


@pytest.mark.parametrize("status, steps, title", [("miss", 3000, "저장 조건 미충족"),
                                                 ("rejected", 400, "재확인 미통과")])
def test_uncertified_branches_have_no_continuation(tmp_path, status, steps, title):
    row = export._row(branch(tmp_path, status, steps))
    assert row["advance_at"] is None and title in row["title"] and "90초" not in row["title"]
    assert row["duration_s"] == row["sim_s"] == steps/20


@pytest.mark.parametrize("status, steps, at", [("miss", 100, None), ("save", 27, 1),
                                              ("complete", 1800, 0), ("complete", 1804, 10),
                                              ("complete", 2201, 401), ("rejected", 400, 10),
                                              ("rejected", 20, None)])
def test_inconsistent_timing_is_rejected(tmp_path, status, steps, at):
    with pytest.raises(ValueError, match="Invalid wrist capture|Invalid recheck"):
        export.prepare(branch(tmp_path, status, steps, at))


@pytest.mark.parametrize("change", ["unverified", "launch", "trace", "completion", "event", "extra",
                                    "missing", "substitution"])
def test_mismatches_never_stage_output(tmp_path, labels, change):
    run = branch(tmp_path)
    frames = run/"result/frames"
    if change == "unverified":
        write(run/"verified.json", **dict(read(run/"verified.json"), verified=1))
    elif change == "launch":
        write(run/"launch.json", **dict(read(run/"launch.json"), code="a"*40))
    elif change == "trace":
        (run/"result/rgbd.hdf5").write_bytes(b"changed")
    elif change == "completion":
        write(run/"result/completion.json", status="miss", steps=27, sim_s=1.35)
    elif change == "event":
        write(run/"events/0000.json", phase="prefix", absolute_step=0, executed=11)
    elif change == "extra":
        (frames/"0001.jpg").write_bytes((frames/"0000.jpg").read_bytes())
    elif change == "missing":
        (frames/"0008.jpg").unlink()
    else:
        Image.new("RGB", (1280, 256), "red").save(frames/"0008.jpg", quality=92)
    with pytest.raises(ValueError):
        export.prepare(run)
    assert not (run/"publication").exists()


@pytest.mark.parametrize("seconds", [120, 150])
def test_extended_duration_matches_video_and_title(tmp_path, seconds):
    run = branch(tmp_path, "complete", 23+20*seconds, 23, "cuff-balance")
    row = export._row(run)
    assert f"{seconds}초 연습" in row["title"]
    assert f" / {seconds}초" in export._phase(row, 24)


def test_unapproved_intermediate_duration(tmp_path):
    run = branch(tmp_path, "complete", 23+20*100, 23, "cuff-balance")
    with pytest.raises(ValueError, match="duration"):
        export._row(run)


@pytest.mark.parametrize('variant,expected', [('exit-left','왼쪽'), ('exit-right','오른쪽'),
                                              ('pair-left','A 왼쪽 소매 근접 협업'), ('pair-right','A 오른쪽 소매 근접 협업'),
                                              ('grip-left','B 왼쪽 소매 재파지 연습'), ('grip-right','B 오른쪽 소매 재파지 연습')])
def test_sleeve_advance_excludes_preparation_clock(tmp_path, variant, expected):
    run = branch(tmp_path, 'complete', 1240, 40, variant)
    info = read(run/'launch.json')
    info['meta'].update(limit=2832, resume='wrist-advance-abcdef012345', prefix_steps=32)
    write(run/'launch.json', **info)
    qc = read(run/'verified.json')
    qc.update(launch_sha256=digest(run/'launch.json'), replay_steps=32)
    write(run/'verified.json', **qc)
    row = export._row(run)
    assert expected in row['title'] and '60초' in row['title']
    assert row['scored'] is False and row['raw_points'] is None
    assert '재구성' in export._phase(row,31)
    assert '확인' in export._phase(row,35)
    assert '0.00 / 60초' in export._phase(row,40)
    assert '60.00 / 60초' in export._phase(row,1240)
    qc.update(advance_at=39)
    write(run/'verified.json', **qc)
    with pytest.raises(ValueError, match='duration'):
        export._row(run)
