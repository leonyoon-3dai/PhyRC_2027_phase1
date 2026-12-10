"""Replay held-out public actions in clean CP3 and save RGB evidence before allocating a stage."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

CP3 = "2d949c3addc9c224342bf4b9cafbf164d4dcc4cb"



def pose_metrics(obs, spawn):
    import numpy as np
    from Policy.state import rotation

    center = np.asarray(spawn["table_center_world_m"])
    size = np.asarray(spawn["table_size_m"])
    jaws = np.asarray([b[:3] + rotation(b[3:]) @ g[:3] for b, g in
                       zip(obs["base_pose_world"], obs["grasp_pose_base"])])
    xy = np.linalg.norm(np.maximum(np.abs(jaws[:, :2] - center[:2]) - size[:2] / 2, 0), axis=1)
    dz = jaws[:, 2] - center[2] - size[2] / 2
    return {"jaw_xy_distance_m": xy.tolist(), "jaw_dz_m": dz.tolist()}


def grasp_metrics(env):
    from Policy.state import array
    from Policy.evaluation_live import grasp_health

    health = grasp_health(env.cloths, env.rigs, env.stage)
    anchors = []
    for rig, state in zip(env.rigs, health):
        if state["attached"]:
            held = rig["state"]
            mask = array(held["_grab_anchor_mask"]).astype(bool)
            anchors.append(set(array(held["grabbed"][1]).astype(int)[mask].tolist()))
        else:
            anchors.append(set())
    distinct = bool(anchors[0] and anchors[1] and anchors[0].isdisjoint(anchors[1]))
    return {"attachment": health, "disjoint_anchor_sets": distinct}


def entry_check(stage, seed, prefix_sha256, observed, obs, spawn):
    import numpy as np
    from eval_visibility import blue_patch, CAMS

    terminal = observed[-1]
    result = {"stage": stage, "seed": seed, "prefix_sha256": prefix_sha256, "boundary": terminal["step"],
              "control_hz": 20, "checked_before_first_policy_action": True,
              "first_checked_boundary": observed[0]["step"], "at_boundary": terminal}
    if stage == 2:
        terminal.update(pose_metrics(obs, spawn))
        rgb = np.asarray(obs["rgb"])
        if rgb.shape != (5, 256, 256, 3) or rgb.dtype != np.uint8:
            raise ValueError("Invalid CP3 camera observations for start check")
        pixels = {cam: blue_patch(view)[0] for cam, view in zip(CAMS, rgb)}
        reachable = [xy <= .2 and abs(dz) <= .2 for xy, dz in
                     zip(terminal["jaw_xy_distance_m"], terminal["jaw_dz_m"])]
        checks = {"target_blue_patch_visible": any(pixels.values()), "jaw_near_table": any(reachable),
                  "both_jaws_unattached": not any(x["attached"] for x in terminal["attachment"])}
        result.update(blue_patch_pixels=pixels, near_table_by_jaw=reachable)
    elif stage == 3:
        consecutive = 0
        next_boundary = terminal["step"]
        for row in reversed(observed):
            if row["step"] != next_boundary or not row["disjoint_anchor_sets"] or not all(
                x["attached"] and x["anchor_count"] > 0 and x["anchor_p95_error_m"] <= .035
                for x in row["attachment"]
            ):
                break
            consecutive += 1
            next_boundary -= 1
        retained_s = max(0, consecutive - 1) / 20
        result.update(continuous_bilateral_hold_at_least_s=retained_s)
        checks = {"distinct_healthy_bilateral_hold_for_one_second": retained_s >= 1}
    else:
        raise ValueError("Unexpected stage for this start check")
    return {**result, "checks": checks, "eligible": all(checks.values())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidates", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if os.environ.get("PHYRC_SOURCE_COMMIT") != CP3 or os.environ.get("PHYRC_SOURCE_DIRTY") != "0":
        raise ValueError("Run the probe in the unmodified official CP3 simulation")
    import numpy as np
    from PIL import Image
    sys.path[:0] = ["/project/src/PhyRC_Sim", "/scripts"]
    from policy_cli import install_failure_handler
    install_failure_handler()
    from Policy.environment import DressingEnv
    from Env_Config.Randomization import spawn_randomization_enabled

    if not spawn_randomization_enabled():
        raise ValueError("Expected the randomized official reset")
    plan = json.loads(args.candidates.read_bytes())
    groups = {}
    for row in plan["rows"]:
        path = args.candidates.parent / row["public_action_file"]
        if hashlib.sha256(path.read_bytes()).hexdigest() != row["action_npy_sha256"]:
            raise ValueError("Source action prefix changed")
        a = np.load(path, allow_pickle=False)
        if (a.shape != (row["stop"], 2, 9) or a.dtype != np.float32 or
                not np.isfinite(a).all() or (np.abs(a) > 1).any() or row["start"] != 0):
            raise ValueError("Invalid public action prefix")
        groups.setdefault(row["seed"], []).append((row, a))
    args.output.mkdir(mode=0o770, parents=True, exist_ok=False)
    env = DressingEnv(profile="actor_rgbd", max_episode_steps=1+max(r["stop"] for r in plan["rows"]))
    try:
        for seed, rows in groups.items():
            dest = args.output / str(seed)
            dest.mkdir()
            _, actions = max(rows, key=lambda item: len(item[1]))
            if any(not np.array_equal(a, actions[:len(a)]) for _, a in rows):
                raise ValueError("Stage prefixes at the same seed must share the same commands")
            obs, info = env.reset(seed=seed)
            table = info["garment_spawn"]
            metrics = []

            boundaries = {row["stop"] for row, _ in rows}
            inspection = {0, *(b-offset for b in boundaries for offset in (0, 4, 12) if b >= offset)}
            for step in range(len(actions) + 1):
                # These measurements are computed by the supervisor during replay only.
                # The controller receives the recorded public action sequence.
                metrics.append({"step": step, **pose_metrics(obs, table), **grasp_metrics(env)})
                if step in inspection:
                    rgb = np.asarray(obs["rgb"])
                    if rgb.shape != (5, 256, 256, 3) or rgb.dtype != np.uint8:
                        raise ValueError("Unexpected public camera observations")
                    Image.fromarray(np.concatenate(rgb, axis=1)).save(dest / f"obs-{step:04d}.png")
                if step < len(actions):
                    obs, _, done, truncated, _ = env.step(actions[step])
                    if done or truncated:
                        raise RuntimeError(f"Replay at seed {seed} stopped at {step + 1}")
            report = {"cp3": CP3, "seed": seed, "public_actions_replayed": len(actions),
                      "inspected_observations": sorted(inspection),
                      "prefixes": [r["action_npy_sha256"] for r, _ in rows],
                      "stage_eligibility": "awaiting visual review of clean CP3 replay"}
            (dest / "metrics.json").write_text(json.dumps(metrics, allow_nan=False) + "\n")
            (dest / "replay.json").write_text(json.dumps(report, indent=2) + "\n")
            print(f"Recorded seed {seed}", flush=True)
    finally:
        env.close()


if __name__ == "__main__":
    main()
