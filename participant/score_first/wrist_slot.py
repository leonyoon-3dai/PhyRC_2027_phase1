"""Private development reset slots for the CP3 wrist study.

Vendor this file into the trusted runner only. The policy never receives a
path, receipt or archive. Save synchronously between steps, with the simulator
held by the caller. Verify again immediately before DressingEnv(initial_slot=...).
A slot is opaque here. Only CP3's own loader interprets and validates its scene.

The receipt detects corruption. Pin the receipt file digest separately in the
trusted launch record to detect substitution of an entire slot directory.
"""

from contextlib import contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat

import numpy as np


CP3 = "2d949c3addc9c224342bf4b9cafbf164d4dcc4cb"
GEOMETRY_REVISION = "20260911_neckfixed_shortheight_handfit_v1"
# Keys are DressingEnv's source metadata, from the official CP3 checkout.
_SOURCE = {
    "environment.py": "a99d5a9a8a8840923c052b01e05c49930ca9f5b154d66d43130c6f640bcf21e8",
    "stages.py": "3d5765a9fd37b01e90691310a745b785bc1c96679c1abcd3abef7ed3da5ca6a7",
    "teleop": "98a16d55a071046b1efb07d387abefe531ec684277b05b309b9758d9f6adb5f0",
    "contract": "0823b5a692621bc1effed308ac6427af7e97122de4db297ec14b5d751551a5dc",
}
_SLOT = "slot_wrist.npz"
_PUBLIC = sorted("""joint_position joint_velocity base_pose_world base_twist_world
    grasp_pose_base fingertip_position_base fingertip_origin_distance controller_target
    gripper_close_command simulation_time_s rgb depth depth_valid previous_action""".split())


def obs_hash(obs):
    """Match v9_service.obs_hash on a CP3-validated public actor_rgbd frame."""
    if sorted(obs) != _PUBLIC:
        raise ValueError("Expected exactly one public CP3 RGB-D observation")
    digest = hashlib.sha256()
    for name in _PUBLIC:
        digest.update(np.asarray(obs[name]).tobytes())
    return digest.hexdigest()


def _identity(parent, step, frame):
    if not isinstance(parent, str) or not re.fullmatch(r"dev18207_[0-9a-f]{12}", parent):
        raise ValueError("Expected a development parent from the 18207 wrist study")
    if type(step) is not int or step < 1:
        raise ValueError("Expected a positive parent observation step")
    if not isinstance(frame, str) or not re.fullmatch("[0-9a-f]{64}", frame):
        raise ValueError("Invalid public observation digest")
    # run.sh supplies these in Docker. A host receipt check needs no Git tree.
    if (os.environ.get("PHYRC_SOURCE_COMMIT", CP3) != CP3
            or os.environ.get("PHYRC_SOURCE_DIRTY", "0") != "0"):
        raise ValueError("Expected the clean official CP3 launcher")


def _held(env, step, frame):
    if (env._source_commit != CP3 or env._source_dirty is not False
            or env.M._STATE_GEOMETRY_REVISION != GEOMETRY_REVISION
            or any(env._hashes.get(k) != v for k, v in _SOURCE.items())):
        raise ValueError("Unexpected CP3 scene or simulator sources")
    if env._closed or env._done or env._step_id != step or env.profile != "actor_rgbd":
        raise ValueError("Expected a live CP3 observation at the requested step")
    obs = env._last_observation
    now = float(env.world.current_time)
    # CP3 allows 1 ns in sensors.capture and 1e-7 s per policy step.
    observed = float(np.asarray(obs["simulation_time_s"]).item())
    if (not math.isfinite(now) or not math.isclose(observed, now, rel_tol=0, abs_tol=1e-9)
            or not math.isclose(now - env._start_time, step / 20, rel_tol=0, abs_tol=step * 1e-7)
            or obs_hash(obs) != frame):
        raise ValueError("Held clock or public frame mismatch")
    return now


