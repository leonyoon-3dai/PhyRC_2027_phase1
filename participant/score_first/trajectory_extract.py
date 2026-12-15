"""Extract public, wearer-relative pose references for the 18207 approach study.

Run offline with python -m participant.score_first.trajectory_extract RUN_DIR OUTPUT.json.
The final observation precedes the first elbow command. Public RGB-D supplies
the anchors. Measured poses supply the jaws, span and yaw. Public controller
targets supply the roll, pitch and extension. This module stays out of the ZIP.
"""
import argparse
import json
from pathlib import Path

import h5py
import numpy as np

from participant.initial_experiment.training_capture import check_decision_identity

from . import chunk_data, policy, transfer
from .check_zip import CP3, digest, read
from .wrist_recheck import supported_start


GALLERY = Path(__file__).resolve().parents[2]/"docs/initial-experiment/cp3-dec14/latest.json"
FIRST = 720
# Source directory, duration in ticks, last included observation, SHA-256 of
# launch, verified dispatch receipt and public RGB-D trace respectively.
SOURCES = {
    25: ("dev18207_c48139b8bb64", 2400, 2375,
         "4e121450a9be057b63d9c9b5554bb01a27a2eb56eb6837645cce5dad7917f3a7",
         "821aeaa9d2b94b9b0092a8772cf2a9fc02736af079983cf2f4491de0dd94e041",
         "4ae9507c4bbe212e19f71aee50ac52323eed16e6ef4e82751167e60b18da323d"),
    26: ("dev18207_4a5ac755d0f6", 3000, 1913,
         "fd9f9b4a9445c78affb3c0e381a2cb2560bf5527a2fe48458201451a932de591",
         "9d179c37a85c34f9d7604f4f99a8990718b08aa26e393f66823fc08a646fbf37",
         "51b0a49ae6ebacacee277697c8d497f8d37c37072744eb172ae62d9ccd18b955"),
}


def _verify(source):
    """Bind the two approved recordings to the original operator receipts."""
    template = next((k for k, spec in SOURCES.items() if source.name == spec[0]), None)
    if template is None:
        raise ValueError("Expected a reviewed V9.25 or V9.26 run on 18207")
    run, steps, last, launch_sha, receipt_sha, trace_sha = SOURCES[template]
    launch, receipt = source/"launch.json", source/"guide-decisions.json"
    if digest(launch) != launch_sha or digest(receipt) != receipt_sha:
        raise ValueError("Launch or operator receipt differs from the reviewed run")
    meta, guide = read(launch), read(receipt)
    version = f"v9-{template}"
    records = [r for r in read(GALLERY)["runs"] if r["id"] == f"{version}-18207"]
    if (len(records) != 1 or records[0]["valid"] is not True
            or not records[0]["run"] == meta["run"] == run
            or not records[0]["seed"] == meta["seed"] == 18207
            or not records[0]["sim_s"]*20 == meta["steps"] == steps
            or records[0]["zip_sha256"] != meta["zip_sha256"] or records[0]["code"] != meta["code"]
            or meta["purpose"] != "development" or meta["version"] != version or meta["cp3"] != CP3
            or guide["verified"] is not True or guide["operator"] != meta["operator"]):
        raise ValueError("Source disagrees with the verified development record")
    step, boundary = 0, None
    for choice in guide["choices"]:
        check_decision_identity(choice)
        if (choice["step"] != step or choice["ticks"] <= 0
                or choice["model"] != meta["guide_model"] or choice["effort"] != meta["guide_effort"]):
            raise ValueError("Inconsistent dispatch log")
        if boundary is None and choice["decision"]["stage"] == "elbow":
            boundary = choice
        step += choice["ticks"]
    if (step != steps or boundary is None or boundary["step"] != last
            or not supported_start(boundary.get("support_20hz"))
            or boundary["support_20hz"]["both_since"] + boundary["support_20hz"]["intervals"] != last):
        raise ValueError("Expected the verified wrist support boundary")
    path = source/"result/rgbd.hdf5"
    if digest(path) != trace_sha:
        raise ValueError("Public RGB-D trace differs from the reviewed run")
    return template, path


def _extract(trace, template):
    """Hand arrays use wearer left, right. Units are mm and degrees unless marked."""
    _, steps, last, *_ = SOURCES[template]
    times = trace["simulation_time_s"][:]
    if (not trace.attrs["complete"] or trace.attrs["policy_hz"] != 20
            or trace.attrs["n_obs"] != steps+1 or trace.attrs["n_actions"] != steps
            or times.shape != (steps+1,) or not np.allclose(np.diff(times), .05, atol=1e-7, rtol=0)):
        raise ValueError("Incomplete or misaligned recording")
    limbs, front = chunk_data._anchors(trace)
    axes = np.column_stack((np.cross(front, [0., 0., 1.]), front, [0., 0., 1.]))
    limbs = limbs[::-1]  # hands.estimate_limbs returns wearer right first.
    tips = limbs[:, 0]
    fields = ("base_pose_world", "grasp_pose_base", "controller_target")
    poses = {key: trace[key][FIRST:last+1] for key in fields}
    if any(len(v) != last-FIRST+1 or not np.isfinite(v).all() for v in poses.values()):
        raise ValueError("Missing or invalid public robot pose")
    rows = []
    for k in range(last-FIRST+1):
        obs = {key: value[k] for key, value in poses.items()}
        world = transfer.grasp_positions(obs, policy)
        if k == 0:
            # Match offline_entry.Entry. Keep identities even when the jaws cross.
            order = np.argsort((world @ axes)[:, 0])
        jaws = world[order]
        heading = np.stack([policy.rot(b)[:, 0] for b in obs["base_pose_world"][order]]) @ axes
        target = obs["controller_target"][order].astype(float)
        rows.append(dict(tick=k+FIRST, jaws=((jaws-tips) @ axes*1000).tolist(),
                         roll=np.rad2deg(target[:, 4]).tolist(),
                         yaw=np.rad2deg(np.arctan2(heading[:, 1], heading[:, 0])).tolist(),
                         span=float(np.linalg.norm(jaws[0]-jaws[1])*1000),
                         pitch=np.rad2deg(target[:, 3]).tolist(),
                         extension=(target[:, 1]*1000).tolist()))
    return dict(template=template, order=order.tolist(), axes=axes.tolist(),
                tip_world_m=tips.tolist(), limbs=((limbs-tips[:, None]) @ axes*1000).tolist(),
                rows=rows)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args(argv)
    template, path = _verify(args.source)
    with h5py.File(path, "r") as trace:
        data = json.dumps(_extract(trace, template), allow_nan=False)
    with args.output.open("x") as output:
        output.write(data+"\n")


if __name__ == "__main__":
    main()
