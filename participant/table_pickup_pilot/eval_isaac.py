"""Collect public actions and five camera views with the pinned CP3 scorer."""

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


# Keep this runner standalone. The pilot copies only eval_isaac.py into CP3.
# Use an explicit actor_rgbd allowlist, never env.info, evaluator or policy internals.
RGBD_FIELDS = {
    "joint_position": ("float32", (2, 13)),
    "joint_velocity": ("float32", (2, 13)),
    "base_pose_world": ("float32", (2, 7)),
    "base_twist_world": ("float32", (2, 6)),
    "grasp_pose_base": ("float32", (2, 7)),
    "fingertip_position_base": ("float32", (2, 2, 3)),
    "fingertip_origin_distance": ("float32", (2, 1)),
    "controller_target": ("float32", (2, 9)),
    "gripper_close_command": ("bool", (2, 1)),
    "simulation_time_s": ("float64", ()),
    "rgb": ("uint8", (5, 256, 256, 3)),
    "depth": ("float32", (5, 256, 256, 1)),
    "depth_valid": ("bool", (5, 256, 256, 1)),
    "previous_action": ("float32", (2, 9)),
}


def rgbd_file(path, steps):
    """Private development evidence. Action i connects boundaries i and i+1."""
    import h5py

    trace = h5py.File(path, "x")
    try:
        trace.attrs.update(complete=False, n_obs=0, n_actions=0, policy_hz=20)
        for key, (dtype, shape) in RGBD_FIELDS.items():
            options = {}
            if key in ("rgb", "depth", "depth_valid"):
                options = dict(chunks=(1, *shape), compression="lzf", shuffle=key == "depth", fletcher32=True)
            trace.create_dataset(key, shape=(steps + 1, *shape), dtype=dtype, **options)
        trace.create_dataset("actions", shape=(steps, 2, 9), dtype="float32")
        return trace
    except Exception:
        trace.close()
        raise


def record_boundary(trace, step, obs, previous_action):
    """Capture the actual observation before calling the policy, including the terminal frame."""
    import numpy as np

    if step != trace.attrs["n_obs"] or step > len(trace["actions"]):
        raise ValueError("Nonconsecutive RGB-D boundaries")
    if step:
        dt = float(obs["simulation_time_s"]) - trace["simulation_time_s"][step - 1]
        if not np.isclose(dt, .05, atol=1e-7, rtol=0) or not np.array_equal(obs["previous_action"], previous_action):
            raise ValueError("RGB-D time/action mismatch")
        trace["actions"][step - 1] = previous_action
    for key, (dtype, shape) in RGBD_FIELDS.items():
        value = np.asarray(obs[key])
        if value.shape != shape or value.dtype != dtype:
            raise ValueError(f"Unexpected RGB-D field {key}: {value.shape}, {value.dtype}")
        trace[key][step] = value
    trace.attrs.update(n_obs=step + 1, n_actions=step, complete=step == len(trace["actions"]))
    trace.flush()


def verify_rgbd(path, actions):
    """Cross-check against actions.npz without consulting the score or audit."""
    import h5py
    import numpy as np

    n = len(actions)
    with h5py.File(path, "r") as trace:
        if (not trace.attrs["complete"] or trace.attrs["policy_hz"] != 20 or
                trace.attrs["n_obs"] != n + 1 or trace.attrs["n_actions"] != n or
                set(trace) != set(RGBD_FIELDS) | {"actions"} or
                any(trace[k].shape != (n + 1, *shape) or trace[k].dtype != dtype
                    for k, (dtype, shape) in RGBD_FIELDS.items()) or
                not np.allclose(np.diff(trace["simulation_time_s"][:]), .05, atol=1e-7, rtol=0) or
                trace["actions"].dtype != np.float32 or not np.array_equal(trace["actions"][:], actions) or
                not np.array_equal(trace["previous_action"][1:], actions)):
            raise ValueError("Incomplete or inconsistent RGB-D trace")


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
    parser.add_argument("--record-rgbd", action="store_true", help="Private lossless 20 Hz development trace")
    args = parser.parse_args()
    if args.record_rgbd and (args.training_origin or args.prefix or args.stage or args.instruction):
        parser.error("RGB-D diagnostics require a fresh development run")
    origin = json.loads(args.training_origin.read_bytes()) if args.training_origin else None
    if args.training_origin:
        # This standalone runner is copied without the host actor or training modules.
        expected = dict(purpose="training_collection", split="train", operator_source="gpt",
                        model_id="gpt-6.3-astra", effort="ultra", cli_version="codex-cli 0.177.4",
                        root_seed=args.seed, source_group=f"astra-training-seed-{args.seed}",
                        source=args.output.parent.name, stage=args.stage, friction=0.5, first_new_action=0)
        if (not isinstance(origin, dict) or any(origin.get(k) != v for k, v in expected.items())
                or args.seed in {42, 43, 240, 435, 531, 18207, 26385, 30481, 80131, 92821}
                or args.stage is None or args.output.parent.parent.name != "initial-collection"):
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
    trace = None
    try:
        if args.record_rgbd:
            trace = rgbd_file(args.output / "rgbd.hdf5", args.steps)
        if origin:
            from Policy.training_dataset import DatasetWriter
            writer = DatasetWriter(args.output.parent / "capture", env.contract, {**meta, **origin})
            writer.start_episode({**origin, "episode_id": info["episode_id"], "replayed_before_capture": len(prefix)})
        for step in range(args.steps + 1):
            if trace is not None:
                record_boundary(trace, step, obs, actions[-1] if step else None)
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
        if trace is not None:
            trace.close()
        if writer and not writer.closed:
            writer.close(complete=False)
        if session.active:
            session.finish(reason="runner_error", valid=False, take_final=False)
        env.close()


if __name__ == "__main__":
    main()