@contextmanager
def _directory(folder, *, create=False):
    """Walk without following symlinks. Reserve a fresh leaf for the legacy saver."""
    folder = Path(folder).absolute()
    if not folder.name or ".." in folder.parts:
        raise ValueError("Invalid slot directory")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(folder.anchor, flags)
    try:
        for index, part in enumerate(folder.parts[1:], start=1):
            if create:
                try:
                    os.mkdir(part, mode=0o750, dir_fd=fd)
                except FileExistsError:
                    if index == len(folder.parts) - 1:
                        raise
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        if os.fstat(fd).st_mode & 0o027:
            raise ValueError("Slot directory must be private and group read-only")
        yield fd
    finally:
        os.close(fd)


def _regular(fd, name, *, seal=False):
    """Only bounded receipt text or a digest of the opaque slot leaves this helper."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(name, flags, dir_fd=fd), "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size < 1:
            raise ValueError("Expected a nonempty private regular file")
        if seal:
            os.fchmod(stream.fileno(), 0o640)
            os.fsync(stream.fileno())
        elif stat.S_IMODE(before.st_mode) & ~0o640:
            raise ValueError("Unsafe slot file permissions")
        if name == "receipt.json":
            if before.st_size > 8192:
                raise ValueError("Oversized receipt")
            value = stream.read(8193)
        else:
            value = before.st_size, hashlib.file_digest(stream, "sha256").hexdigest()
        after = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if (not os.path.samestat(before, after) or after.st_nlink != 1
                or (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns)):
            raise ValueError("Slot changed while verifying")
        return value


def _encode(data):
    return (json.dumps(data, allow_nan=False, sort_keys=True, separators=(",", ":")) + "\n").encode()


def _receipt(parent, step, frame, now, slot):
    _identity(parent, step, frame)
    if type(now) is not float or not math.isfinite(now) or now < step / 20 - step * 1e-7:
        raise ValueError("Invalid slot clock")
    data = dict(schema="cp3-wrist-slot-v1", cp3=CP3, geometry_revision=GEOMETRY_REVISION,
                source_sha256=dict(_SOURCE), parent=parent, step=step, observation_sha256=frame,
                simulation_time_s=now, slot_name=_SLOT, slot_bytes=slot[0], slot_sha256=slot[1],
                exact_physics_checkpoint=False, restore_validated=False,
                reset="New episode, 90 neutral control ticks by default. FEM and contact history "
                      "are incomplete. Recheck both wrists on fresh public observations.")
    data["receipt_sha256"] = hashlib.sha256(_encode(data)).hexdigest()
    return data


def save_slot(env, folder: Path, *, step: int, parent: str, observation_sha256: str) -> Path:
    """Reserve folder exclusively. Leave a failed capture uncommitted for diagnosis."""
    _identity(parent, step, observation_sha256)
    now = _held(env, step, observation_sha256)
    with _directory(folder, create=True) as fd:
        previous = env.M.STATE_DIR
        try:
            # The CP3 saver needs a path. Pin the newly created directory on Linux.
            env.M.STATE_DIR = f"/proc/self/fd/{fd}"
            if not env.M.save_state_slot("wrist", env.cloths, env.rigs):
                raise RuntimeError("CP3 slot save failed")
        finally:
            env.M.STATE_DIR = previous
        if _held(env, step, observation_sha256) != now:
            raise RuntimeError("Physics advanced during slot save")
        slot = _regular(fd, _SLOT, seal=True)
        receipt = _receipt(parent, step, observation_sha256, now, slot)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        with os.fdopen(os.open("receipt.json", flags, 0o640, dir_fd=fd), "wb") as stream:
            stream.write(_encode(receipt))
            stream.flush()
            os.fsync(stream.fileno())
        os.fsync(fd)
    return Path(folder) / _SLOT


def verify_slot(path: Path, *, parent: str) -> dict:
    """Verify the parent and canonical receipt before the official initial_slot reset."""
    path = Path(path)
    if path.name != _SLOT:
        raise ValueError("Unexpected slot filename")
    with _directory(path.parent) as fd:
        raw = _regular(fd, "receipt.json")
        record = json.loads(raw.decode("utf-8"))
        if not isinstance(record, dict) or record.get("parent") != parent:
            raise ValueError("Slot parent mismatch")
        expected = _receipt(parent, record.get("step"), record.get("observation_sha256"),
                            record.get("simulation_time_s"), _regular(fd, _SLOT))
        if raw != _encode(expected):
            raise ValueError("Slot hash or receipt mismatch")
        return expected
