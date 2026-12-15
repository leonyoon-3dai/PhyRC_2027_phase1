"""Local, unscored practice publication from sparse synthetic public observations."""
from io import BytesIO
import json
from pathlib import Path
import shutil
import subprocess

import h5py
import numpy as np
from PIL import Image, ImageDraw, ImageFont
import pytest

from participant.score_first import approach_publish as export, approach_sim, publish, wrist_slot
from participant.score_first.check_zip import digest, read
from participant.table_pickup_pilot import eval_isaac as recorder


def write(path, **data):
    path.write_text(json.dumps(data), encoding="utf-8")


def practice(tmp_path, steps=600, kind="before-entry"):
    run = tmp_path/"approach-0123456789ab"
    frames = run/"result/frames"
    frames.mkdir(parents=True)
    write(run/"launch.json", run=run.name, parent="dev18207_ee22446688aa", kind=kind, variant="nominal",
          parent_step=793, started_kst="2026-12-15T23:59:58+09:00", code="b"*40,
          receipt_sha256="d"*64, reference_sha256="a"*64, zip_sha256="c"*64, private="secret")
    with recorder.rgbd_file(run/"result/rgbd.hdf5", approach_sim.LIMIT) as trace:
        trace["simulation_time_s"][:steps+1] = 39.65+np.arange(steps+1)/20
        trace.attrs.update(n_actions=steps, n_obs=steps+1)
        # One distinct poster frame. Unallocated chunks are public zero-filled fixtures.
        poster_step = (steps//4+1)*2//3*4
        trace["rgb"][poster_step, :, :, :, 0] = np.broadcast_to(
            np.arange(5, dtype=np.uint8)[:, None, None]*50, (5, 256, 256))
        for step in (0, poster_step):
            image = Image.fromarray(np.concatenate(trace["rgb"][step], axis=1))
            buffer = BytesIO()
            image.save(buffer, "JPEG", quality=92)
            if step:
                (frames/f"{step:04d}.jpg").write_bytes(buffer.getvalue())
            else:
                for i in range(0, steps+1, 4):
                    (frames/f"{i:04d}.jpg").write_bytes(buffer.getvalue())
        final = wrist_slot.obs_hash({k: trace[k][steps] for k in recorder.RGBD_FIELDS})
        approach_sim.finish(trace, steps)
    write(run/"result/completion.json", status="complete", steps=steps, sim_s=steps/20,
          elapsed_s=600.5, check=dict(accepted=True, reasons=[], private="secret"),
          observation_sha256=final, summary=dict(private="secret"))
    return run


def test_completed_practice_cli_and_retry(tmp_path, monkeypatch, capsys):
    run = practice(tmp_path)
    if not publish.FONT.exists():
        monkeypatch.setattr(publish, "FONT", Path(ImageFont.truetype("DejaVuSans.ttf", 16).path))
    labels = []
    draw = ImageDraw.ImageDraw.text

    def record(image, xy, text, **kwargs):
        labels.append(text)
        return draw(image, xy, text, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", record)
    export.main([str(run)])
    row = json.loads(capsys.readouterr().out)
    assert row == read(run/"publication/row.json")
    assert row["id"] == row["run"] == run.name and row["seed"] == 18207
    assert row["finished_kst"] == "2026-12-16T00:09:58.500000+09:00"
    assert row["sim_s"] == 30 and row["parent_step"] == 793 and row["verified"] is True
    assert row["kind"] == "before-entry" and "손목 진입 직전" in row["title"]
    assert row["scored"] is False and all(row[k] is None for k in (
        "success", "valid", "raw_points", "first_sleeve_points", "result_sha256"))
    assert "secret" not in json.dumps(row) and "정책 연습 · 채점 없음" in labels
    assert "원본 39.65초에서 복원" in labels and "30.0" in labels
    assert row["trace_sha256"] == digest(run/"result/rgbd.hdf5")
    video = run/"publication"/row["video"]
    poster = video.with_name(video.stem+"-poster.jpg")
    assert publish.verify(video, poster, 151) == {k: row[k] for k in ("video_sha256", "poster_sha256")}
    with Image.open(poster) as img:
        for view, x, y, _ in publish.VIEWS:
            assert img.getpixel((x+95, y+95))[0] == pytest.approx(view*50, abs=5)
    assert export.prepare(run) == (row, video, poster)
    assert labels.count("정책 연습 · 채점 없음") == 1
    write(run/"publication/row.json", **dict(row, scored=True))
    with pytest.raises(ValueError, match="Changed practice publication"):
        export.prepare(run)
    assert read(run/"publication/row.json")["scored"] is True


def test_extended_practice_from_after_turn(tmp_path):
    run = practice(tmp_path, steps=900, kind="after-turn")
    launch = run/"launch.json"
    write(launch, **read(launch), purpose="development-approach", cp3=wrist_slot.CP3, steps=approach_sim.LIMIT)
    with pytest.raises(ValueError, match="Missing or unsafe trial.json"):
        export.prepare(run)
    trial = run/"trial.json"
    end = run/"result/completion.json"
    write(trial, **read(end), complete=True, finished_kst="2026-12-16T00:10:58+09:00", wall_s=660.,
          launch_sha256=digest(launch), completion_sha256=digest(end), trace_sha256=digest(run/"result/rgbd.hdf5"))
    row = export._row(run)
    assert row["sim_s"] == 45 and "회전 직후" in row["title"] and "45초" in row["title"]
    assert row["finished_kst"] == read(trial)["finished_kst"]
    for change in ({"complete": False}, {"status": "failed"}, {"trace_sha256": "0"*64}, {"wall_s": 1}):
        data = read(trial)
        write(trial, **dict(data, **change))
        with pytest.raises(ValueError, match="Inconsistent host"):
            export.prepare(run)
        assert not (run/"publication").exists()
        write(trial, **data)


@pytest.mark.parametrize("file,changes", [
    ("launch.json", {"parent": "dev42_ee22446688aa"}),
    ("launch.json", {"run": "approach-fedcba987654"}),
    ("launch.json", {"kind": "capture"}),
    ("launch.json", {"variant": "retain"}),
    ("launch.json", {"receipt_sha256": "wrong"}),
    ("launch.json", {"parent_step": True}),
    ("launch.json", {"started_kst": "2026-12-15T00:00:00Z"}),
    ("result/completion.json", {"status": "rejected"}),
    ("result/completion.json", {"check": {"accepted": False}}),
    ("result/completion.json", {"check": {"accepted": 1}}),
    ("result/completion.json", {"sim_s": 90}),
    ("result/completion.json", {"steps": 604, "sim_s": 30.2}),
    ("result/completion.json", {"elapsed_s": -1}),
    ("result/completion.json", {"observation_sha256": "0"*64}),
])
def test_invalid_evidence_never_staged(tmp_path, file, changes):
    run = practice(tmp_path)
    write(run/file, **dict(read(run/file), **changes))
    with pytest.raises(ValueError):
        export.prepare(run)
    assert not (run/"publication").exists()


@pytest.mark.parametrize("change", ["trace", "history", "depth", "extra", "missing", "linked", "substitution"])
def test_corrupt_trace_or_jpegs_never_staged(tmp_path, change):
    run = practice(tmp_path)
    frames = run/"result/frames"
    with h5py.File(run/"result/rgbd.hdf5", "r+") as trace:
        if change == "trace":
            trace.attrs["complete"] = False
        elif change == "history":
            trace["actions"][4, 1, 0] = .25
        elif change == "depth":
            trace["depth"][13, 0, 1, 1, 0] = np.nan
        elif change == "extra":
            (frames/"private.txt").touch()
        elif change == "missing":
            (frames/"0600.jpg").unlink()
        elif change == "linked":
            (frames/"0004.jpg").unlink()
            (frames/"0004.jpg").symlink_to("0000.jpg")
        else:
            (frames/"0004.jpg").write_bytes((frames/"0400.jpg").read_bytes())
    with pytest.raises(ValueError):
        export.prepare(run)
    assert not (run/"publication").exists()


@pytest.mark.skipif(not shutil.which("node"), reason="Gallery JavaScript test needs Node")
def test_gallery_accepts_compact_and_full_practices_and_existing_offline_runs():
    html = (publish.ROOT/publish.GALLERY/"policy.html").read_text(encoding="utf-8")
    script = html.split("<script>")[1].split("</script>")[0]
    labels = script[script.index("const practice ="):script.index("const speed =")]
    reader = script[script.index("async function read("):script.index("async function refresh(")]
    test = """
const offline = {id:'offline-12-18207',seed:18207,sim_s:90,video:'media/offline-12-18207.mp4'};
const preview = {...offline,preview:true,sim_s:5,video:'media/offline-12-18207-first5.mp4'};
const compact = {id:'approach-0123456789ab',seed:18207,sim_s:30,video:'media/approach-0123456789ab.mp4'};
const full = {...compact,scored:false,success:null,raw_points:null,branch_status:'complete'};
const runs = [offline,preview,compact,full,...[
  {preview:true},{seed:42},{verified:false},{scored:true},{success:false},{raw_points:0},{sim_s:20},
  {branch_status:'rejected'},{id:'approach-xyz'},{video:'https://example.net/video.mp4'}
].map(change => ({...full,...change}))];
const fetch = async () => ({ok:true,json:async () => ({runs})});
read('policy.json').then(rows => console.log(JSON.stringify(rows.map(title))));
"""
    titles = json.loads(subprocess.check_output(["node", "-e", labels+reader+test]))
    assert titles[:2] == ["실험 12 · 배치 18207"]*2
    assert titles[2:] == ["연습 6789ab · 30초 · 채점 없음"]*2
