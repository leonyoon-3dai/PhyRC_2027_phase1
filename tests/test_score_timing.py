"""Offline timing checks using synthetic, closed pilot files."""

import hashlib
import json
import sys

import numpy as np
import pytest

from participant.initial_experiment.training_capture import ACTOR_CONFIG
from participant.score_first import timing


def save(path, value):
    path.write_text(json.dumps(value))


def pilot(run, mode="operator"):
    result = run / "result"
    result.mkdir()
    launch = {"version": "v9-17", "run": run.name, "steps": 8}
    actions = np.arange(8 * 2 * 9, dtype=np.float32).reshape(8, 2, 9) / 200
    latency = np.full(8, 0.25)
    if mode != "none":
        launch.update(
            guide_model=ACTOR_CONFIG["model"], guide_effort=ACTOR_CONFIG["effort"]
        )
        guide = {"verified": True, "outcome": "verified", "choices": []}
        if mode == "operator":
            launch["operator"] = guide["operator"] = {"window": 2}
        for n, (start, end, seconds, count) in enumerate(
            [(0, 1, 1, 8), (1, 4, 3, 15), (4, 5, 6, 2), (5, 8, 10, 6)]
        ):
            if mode == "guided" and n < 2:
                continue
            latency[start] += seconds
            digest = hashlib.sha256(actions[start:end].tobytes()).hexdigest()
            item = dict(
                **ACTOR_CONFIG,
                cli_usage_model=ACTOR_CONFIG["model"],
                step=start,
                next_boundary=end,
                interval_actions_sha256=digest,
                decision={"method": "tilt"},
                actor_seconds=seconds,
                usage={
                    "input_tokens": 2 * count,
                    "cached_input_tokens": count,
                    "output_tokens": count,
                },
            )
            if mode == "operator":
                item.update(
                    window=n // 2,
                    index=n % 2,
                    ticks=end - start,
                    commanded_sha256=digest,
                    decision={
                        "stage": "recover" if n % 2 else "grasp",
                        "observation": "private",
                    },
                )
            guide["choices"].append(item)
        save(run / "guide-decisions.json", guide)
    np.savez(result / "actions.npz", actions=actions, inference_s=latency)
    save(run / "launch.json", launch)
    save(run / "resources.json", {"wall_s": 31, "gpu_peak_mib": 9321})
    save(
        result / "timing.json",
        {"actions": 8, "inference_s": float(latency.sum()), "loop_wall_s": 29},
    )


def test_operator_horizon_must_agree_with_launch(tmp_path):
    pilot(tmp_path)
    for name in ("launch.json", "guide-decisions.json"):
        path = tmp_path / name
        data = json.loads(path.read_text())
        data["operator"]["steps"] = 2400
        save(path, data)
    with pytest.raises(ValueError, match="horizon"):
        timing.analyze(tmp_path)


def test_operator_nested_timers_window_reset_and_repeated_stages(tmp_path):
    pilot(tmp_path)
    report = timing.analyze(tmp_path)
    assert (report["sim_s"], report["wall_s"], report["gpu_peak_mib"]) == (
        0.4,
        31,
        9321,
    )
    assert (report["actor_s"], report["other_dispatch_s"], report["dispatch_s"]) == (
        20,
        2,
        22,
    )
    assert (
        report["non_dispatch_s"],
        report["loop_non_dispatch_s"],
        report["outside_loop_s"],
    ) == (9, 7, 2)
    gpt = report["gpt"]
    assert (gpt["mode"], gpt["windows"], gpt["count"], gpt["ticks"]) == (
        "operator",
        2,
        4,
        8,
    )
    assert (gpt["mean_s"], gpt["p50_s"], gpt["max_s"]) == (5, 4.5, 10)
    assert gpt["p95_s"] == pytest.approx(9.4)
    assert gpt["tokens"] == {
        "input_tokens": 42,
        "cached_input_tokens": 21,
        "output_tokens": 21,
    }
    assert [r["tokens"]["input_tokens"] for r in gpt["calls"]] == [16, 14, 4, 8]
    assert [r["dispatch_s"] for r in gpt["calls"]] == [1.25, 3.25, 6.25, 10.25]
    recover = gpt["by_stage"]["recover"]
    assert (recover["count"], recover["ticks"], recover["mean_ticks"]) == (2, 6, 3)
    assert (
        recover["actor_s"],
        recover["mean_s"],
        recover["tokens"]["input_tokens"],
    ) == (13, 6.5, 22)
    assert "private" not in json.dumps(report, allow_nan=False)


def test_legacy_guidance_starts_after_local_control(tmp_path):
    pilot(tmp_path, "guided")
    gpt = timing.analyze(tmp_path)["gpt"]
    assert (gpt["mode"], gpt["windows"], gpt["count"], gpt["ticks"]) == (
        "guided",
        1,
        2,
        4,
    )
    assert gpt["by_stage"]["tilt"]["actor_s"] == 16
    assert gpt["calls"][0]["step"] == 4 and gpt["calls"][-1]["next_boundary"] == 8
    assert gpt["tokens"]["output_tokens"] == 6


def test_local_policy_cli_without_optional_loop_timer(tmp_path, monkeypatch, capsys):
    pilot(tmp_path, "none")
    (tmp_path / "result/timing.json").unlink()
    monkeypatch.setattr(sys, "argv", ["timing", str(tmp_path)])
    timing.main()
    report = json.loads(capsys.readouterr().out)
    assert (
        report["loop_wall_s"]
        is report["loop_non_dispatch_s"]
        is report["outside_loop_s"]
        is None
    )
    assert report["dispatch_s"] == report["other_dispatch_s"] == 2
    assert report["non_dispatch_s"] == 29 and report["actor_s"] == 0
    gpt = report["gpt"]
    assert gpt["mode"] == "none" and gpt["count"] == 0 and gpt["mean_s"] is None
    assert not gpt["calls"] and not gpt["by_stage"]


@pytest.mark.parametrize(
    "bad",
    [
        {"step": 0},
        {"next_boundary": 3},
        {"ticks": 5},
        {"window": 1, "index": 0},
        {"actor_seconds": 3.5},
        {"actor_seconds": float("nan")},
        {"interval_actions_sha256": "0" * 64},
        {"cli_usage_model": None},
        {"usage": {"input_tokens": 10, "cached_input_tokens": 5, "output_tokens": 5}},
    ],
)
def test_invalid_evidence_never_counted(tmp_path, bad):
    pilot(tmp_path)
    path = tmp_path / "guide-decisions.json"
    guide = json.loads(path.read_text())
    guide["choices"][1].update(bad)
    save(path, guide)
    with pytest.raises(ValueError):
        timing.analyze(tmp_path)


def test_unverified_or_missing_evidence_never_means_zero_calls(tmp_path):
    pilot(tmp_path)
    path = tmp_path / "guide-decisions.json"
    guide = json.loads(path.read_text())
    save(path, dict(guide, verified=False))
    with pytest.raises(ValueError, match="unverified"):
        timing.analyze(tmp_path)
    path.unlink()
    with pytest.raises(ValueError, match="Missing"):
        timing.analyze(tmp_path)


@pytest.mark.parametrize(
    "latencies", [[1] * 7, [float("nan")] * 8, [-1] * 8, [4] * 8, [1] * 8]
)
def test_invalid_incomplete_or_inconsistent_policy_timing(tmp_path, latencies):
    pilot(tmp_path, "none")
    np.savez(tmp_path / "result/actions.npz", inference_s=latencies)
    with pytest.raises(ValueError):
        timing.analyze(tmp_path)
