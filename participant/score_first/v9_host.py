"""Host-only V9 development decisions. No transport, simulator or evaluation access."""
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path

import numpy as np

from participant.collection import codex_actor, codex_client
from participant.initial_experiment.training_capture import check_decision_identity
from participant.score_first import astra63, guide, facing, hands, policy
from participant.table_pickup_pilot.eval_isaac import RGBD_FIELDS


ROOT = Path(codex_actor.__file__).resolve().parents[2]
BOUNDS = {
    "width_mm": (320, 450),
    "right_bias_mm": (-205, 205),
    "mid_height_mm": (-110, 70),
    "stand_off_mm": (130, 210),
    "right_lead_mm": (-85, 85),
    "right_high_mm": (-110, 110),
    "r0_roll_deg": (-65, 85),
    "r1_roll_deg": (-65, 85),
    "duration_ticks": (40, 110),
}
METHODS = ("spread", "relax", "tilt", "twist", "stagger")
SCHEMA = {
    "type": "object", "additionalProperties": False, "required": [*BOUNDS, "method"],
    "properties": {
        **{key: {"type": "integer", "minimum": lo, "maximum": hi}
           for key, (lo, hi) in BOUNDS.items()},
        "method": {"type": "string", "enum": list(METHODS)},
    },
}
PROMPT = """Use only the five current camera images, public depth and robot observations.
Choose one new supported motion to unfold the shirt's yellow bottom hem and separate its
two lips near a fingertip. Track cloth response across views. A fold or occlusion cannot
confirm an opening. Avoid repeating ineffective motions. Both grips stay closed. After
the turn the wearer's right is R1, left R0. Robot rows are R0 then R1.
Give absolute targets. width_mm is lateral grip separation. Positive right_lead_mm
places R1 closer to the wearer than R0. Positive right_high_mm puts R1 higher.
Roll angles are degrees about each local wrist axis (controller_target index 4 in radians).
The grip midpoint is measured relative to the mean hand position. right_bias_mm
moves toward the wearer's right (negative toward the left), mid_height_mm moves
up, stand_off_mm moves away from the wearer. Prefer a mouth facing the intended
hand with two supported lips. Consider hanging material below both edges. The
controller tracks targets at 20 Hz for duration_ticks and can interrupt on a clear opening.
Camera estimates use the two raised hands at the initial public observation as a
reference. All XYZ values below are mm right, forward away from wearer, up from
the mean hand center. Commands are minimum durations. Tilted clearance is not
straight entry or proof of threading. The local tracker tests alignment once the
supported opening is at least 80 mm wide, 65 mm clear on the proposed incline,
with 12 mm signed clearance at 30 degrees and support >= 0.6 over three checks.
Watch for a wide mouth above or below a hand but too far forward. Avoid dragging
the blue panel over a fist. Each jaw is kept 95 mm in front of both fingertips
until the tracker authorizes alignment. It can freeze or abort a movement if the
opening changes or the wearer-facing path becomes blocked. Absolute height is
limited to 1.28 m. Roll travel is limited to about 1 degree per tick. Prioritize
a peak aperture near one fist over maintaining symmetry. A hand-aligned opening
that faces up can be approached from below the fingertips. A supported mouth
facing the user can be approached along the forearm. Use the current measured
positions to judge what the previous motion accomplished.
Choose the dominant method and return only the required JSON. Current observation:
"""


def _observation(obs):
    if (type(obs) is not dict or set(obs) != set(RGBD_FIELDS)
            or set(obs) != set(codex_client.PUBLIC)):
        raise ValueError("Expected exactly the public RGB-D fields")
    public = {}
    for key, (dtype, shape) in RGBD_FIELDS.items():
        value = np.asarray(obs[key])
        if value.shape != shape or value.dtype != dtype or not np.isfinite(value).all():
            raise ValueError(f"Invalid public observation field {key}")
        public[key] = value
    if np.any(public["depth"] < 0) or np.any(np.abs(public["previous_action"]) > 1):
        raise ValueError("Invalid public depth or previous action")
    return public


def _decision(choice):
    if (type(choice) is not dict or set(choice) != set(SCHEMA["required"])
            or type(choice["method"]) is not str or choice["method"] not in METHODS
            or any(type(choice[k]) is not int or not lo <= choice[k] <= hi
                   for k, (lo, hi) in BOUNDS.items())):
        raise ValueError("Invalid V9 hem decision")
    return dict(choice)


def _usage(raw, previous):
    """CLI exec resume reports cumulative counters. Never accept a stale turn."""
    if (type(raw) is not dict or not {"input_tokens", "output_tokens"} <= raw.keys()
            or raw.keys() - {*codex_client.USAGE_FIELDS, "total_tokens"}
            or any(type(v) is not int or v < 0 for v in raw.values())
            or (previous and raw.keys() != previous.keys())):
        raise ValueError("Missing or invalid CLI usage")
    delta = {key: count - previous.get(key, 0) for key, count in raw.items()}
    if (any(v < 0 for v in delta.values()) or not delta["input_tokens"] or not delta["output_tokens"]
            or delta.get("cached_input_tokens", 0) > delta["input_tokens"]
            or delta.get("reasoning_output_tokens", 0) > delta["output_tokens"]
            or ("total_tokens" in delta and delta["total_tokens"] != delta["input_tokens"] + delta["output_tokens"])):
        raise ValueError("Stale or inconsistent CLI usage")
    return dict(raw)


