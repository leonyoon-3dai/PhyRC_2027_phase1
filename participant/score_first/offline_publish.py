"""Verify a closed autonomous CP3 run and stage its public RGB gallery files locally.

Use the candidate ZIP and a participant tar from git archive at --revision.
For offline-02 pass the private model NPZ, or the matching checkpoint directory
for offline-03 (ACT) and offline-04 (SmolVLA), using --checkpoint.
The model-free offline-05 through offline-13 releases use only the ZIP and release sources.
Use --checkpoint for the learned fixed comparisons as well.
The export needs no Git checkout, network access or simulator.
"""

import argparse
from datetime import datetime, timedelta
import hashlib
import json
import math
from pathlib import Path
import re
import runpy
import tarfile
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from zipfile import ZipFile

from participant.score_first import offline_package, offline_trial, pilot, publish
from participant.score_first.check_zip import digest, read

LOW_ENTRY = "wrist_control/low_entry.py"
CENTER_ENTRY = "wrist_control/center_entry.py"
ROLL_ENTRY = "wrist_control/roll_entry.py"
FEED_ENTRY = "wrist_control/feed_entry.py"
TRACKED_ENTRY = "wrist_control/tracked_entry.py"
SETTLED_ENTRY = "wrist_control/settled_entry.py"
TRAJECTORY_ENTRY = "wrist_control/trajectory_entry.py"
HOLD_ENTRY = "wrist_control/hold_entry.py"
PRESENTATION_ENTRY = "wrist_control/presentation_entry.py"
TRAJECTORY_REFS = "wrist_control/trajectory_refs.py"


def _match_zip(expected, rebuilt, candidate, launch):
    files = {}
    with ZipFile(expected) as archive:
        for key in archive.namelist():
            with archive.open(key) as member:
                files[key] = hashlib.file_digest(member, "sha256").hexdigest()
    if rebuilt != digest(candidate) or rebuilt != launch["zip_sha256"] or files != launch["files"]:
        raise ValueError("Candidate ZIP or launch file hashes differ from source revision")


def _chunk_sources(source, kind):
    """Require byte identity for every installed build input, including Smol files."""
    from participant.score_first import chunk_package
    root = Path(offline_package.__file__).resolve().parents[1]
    # The launcher is bound to its own release by verify_source. It is not an
    # input to chunk_package.build and may predate the current pilot options.
    files = {"score_first/chunk_package.py": Path(chunk_package.__file__),
             "score_first/offline_package.py": Path(offline_package.__file__)}
    for name in offline_package.MODULES:
        files[f"score_first/{name}.py"] = offline_package.SOURCE / f"{name}.py"
    for path in chunk_package.sources(kind):
        files[path.resolve().relative_to(root).as_posix()] = path
    for name, installed in files.items():
        if source(name) != installed.read_bytes():
            raise ValueError(f"Chunk build source differs from release: {name}")


