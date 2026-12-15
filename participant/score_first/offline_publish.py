"""Verify a closed autonomous CP3 run and stage its public RGB gallery files locally.

Use the candidate ZIP and a participant tar from git archive at --revision.
For offline-02 also pass the private fitted model with --checkpoint.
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

from participant.score_first import check_zip, offline_package, offline_trial, pilot, publish
from participant.score_first.check_zip import digest, read


def verify_source(launch, revision, source_archive, candidate, checkpoint=None):
    """Bind the archived runner, launcher and policy code to launch.json."""
    if not re.fullmatch("[0-9a-f]{40}", revision) or launch.get("code", revision) != revision:
        raise ValueError("Invalid source revision")
    with tarfile.open(source_archive) as archive, TemporaryDirectory() as tmp:
        if archive.pax_headers.get("comment") != revision:
            raise ValueError("Source archive revision mismatch")

        def source(name):
            entry = archive.getmember("participant/" + name)
            if not entry.isfile():
                raise ValueError("Expected a regular source file")
            return archive.extractfile(entry).read()

        for name, field in (("score_first/offline_trial.py", "launcher_sha256"),
                            ("table_pickup_pilot/eval_isaac.py", "runner_sha256")):
            if hashlib.sha256(source(name)).hexdigest() != launch[field]:
                raise ValueError("Launcher or runner differs from source revision")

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
        for name in (*sources.MODULES, *extra):
            (folder / f"{name}.py").write_bytes(source(f"score_first/{name}.py"))
        expected = folder / "expected.zip"
        if checkpoint is None:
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
        with ZipFile(expected) as z:
            files = {key: hashlib.sha256(z.read(key)).hexdigest() for key in z.namelist()}
        if rebuilt != digest(candidate) or rebuilt != launch["zip_sha256"] or files != launch["files"]:
            raise ValueError("Candidate ZIP or launch file hashes differ from source revision")


def check_run(run, launch):
    seed = launch["seed"]
    steps = offline_trial.STEPS
    name, template = pilot.runner_args(seed, steps)
    command = [arg.replace(name, run.name) for arg in template] + ["--record-rgbd"]
    if (launch["version"] != "offline" or launch["purpose"] != "development"
            or launch["run"] != run.name or not re.fullmatch(f"dev{seed}_[a-f0-9]{{12}}", run.name)
            or launch["cp3"] != check_zip.CP3 or launch["image"] != check_zip.BASE
            or launch["steps"] != steps or launch["command"] != command
            or "operator" in launch or "guide_model" in launch):
        raise ValueError("Expected a fresh autonomous development launch")
    status = read(run / "trial.json")
    resources = read(run / "resources.json")
    if (status["complete"] is not True or status["steps"] != steps or status["sim_s"] != steps / 20
            or status["inference_s"]["n"] != steps or any(status.get(k) != v for k, v in resources.items())
            or datetime.fromisoformat(resources["finished_kst"]).utcoffset() != timedelta(hours=9)):
        raise ValueError("Incomplete or inconsistent offline trial")
    report = read(run / "quantitative.json")
    if (report["valid"] is not True or pilot.analyze(run) != report
            or not math.isclose(report["inference_total_s"], status["inference_total_s"], abs_tol=1e-8)
            or not math.isclose(status["sim_plus_inference_s"], status["sim_s"] + status["inference_total_s"])):
        raise ValueError("Inconsistent offline result")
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


def prepare(run, *, revision, source_archive, candidate, version, checkpoint=None):
    """Return a public row, video and poster. Never update the shared gallery."""
    if not re.fullmatch("offline-[0-9]{2,}", version):
        raise ValueError("Expected an offline-NN release")
    if (version == "offline-02") != (checkpoint is not None):
        raise ValueError("Pass --checkpoint only and always for offline-02")
    launch = read(run / "launch.json")
    verify_source(launch, revision, source_archive, candidate, checkpoint)
    report, finished = check_run(run, launch)
    seed, steps = launch["seed"], launch["steps"]
    key = f"{version}-{seed}"
    row = dict(id=key, run=run.name, title=f"오프라인 {version[8:]} · 두 손목 진입 시험",
               seed=seed, sim_s=steps / 20, finished_kst=finished, valid=True, video=f"media/{key}.mp4",
               code=revision, zip_sha256=launch["zip_sha256"], result_sha256=report["result_sha256"],
               raw_points=report["raw_points"], success=report["success"],
               first_sleeve_points=report["score_items"]["first_sleeve"]["points"])
    if checkpoint is not None:
        row["title"] = "오프라인 02 · MLP 보조 손목 진입 시험"
        row.update(mlp_activity(run / "sim.log", steps))
    out = run / "publication"
    video, poster = out / row["video"], out / f"media/{key}-poster.jpg"
    count = steps // publish.FRAME_STRIDE + 1
    if out.exists():
        row.update(publish.verify(video, poster, count))
        if read(out / "row.json") != row:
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
    parser.add_argument("--checkpoint", type=Path, help="Private model.npz for offline-02 only")
    parser.add_argument("--version", required=True, help="Release ID such as offline-01")
    row, _, _ = prepare(**vars(parser.parse_args(argv)))
    print(json.dumps(row, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
