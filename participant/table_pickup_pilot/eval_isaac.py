"""Collect 73 seconds of public actions and five camera views with the pinned CP3 scorer."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
from time import perf_counter

STEPS = 1460
SEED = 42


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--checkpoint", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--steps", type=int, default=STEPS)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--prefix", type=Path, help="Research stages only: replay held-out public actions before scoring")
    parser.add_argument("--stage", type=int, choices=[1, 2, 3, 5, 6], help="Verified stage of the local comparison")
    parser.add_argument("--instruction", help="Shared stage instruction for a local research trial")
    parser.add_argument("--training-origin", type=Path, help="Private Astra training-origin metadata; enables DatasetWriter")
    args = parser.parse_args()
    origin = json.loads(args.training_origin.read_bytes()) if args.training_origin else None
    if args.training_origin and (not isinstance(origin, dict) or origin.get("purpose") != "training_collection" or origin.get("split") != "train"
                   or origin.get("model_id") != "gpt-6.2-astra" or origin.get("root_seed") != args.seed
                   or args.output.parent.parent.name != "initial-collection"):
        parser.error("Training capture requires its separate collection lane and matching Astra provenance")
    if args.stage in (2, 3) and not args.prefix:
        parser.error("the stage start check requires a replayable prefix")
    if args.instruction:
        os.environ["PHYRC_STAGE_INSTRUCTION"] = args.instruction
    if not 1 <= args.steps <= 18000 or args.seed < 0:
        parser.error("invalid seed or horizon")
    sys.path[:0] = ["/project/src/PhyRC_Sim", "/scripts"]
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", XLA_PYTHON_CLIENT_PREALLOCATE="false")
    from policy_cli import install_failure_handler

    install_failure_handler()
    from Policy.environment import DressingEnv
    from Policy.evaluation_live import EvaluationSession
    from Env_Config.Randomization import spawn_randomization_enabled
    import numpy as np
    from PIL import Image

    if not spawn_randomization_enabled() or os.environ["PHYRC_SOURCE_DIRTY"] != "0":
        raise ValueError("Expected clean, randomized official CP3")
    if os.environ["PHYRC_SOURCE_COMMIT"] != "2d949c3addc9c224342bf4b9cafbf164d4dcc4cb":
        raise ValueError("Unexpected official source commit")

    prefix = np.load(args.prefix, allow_pickle=False) if args.prefix else np.empty((0, 2, 9), np.float32)
    if (prefix.ndim != 3 or prefix.shape[1:] != (2, 9) or prefix.dtype != np.float32
            or not np.isfinite(prefix).all() or (np.abs(prefix) > 1).any()):
        raise ValueError("Expected a bounded public float32 (n,2,9) action prefix")
    env = DressingEnv(profile="actor_rgbd", max_episode_steps=len(prefix) + args.steps)
    session = EvaluationSession.for_policy(env, args.output / "episodes")
    args.output.mkdir(exist_ok=False, parents=True)
    images = args.output / "frames"
    images.mkdir()
    adapter = args.bundle / "policy.py"
    spec = importlib.util.spec_from_file_location("phyrc_pilot_policy", adapter)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    load_started = perf_counter()
    agent = module.load_policy(
        checkpoint=args.checkpoint, observation_space=env.observation_space, action_space=env.action_space
    )
    load_time = perf_counter() - load_started
    obs, info = env.reset(seed=args.seed)
    check_entry = args.stage in (2, 3)
    if check_entry:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from probe_starts import entry_check, grasp_metrics
        first_checked = len(prefix) if args.stage == 2 else max(0, len(prefix) - 20)
        observed = []
    for boundary in range(len(prefix) + 1):
        if check_entry and boundary >= first_checked:
            observed.append({"step": boundary, **grasp_metrics(env)})
        if boundary < len(prefix):
            obs, _, done, truncated, _ = env.step(prefix[boundary])
            if done or truncated:
                raise RuntimeError("Precondition replay failed before the stage")
    if check_entry:
        report = entry_check(args.stage, args.seed, sha256(args.prefix), observed, obs, info["garment_spawn"])
        (args.output / "start-check.json").write_text(json.dumps(report, allow_nan=False, indent=2) + "\n")
        if not report["eligible"]:
            env.close()
            raise RuntimeError(f"Stage {args.stage} failed its start check; see start-check.json")
    if hasattr(agent, "reset"):
        agent.reset()
    meta = dict(
        mode="policy",
        zero_policy=False,
        profile="actor_rgbd",
        seed=args.seed,
        stage_instruction=args.instruction,
        prefix_steps=len(prefix),
        prefix_sha256=sha256(args.prefix) if args.prefix else None,
        policy_sha256=sha256(adapter),
        checkpoint_sha256=sha256(args.checkpoint) if args.checkpoint else None,
        source_commit=info["source_commit"],
        source_sha256=info["source_sha256"],
        human_spawn=info["human_spawn"],
        garment_spawn=info["garment_spawn"],
    )
    session.start(meta)
    fields = (
        "base_pose_world",
        "grasp_pose_base",
        "fingertip_position_base",
        "fingertip_origin_distance",
        "gripper_close_command",
    )
    public = {key: [] for key in fields}
    actions, latencies = [], []
    started = perf_counter()
    writer = None
    try:
        if origin:
            from Policy.training_dataset import DatasetWriter
            writer = DatasetWriter(args.output.parent / "capture", env.contract, {**meta, **origin})
            writer.start_episode({**origin, "episode_id": info["episode_id"], "replayed_before_capture": len(prefix)})
        for step in range(args.steps + 1):
            for key in fields:
                public[key].append(np.asarray(obs[key], dtype=np.float32).copy())
            if step % 4 == 0:
                # Public camera order is the official contract order; label and tile on the host.
                rgb = np.asarray(obs["rgb"])
                if rgb.shape != (5, 256, 256, 3) or rgb.dtype != np.uint8:
                    raise ValueError(f"Unexpected camera data {rgb.shape} {rgb.dtype}")
                Image.fromarray(np.concatenate(rgb, axis=1)).save(images / f"{step:04d}.jpg", quality=92)
            if step == args.steps:
                break
            tic = perf_counter()
            action = np.asarray(agent(obs))
            latencies.append(perf_counter() - tic)
            if (
                action.shape != (2, 9)
                or action.dtype != np.float32
                or not np.isfinite(action).all()
                or (np.abs(action) > 1).any()
            ):
                raise ValueError("Invalid 2x9 float32 policy action")
            actions.append(action.copy())
            before = obs
            obs, _, done, truncated, _ = env.step(action)
            if writer:
                writer.append(before, action, obs, start_tick=step * 12, end_tick=(step + 1) * 12,
                              audit={"operator_source_code": np.uint8(1)})
            if done or truncated != (step + 1 == args.steps) or not session.active:
                raise RuntimeError(f"Unexpected environment or scorer termination at action {step + 1}")
            if (step + 1) % 200 == 0:
                print(f"Completed {step + 1}/{args.steps} actions", flush=True)
        result = session.finish(reason=f"fixed_{args.steps}_action_horizon")
        if not result["valid"]:
            raise RuntimeError("Invalid official result")
        np.savez_compressed(
            args.output / "actions.npz", actions=np.stack(actions), inference_s=latencies, **public
        )
        timing = dict(
            seed=args.seed,
            stage_instruction=args.instruction,
            prefix_steps=len(prefix),
            prefix_sha256=sha256(args.prefix) if args.prefix else None,
            actions=len(actions),
            policy_load_s=load_time,
            inference_s=sum(latencies),
            loop_wall_s=perf_counter() - started,
        )
        if "jax" in sys.modules:
            device = sys.modules["jax"].devices()[0]
            stats = device.memory_stats() or {}
            timing["jax_platform"] = device.platform
            timing["jax_device_kind"] = device.device_kind
            timing["jax_allocator_bytes"] = {
                k: int(stats[k])
                for k in ("bytes_in_use", "peak_bytes_in_use", "bytes_reserved", "peak_bytes_reserved")
                if k in stats
            }
        (args.output / "timing.json").write_text(json.dumps(timing, indent=2) + "\n")
        if writer:
            writer.finish_episode("training_stage_horizon", result=result, valid=True)
            writer.close(complete=True)
        print("PILOT-COMPLETE", timing, flush=True)
    finally:
        if writer and not writer.closed:
            writer.close(complete=False)
        if session.active:
            session.finish(reason="runner_error", valid=False, take_final=False)
        env.close()


if __name__ == "__main__":
    main()