def verify_source(launch, revision, source_archive, candidate, checkpoint=None):
    """Bind the archived runner, launcher and policy code to launch.json."""
    if not re.fullmatch("[0-9a-f]{40}", revision) or launch.get("code", revision) != revision:
        raise ValueError("Invalid source revision")
    with tarfile.open(source_archive) as archive, TemporaryDirectory() as tmp:
        if archive.pax_headers.get("comment") != revision:
            raise ValueError("Source archive revision mismatch")

        def source(name):
            try:
                entry = archive.getmember("participant/" + name)
            except KeyError as exc:
                raise ValueError(f"Missing release source: {name}") from exc
            if not entry.isfile():
                raise ValueError("Expected a regular source file")
            return archive.extractfile(entry).read()

        for name, field in (("score_first/offline_trial.py", "launcher_sha256"),
                            ("table_pickup_pilot/eval_isaac.py", "runner_sha256")):
            if hashlib.sha256(source(name)).hexdigest() != launch[field]:
                raise ValueError("Launcher or runner differs from source revision")

        expected = Path(tmp) / "expected.zip"
        kind = launch.get("chunk")
        if "ordinal" in launch or "wrist_control/measured_entry.py" in launch["files"]:
            from . import measured_package, measured_trial
            comparison = measured_trial.validate(launch, practice=False)
            root = Path(offline_package.__file__).resolve().parents[1]
            for path in (*measured_package.sources(comparison.model), Path(measured_trial.__file__)):
                if source(path.relative_to(root).as_posix()) != path.read_bytes():
                    raise ValueError(f"Comparison source differs from release: {path.name}")
            rebuilt = measured_package.build(expected, comparison.model, checkpoint, comparison.variant)
            return _match_zip(expected, rebuilt, candidate, launch)
        low = LOW_ENTRY in launch["files"]
        center = CENTER_ENTRY in launch["files"]
        roll = ROLL_ENTRY in launch["files"]
        feed = FEED_ENTRY in launch["files"]
        # R09 and R10 bundle the preceding feed entries they subclass.
        tracked = TRACKED_ENTRY in launch["files"]
        settled = SETTLED_ENTRY in launch["files"]
        trajectory = TRAJECTORY_ENTRY in launch["files"]
        presentation = PRESENTATION_ENTRY in launch["files"]
        hold = HOLD_ENTRY in launch["files"]
        if hold and not presentation:
            raise ValueError("Hold entry requires the presentation controller")
        if presentation and not trajectory:
            raise ValueError("Presentation requires the wrist trajectory controller")
        if "slot_helper_sha256" in launch:
            if not presentation or hashlib.sha256(source("score_first/wrist_slot.py")).hexdigest() != launch["slot_helper_sha256"]:
                raise ValueError("Development reset helper differs from source revision")
        if trajectory != (TRAJECTORY_REFS in launch["files"]):
            raise ValueError("Trajectory entry and references must be packaged together")
        geometry_count = sum((low, center, roll, feed, trajectory))
        if (settled and not tracked) or (tracked and not feed) or geometry_count > 1:
            raise ValueError("Conflicting geometry policies")
        if geometry_count and (kind is not None or checkpoint is not None):
            raise ValueError("The geometry releases have no model")
        if kind is not None:
            if kind not in offline_trial.CHUNKS.values():
                raise ValueError("Unknown chunk policy")
            _chunk_sources(source, kind)
            rebuilt = offline_trial.rebuild_chunk(expected, kind, checkpoint)
            return _match_zip(expected, rebuilt, candidate, launch)

        # Only execute the known packager. It reads and compiles the archived
        # policy modules without importing the candidate or calling its policy.
        folder = Path(tmp)
        builder = folder / "offline_package.py"
        builder.write_bytes(source("score_first/offline_package.py"))
        if digest(builder) != digest(Path(offline_package.__file__)):
            raise ValueError("Use the matching offline packager revision")
        package = runpy.run_path(str(builder))
        sources = SimpleNamespace(MODULES=package["MODULES"], module=package["module"])
        extra = () if checkpoint is None else ("advised_entry", "wrist_mlp")
        if geometry_count:
            if low:
                from participant.score_first import low_package as geometry
            elif center:
                from participant.score_first import center_package as geometry
            elif roll:
                from participant.score_first import roll_package as geometry
            elif presentation:
                if hold:
                    from participant.score_first import hold_package as geometry
                else:
                    from participant.score_first import presentation_package as geometry
                from participant.score_first import trajectory_package
                if source("score_first/trajectory_package.py") != Path(trajectory_package.__file__).read_bytes():
                    raise ValueError("Use the matching trajectory packager revision")
            elif trajectory:
                from participant.score_first import trajectory_package as geometry
            elif settled:
                from participant.score_first import settled_package as geometry
            elif tracked:
                from participant.score_first import tracked_package as geometry
            else:
                from participant.score_first import feed_package as geometry
            installed = Path(geometry.__file__)
            if source("score_first/" + installed.name) != installed.read_bytes():
                raise ValueError("Use the matching geometry packager revision")
            extra = geometry.EXTRA
        for name in (*sources.MODULES, *extra):
            (folder / f"{name}.py").write_bytes(source(f"score_first/{name}.py"))
        if geometry_count:
            rebuilt = geometry.build(expected, sources=sources)
        elif checkpoint is None:
            rebuilt = package["build"](expected)
        else:
            from participant.score_first import advised_package, wrist_mlp
            # These two installed modules supply the packager and checkpoint
            # reader. All policy modules, including the entry factory, come
            # from the release archive, even if the working tree has changed.
            if (source("score_first/advised_package.py") != Path(advised_package.__file__).read_bytes()
                    or digest(folder / "wrist_mlp.py") != digest(Path(wrist_mlp.__file__))):
                raise ValueError("Use the matching advised packager and model reader revision")
            rebuilt = advised_package.build(expected, checkpoint, sources=sources)
        _match_zip(expected, rebuilt, candidate, launch)


