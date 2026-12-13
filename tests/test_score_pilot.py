import json
import numpy as np
import pytest

from participant.score_first.pilot import analyze, CP3


def test_non_scoring_pilot_and_frame_gap(tmp_path):
    n = 8
    launch = dict(steps=n, seed=42, files={"policy.py": "demo"})
    (tmp_path/"launch.json").write_text(json.dumps(launch))
    folder = tmp_path/"result"
    episode = folder/"episodes"/"sample"
    episode.mkdir(parents=True)
    meta = dict(source_commit=CP3, seed=42, prefix_steps=0, stage_instruction=None, policy_sha256="demo")
    record = dict(valid=True, metadata=meta, result=dict(success=False, raw_points=0.))
    (episode/"result.json").write_text(json.dumps(record))
    (episode/"samples.jsonl").write_text("\n".join(
        json.dumps(dict(time_s=i/20, gripper_holding=[False]*2, gripper_lifted=[False]*2,
                        pickup_diagnostics=[dict(attached=False)]*2)) for i in range(n+1)))
    np.savez(folder/"actions.npz", actions=np.zeros((n, 2, 9), np.float32), inference_s=np.zeros(n))
    (folder/"frames").mkdir()
    for i in range(0, n+1, 4):
        (folder/f"frames/{i:04d}.jpg").touch()
    result = analyze(tmp_path)
    assert result["valid"] and result["raw_points"] == 0
    assert result["simultaneous_lift"]["longest_s"] == 0
    (folder/"frames/0004.jpg").unlink()
    with pytest.raises(ValueError):
        analyze(tmp_path)