def event_evidence(events, choice, validate=_decision):
    """The completed model message must agree with the CLI response file."""
    raw = events.read_bytes()
    final = None
    for line in raw.splitlines():
        if not line.strip():
            continue
        event = codex_actor._json_loads(line)
        item = event.get("item", {})
        if event["type"] == "item.completed" and item.get("type") == "agent_message":
            final = item.get("text")
    if (type(final) is not str or
            validate(codex_actor._json_loads(final)) != choice):
        raise ValueError("Model event and dispatched decision differ")
    return hashlib.sha256(raw).hexdigest()


def measurements(public, initial):
    """Use the same calibrated public RGB-D coordinates as the gripper controller."""
    pair = hands.estimate_hands(initial)
    arms = hands.estimate_limbs(initial)
    if pair is None or arms is None:
        return None
    front = np.cross(pair[1]-pair[0], guide.UP)
    front /= np.linalg.norm(front)
    axes = np.column_stack((np.cross(front, guide.UP), front, guide.UP))
    jaws = np.stack([policy.world(g[:3], b) for g, b in zip(
        public["grasp_pose_base"], public["base_pose_world"])])

    def xyz(p):
        return np.round((p-pair.mean(0)) @ axes*1000, 1).tolist()

    def mouth(target):
        if target is None:
            return None
        return dict(center_xyz=xyz(target["center"]), span_mm=round(target["span"]*1000, 1),
                    signed_30_mm=round(target["gap"]*1000, 1),
                    inclined_mm=round(target["tilted"]*1000, 1),
                    degrees=round(float(np.rad2deg(target["angle"])), 1),
                    support=round(float(target["support"]), 2),
                    viable=bool(guide.viable(target)),
                    depth_clear=bool(guide.clear_probe(public, policy, target, front)))

    return dict(grips_R0_R1=xyz(jaws), tips_right_left=xyz(arms[:, 0]),
                wrist_right_left=xyz(arms[:, 1]),
                actual_roll_deg=np.rad2deg(public["joint_position"][:, 10].astype(float)).round(1).tolist(),
                tilted=mouth(guide.slot(public, policy, jaws, front)),
                toward_wearer=mouth(facing.slot(public, policy, jaws, front)))


class Decisions:
    """One fresh private path and isolated CLI session per episode. Errors end dispatch."""

    def __init__(self, private: Path):
        self.private = Path(private).resolve()
        if self.private.is_relative_to(ROOT):
            raise ValueError("Keep private actor data outside the checkout")
        self._stack = ExitStack()
        self._state = "new"
        self._actor = self._session = None
        self._step, self._usage = -1, {}
        self.turn = 0
        self.initial = None

    def __enter__(self):
        if self._state != "new":
            raise RuntimeError("Decisions cannot be reused")
        self._state = "ready"
        return self

    def __exit__(self, *exc):
        self._state = "closed"
        return self._stack.__exit__(*exc)

    def decide(self, obs: dict, step: int) -> dict:
        if self._state != "ready":
            raise RuntimeError("Decisions requires an active, healthy context")
        self._state = "failed"
        if type(step) is not int or not self._step < step < 1800:
            raise ValueError("Expected an increasing zero-based V9 action index")
        public = _observation(obs)
        if self._actor is None:
            self.private.mkdir(mode=0o700, parents=True, exist_ok=False)
        payload, images = codex_client.prepare_observation(public, self.private / f"frame-{step:04d}")
        if self.initial is not None:
            payload["camera_estimates"] = measurements(public, _observation(self.initial))
        prompt = PROMPT + json.dumps(payload, separators=(",", ":"), allow_nan=False)
        if self._actor is None:
            binary = codex_actor.project_binary(ROOT)
            self._sha = astra63.digest(binary)
            adapter = astra63.adapter(self._sha)
            self._actor = self._stack.enter_context(adapter.Actor(
                self.private / "actor", astra63.MODEL, astra63.EFFORT, 360, binary_path=binary))
        result = self._actor.invoke(prompt, images, SCHEMA)
        check_decision_identity(result)
        session = result.get("session_id")
        if (type(session) is not str or not session or self._session not in (None, session)
                or result.get("prompt_sha256") != hashlib.sha256(prompt.encode()).hexdigest()):
            raise ValueError("Mismatched session or prompt")
        choice = _decision(result["decision"])
        usage = _usage(result.get("usage"), self._usage)
        record = {k: result[k] for k in ("model", "effort", "cli_version", "cli_usage_model",
                                         "response_model", "prompt_sha256")}
        evidence = event_evidence(self._actor.events/f"{self.turn:06d}.jsonl", choice)
        self.turn += 1
        record.update(step=step, decision=choice, usage=usage, binary_sha256=self._sha,
                      events_sha256=evidence)
        self._session, self._step, self._usage = session, step, usage.copy()
        self._state = "ready"
        return record