def check_run(run, launch):
    status = read(run / "trial.json")
    # Preserve fixed 150 s archives without runner timing. New trials always
    # record policy_load_s and must retain their timing file.
    steps, timing = offline_trial.checked_timing(
        run, launch, required="policy_load_s" in status or launch["steps"] == offline_trial.REVIEW)
    kind = launch.get("chunk")
    if kind is not None and (kind not in offline_trial.CHUNKS.values() or status.get("chunk") != kind
                             or status.get("image") != launch["image"] or not launch.get("image_id")
                             or status.get("image_id") != launch["image_id"]):
        raise ValueError("Inconsistent chunk launch image or policy")
    adaptive = launch.get("review_wrists", False)
    if (("wrist_review" in status) != adaptive or adaptive and (
            status.get("timing_sha256") != digest(run / "result/timing.json")
            or offline_trial.canonical(status["wrist_review"]) != offline_trial.canonical(timing["wrist_review"]))):
        raise ValueError("Offline wrist review or timing record changed")
    resources = read(run / "resources.json")
    if (status.get("complete") is not True or type(status.get("steps")) is not int or status["steps"] != steps
            or status.get("sim_s") != steps / 20 or not isinstance(status.get("inference_s"), dict)
            or type(status["inference_s"].get("n")) is not int or status["inference_s"]["n"] != steps
            or any(status.get(k) != v for k, v in resources.items())
            or (timing is not None and any(timing[k] != status.get(k) for k in ("policy_load_s", "loop_wall_s")
                                           if k in status or adaptive))
            or datetime.fromisoformat(resources["finished_kst"]).utcoffset() != timedelta(hours=9)):
        raise ValueError("Incomplete or inconsistent offline trial")
    report = read(run / "quantitative.json")
    if (report["valid"] is not True or offline_trial.canonical(pilot.analyze(run)) != offline_trial.canonical(report)
            or not math.isclose(report["inference_total_s"], status["inference_total_s"], abs_tol=1e-8)
            or not math.isclose(status["sim_plus_inference_s"], status["sim_s"] + status["inference_total_s"])):
        raise ValueError("Inconsistent offline result")
    if adaptive:
        report = dict(report, steps=steps, wrist_review=timing["wrist_review"])
    return report, resources["finished_kst"]


def mlp_activity(log, steps):
    """Count decisions across entry resets. Omit unverifiable optional telemetry."""
    if not log.is_file():
        return {}
    decisions = inferences = applied = 0
    previous = -1
    with log.open("rb") as stream:
        for line in stream:
            if line.startswith(b"PILOT-COMPLETE "):
                return dict(mlp_decisions=decisions, mlp_inferences=inferences, mlp_applied=applied)
            if not line.startswith(b"WristPrior "):
                continue
            try:
                event = json.loads(line.removeprefix(b"WristPrior "))
                step, reason, intent = event["step"], event["reason"], event["applied"]
                if (type(step) is not int or not previous < step < steps
                        or reason not in ("applied", "gated", "low_confidence", "no_history")
                        or (reason == "applied") != (intent is not None)
                        or (intent is not None and (intent != event["predicted"] or intent not in event["allowed"]))):
                    return {}
            except (KeyError, TypeError, ValueError):
                return {}
            previous = step
            decisions += 1
            inferences += reason != "no_history"
            applied += reason == "applied"
    return {}


def chunk_activity(log, steps, kind):
    """Only count complete, monotonic inference telemetry for this controller."""
    if not log.is_file():
        return {}
    previous, calls, applied = -1, 0, 0
    with log.open("rb") as stream:
        for line in stream:
            if line.startswith(b"PILOT-COMPLETE "):
                return dict(chunk_inferences=calls, chunk_applied=applied)
            if not line.startswith(b"WristChunk "):
                continue
            try:
                event = json.loads(line.removeprefix(b"WristChunk "))
                step, phase = event["step"], event["phase"]
                if (type(step) is not int or not previous < step < steps or event["kind"] != kind
                        or not isinstance(phase, str) or not phase.strip() or type(event["used"]) is not bool):
                    return {}
            except (KeyError, TypeError, ValueError):
                return {}
            previous = step
            calls += 1
            applied += event["used"]
    return {}


def prepare(run, *, revision, source_archive, candidate, version, checkpoint=None):
    """Return a public row, video and poster. Never update the shared gallery."""
    if not re.fullmatch("offline-[0-9]{2,}", version):
        raise ValueError("Expected an offline-NN release")
    launch = read(run / "launch.json")
    measured = "ordinal" in launch or "wrist_control/measured_entry.py" in launch["files"]
    if measured:
        from .measured_trial import LABELS, validate
        comparison = validate(launch, practice=False)
        if version != f"offline-{comparison.ordinal}":
            raise ValueError("Release and fixed comparison disagree")
        kind = comparison.chunk
        learned = comparison.model != "geometry"
    else:
        kind = offline_trial.CHUNKS.get(version)
        learned = version == "offline-02" or kind is not None
        if int(version[8:]) >= 14:
            raise ValueError("Expected a fixed comparison release")
    if learned != (checkpoint is not None):
        raise ValueError("Expected --checkpoint only for learned policies")
    if launch.get("chunk") != kind:
        raise ValueError("Release and chunk kind disagree")
    if (version == "offline-05") != (LOW_ENTRY in launch["files"]):
        raise ValueError("Release and low entry policy disagree")
    if (version == "offline-06") != (CENTER_ENTRY in launch["files"]):
        raise ValueError("Release and center entry policy disagree")
    if (version == "offline-07") != (ROLL_ENTRY in launch["files"]):
        raise ValueError("Release and roll entry policy disagree")
    if (version in ("offline-08", "offline-09", "offline-10")) != (FEED_ENTRY in launch["files"]):
        raise ValueError("Release and feed entry policy disagree")
    if (version in ("offline-09", "offline-10")) != (TRACKED_ENTRY in launch["files"]):
        raise ValueError("Release and tracked entry policy disagree")
    if (version == "offline-10") != (SETTLED_ENTRY in launch["files"]):
        raise ValueError("Release and settled entry policy disagree")
    if (measured or version == "offline-13") != (HOLD_ENTRY in launch["files"]):
        raise ValueError("Release and wrist retention policy disagree")
    if (measured or version in ("offline-12", "offline-13")) != (PRESENTATION_ENTRY in launch["files"]):
        raise ValueError("Release and presentation policy disagree")
    if (measured or version in ("offline-11", "offline-12", "offline-13")) != (TRAJECTORY_ENTRY in launch["files"]):
        raise ValueError("Release and trajectory entry policy disagree")
    verify_source(launch, revision, source_archive, candidate, checkpoint)
    report, finished = check_run(run, launch)
    seed = launch["seed"]
    steps = report["steps"] if launch.get("review_wrists") else launch["steps"]
    key = f"{version}-{seed}"
    row = dict(id=key, run=run.name, title=f"오프라인 {version[8:]} · 두 손목 진입 시험",
               seed=seed, sim_s=steps / 20, finished_kst=finished, valid=True, video=f"media/{key}.mp4",
               code=revision, zip_sha256=launch["zip_sha256"], result_sha256=report["result_sha256"],
               raw_points=report["raw_points"], success=report["success"],
               first_sleeve_points=report["score_items"]["first_sleeve"]["points"])
    if launch.get("review_wrists"):
        row["wrist_review"] = report["wrist_review"]
    if measured:
        row.update(title=f"오프라인 {comparison.ordinal} · {LABELS[comparison.model]} 손목 진입 시험",
                   ordinal=comparison.ordinal, model=comparison.model, variant=comparison.variant)
    elif kind is not None:
        label = "ACT" if kind == "act" else "SmolVLA"
        row.update(title=f"오프라인 {version[8:]} · {label} 손목 진입 시험", chunk_kind=kind)
        row.update(chunk_activity(run / "sim.log", steps, kind))
    elif checkpoint is not None:
        row["title"] = "오프라인 02 · MLP 보조 손목 진입 시험"
        row.update(mlp_activity(run / "sim.log", steps))
    elif version == "offline-05":
        row["title"] = "오프라인 05 · 밑단을 낮춰 손목 재진입"
    elif version == "offline-06":
        row["title"] = "오프라인 06 · 밑단 중앙 정렬과 양쪽 동시 상승 시험"
    elif version == "offline-07":
        row["title"] = "오프라인 07 · 첫 상승 전 왼쪽 집게 회전 시험"
    elif version == "offline-08":
        row["title"] = "오프라인 08 · 입구 폭을 지키며 두 집게를 옆으로 이동"
    elif version == "offline-09":
        row["title"] = "오프라인 09 · 관측한 높이 차이에 맞춰 밑단 높이 조정"
    elif version == "offline-10":
        row["title"] = "오프라인 10 · 양쪽 집게가 멈춘 뒤 높이 보정"
    elif version == "offline-13":
        row["title"] = "오프라인 13 · R11 경로로 첫 손목을 감싸고 반대 손 진입"
    elif version == "offline-12":
        row["title"] = "오프라인 12 · 회전 후 양쪽 집게를 함께 기울여 접근"
    elif version == "offline-11":
        row["title"] = "오프라인 11 · 성공 시연의 손끝 기준 자세와 RGB-D 보정"
    return render_publication(run, row, steps)


def render_publication(run, row, steps):
    """Render a verified reset run once, or compare an existing export with its evidence."""
    key = row["id"]
    out = run / "publication"
    video, poster = out / row["video"], out / f"media/{key}-poster.jpg"
    count = steps // publish.FRAME_STRIDE + 1
    if out.exists():
        row.update(publish.verify(video, poster, count))
        if offline_trial.canonical(read(out / "row.json")) != offline_trial.canonical(row):
            raise ValueError("Changed publication evidence")
    else:
        with TemporaryDirectory(dir=run) as tmp:
            stage = Path(tmp) / "publication"
            media = stage / "media"
            media.mkdir(parents=True)
            movie, cover = media / video.name, media / poster.name
            publish.render(run / "result/frames", movie, cover, row, count, duration_s=steps // 20)
            row.update(publish.verify(movie, cover, count))
            offline_trial.write(stage / "row.json", row)
            stage.rename(out)
    return row, video, poster


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--revision", required=True, help="Full Git commit ID of the staged release")
    parser.add_argument("--source-archive", required=True, type=Path)
    parser.add_argument("--zip", required=True, type=Path, dest="candidate")
    parser.add_argument("--checkpoint", type=Path, help="Private MLP NPZ or ACT/SmolVLA checkpoint folder")
    parser.add_argument("--version", required=True, help="Release ID such as offline-01")
    row, _, _ = prepare(**vars(parser.parse_args(argv)))
    print(json.dumps(row, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
