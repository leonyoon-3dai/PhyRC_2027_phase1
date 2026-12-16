"""Isolated operator for all development actions, starting at reset."""
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path

import numpy as np

from participant.collection import codex_actor, codex_client
from participant.initial_experiment.training_capture import check_decision_identity
from participant.score_first import astra63, direct, operator_identity, operator_sensors
from participant.score_first.v9_host import ROOT, _observation, _usage, event_evidence


CONTEXT = Path(__file__).with_name("operator_context.md")
WINDOW = 8
ROW = {"type": "array", "minItems": 9, "maxItems": 9,
       "items": {"type": "number", "minimum": -1, "maximum": 1}}
SEGMENT = {
    "type": "object", "additionalProperties": False, "required": ["steps", "action"],
    "properties": {"steps": {"type": "integer", "minimum": 1, "maximum": 20},
                   "action": {"type": "array", "minItems": 2, "maxItems": 2, "items": ROW}},
}
SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["stage", *direct.REPORT, *direct.NOTES, "segments"],
    "properties": {
        "stage": {"type": "string", "enum": list(direct.EARLY)},
        **{k: {"type": "string", "enum": list(values)} for k, values in direct.REPORT.items()},
        **{key: {"type": "string", "minLength": 1, "maxLength": 240} for key in direct.NOTES},
        "segments": {"type": "array", "minItems": 1, "maxItems": 4, "items": SEGMENT},
    },
}
DRESSING = {
    "type": "object", "additionalProperties": False, "required": [*direct.DRESSING, *direct.VIEWS],
    "properties": {
        **{k: {"type": "string", "enum": list(values)} for k, values in direct.DRESSING.items()},
        **{k: {"type": "array", "maxItems": 5,
               "items": {"type": "integer", "minimum": 0, "maximum": 4}} for k in direct.VIEWS},
    },
}


def schema_for(support):
    if support is None:
        return SCHEMA
    if "dressing" in support:
        stages = support["dressing"]["allowed"]
        release = dict(type="string", enum=["none", *support["dressing"]["release_options"]])
        report = dict(DRESSING, properties=dict(DRESSING["properties"], release=release))
        properties = dict(SCHEMA["properties"], stage=dict(type="string", enum=stages), dressing=report)
        return dict(SCHEMA, properties=properties, required=[*SCHEMA["required"], "dressing"])
    if support["elbow_allowed"]:
        return SCHEMA
    stages = [v for v in direct.EARLY if v != "elbow"]
    return dict(SCHEMA, properties=dict(SCHEMA["properties"], stage=dict(type="string", enum=stages)))


def compact(data):
    return json.dumps(data, separators=(",", ":"), allow_nan=False)


def delta(before, after):
    def change(key):
        return np.round(np.asarray(after[key])-before[key], 1).tolist()
    yaw = np.array(after["base_yaw_T_deg"])-before["base_yaw_T_deg"]
    return dict(jaw_motion_T=change("jaw_T"), base_motion_T=change("base_T"),
                base_turn_deg=np.round((yaw+180) % 360-180, 1).tolist(),
                spacing_change=change("finger_origin_spacing"))


def edge_sample(sensed, step):
    """Decision-time RGB-D samples in the same reset frame. No interpolation."""
    wearer = sensed.get("wearer")
    if not wearer or wearer["source"] != "reset":
        return None
    surfaces = wearer.get("hand_surfaces") or {}

    def hand(name):
        view = surfaces.get(name)
        if not view:
            return None
        center = view["center"]
        upper, lower = center["above"], center["below"]
        near = view["yellow_below"]
        return [view["wrist_at"], upper[0] if upper else None, lower[0] if lower else None,
                near[:2] if near else None, sum(1 for v in view["warm_px"][1:] if v and sum(v) >= 6)]

    row = dict(step=step, right=hand("right"), left=hand("left"))
    sections = wearer.get("tip_sections")
    if sections:
        row["opening"] = {}
        for side, strip in sections.items():
            span, center = strip["nearest_40_80"], strip["at_tip20"]
            row["opening"][side] = [
                strip["jaw"], strip["jaw_outside"],
                span["edge_minus_tip_x_W"] if span else None,
                [lip[1:] for lip in center["lips_minus_tip_W"]] if center else None,
            ]
    return row


def public_packet(payload, sensed, step, horizon=direct.HORIZON):
    # Preserve all 1,280 tile medians and their order at the original mm precision.
    state = payload["public_robot_observation"]
    robot = {k: np.asarray(v, float).round(5).tolist() if np.asarray(v).dtype.kind == "f" else v
             for k, v in state.items()}
    grids = payload["depth_16x16_grid_m"]
    return dict(step=step, ticks_left=direct.remaining(step, horizon), estimates=sensed, robot=robot,
                image_and_depth_order=payload["rgb_image_order"],
                depth_Z_mm=[[[round(z*1000) if z is not None else None for z in row]
                             for row in grids[name]] for name in payload["rgb_image_order"]])


class OperatorDecisions:
    """Each new CLI window receives the same briefing and episode-local feedback."""

    def __init__(self, private: Path, horizon=direct.HORIZON):
        self.horizon = direct.horizon(horizon)
        self.private = Path(private).resolve()
        if self.private.is_relative_to(ROOT):
            raise ValueError("Private operator state must stay outside the checkout")
        self._stack = ExitStack()
        self._state = "new"
        self._session = self._actor = self._last = None
        self._usage, self._recent, self._landmarks = {}, [], {}
        self._hand_changes = []
        self._edges = []
        self._next = self.turn = 0
        self.initial = None
        self.bare_reference = None
        self.retention = None
        self.brief = self._brief("pocket")
        self._cuff_brief = None
        self._in_dressing = False

    def set_plan(self, plan):
        operator_identity.check_plan(plan, self.horizon)
        if self._state != "new":
            raise ValueError("Unexpected operator plan")
        self.brief = self._brief(plan)
        self._cuff_brief = None
        if plan in operator_identity.CUFF_PLANS:
            from participant.score_first.cuff_search import response_brief
            self._cuff_brief = response_brief(plan)

    def _brief(self, plan):
        source = CONTEXT.read_text()
        if plan == "slack":
            # Switch only the lead-hand trial. Both plans share evidence and elbow rules.
            start = source.index("## LEFT FIRST trial")
            end = source.index("## Continue to elbows", start)
            trial = CONTEXT.with_name("operator_slack.md").read_text()
            source = source[:start]+trial.rstrip()+"\n\n"+source[end:]
        return source.replace("@DURATION@", f"{self.horizon//20} s ({self.horizon} ticks)")

    def __enter__(self):
        if self._state != "new":
            raise RuntimeError("Operator cannot be reused")
        self.private.mkdir(mode=0o700, parents=True, exist_ok=False)
        self._state = "ready"
        return self

    def __exit__(self, *exc):
        self._state = "closed"
        return self._stack.__exit__(*exc)

    def _open(self, window):
        self._stack.close()
        binary = codex_actor.project_binary(ROOT)
        self._sha = astra63.digest(binary)
        adapter = astra63.adapter(self._sha)
        self._actor = self._stack.enter_context(adapter.Actor(
            self.private / f"actor-{window:04d}", astra63.MODEL, astra63.EFFORT, 360,
            binary_path=binary, service_tier=None))
        self._session, self._usage = None, {}

    def decide(self, obs, step):
        if self._state != "ready":
            raise RuntimeError("Inactive or failed operator")
        self._state = "failed"
        if type(step) is not int or step != self._next or step >= self.horizon:
            raise ValueError("Expected the next uncommanded tick starting at zero")
        public = _observation(obs)
        initial = _observation(self.initial)
        if not step and any(not np.array_equal(public[k], initial[k]) for k in public):
            raise ValueError("Reset and first observation disagree")
        payload, images = codex_client.prepare_observation(public, self.private / f"frame-{step:04d}")
        anchor = initial if self.bare_reference is None else _observation(self.bare_reference)
        sensed = operator_sensors.telemetry(public, anchor)
        packet = public_packet(payload, sensed, step, self.horizon)
        edges = edge_sample(sensed, step)
        if edges is None:
            self._edges.clear()
        elif edges["right"] or edges["left"] or edges.get("opening") or self._edges:
            self._edges = [*self._edges[-3:], edges]
            packet["edge_history"] = self._edges
        if self.retention is not None:
            packet["support_20hz"] = self.retention
        window, index = divmod(self.turn, WINDOW)
        if self._last is not None:
            motion = delta(self._last, sensed)
            self._recent[-1]["measured"] = motion
            packet["since_previous_command"] = motion
        if not index:
            self._open(window)
            packet.update(last_report_per_stage=self._landmarks, recent_dispatches=self._recent,
                          hand_reports=self._hand_changes)
        brief = self.brief if not index else "Continue from this new observation and measured motion."
        # Leave the pocket briefing unchanged from reset through both wrist
        # tests. Introduce the variant at handover and at fresh CLI windows.
        dressing = self.retention is not None and "dressing" in self.retention
        if self._cuff_brief and dressing and (not index or not self._in_dressing):
            brief += "\n\n" + self._cuff_brief
        self._in_dressing = dressing
        prompt = brief + "\nDispatch the next R0,R1 segments now. Public observation\n" + compact(packet)
        schema = schema_for(self.retention)
        # Normal mode is the isolated CLI default on both exec and resume.
        # No service_tier override is passed to Codex.
        if self._actor.service_tier is not None:
            raise ValueError("Unexpected service tier override")
        result = self._actor.invoke(prompt, images, schema)
        check_decision_identity(result)
        if "requested_service_tier" in result:
            raise ValueError("Unexpected service tier override")
        session = result.get("session_id")
        if (type(session) is not str or not session or self._session not in (None, session)
                or result.get("prompt_sha256") != hashlib.sha256(prompt.encode()).hexdigest()):
            raise ValueError("Mismatched operator prompt or session")
        choice = direct.validate_live(result["decision"])
        if set(choice) != set(schema["required"]) or choice["stage"] not in schema["properties"]["stage"]["enum"]:
            raise ValueError("Operator report or stage outside current public evidence")
        actions = direct.decode(choice, step, self.horizon)
        usage = _usage(result.get("usage"), self._usage)
        record = {k: result[k] for k in ("model", "effort", "cli_version", "cli_usage_model",
                                         "response_model", "prompt_sha256")}
        # This audit label describes the request, not a server guarantee.
        record["requested_service_tier"] = "standard"
        evidence = event_evidence(self._actor.events/f"{index:06d}.jsonl", choice, direct.validate_live)
        record.update(step=step, decision=choice, usage=usage, binary_sha256=self._sha,
                      events_sha256=evidence, window=window, index=index, ticks=len(actions),
                      horizon_cut=sum(s["steps"] for s in choice["segments"])-len(actions),
                      commanded_sha256=hashlib.sha256(actions.tobytes()).hexdigest())
        self._recent.append(dict(step=step, command=choice))
        self._recent = self._recent[-6:]
        self._landmarks[choice["stage"]] = dict(step=step, observation=choice["observation"])
        # Preserve previous transitions over CLI resets. These are the operator's
        # reports, never independent proof of retention or inputs to an autopilot.
        if not self._hand_changes or any(self._hand_changes[-1][k] != choice[k] for k in direct.REPORT):
            self._hand_changes.append(dict(step=step, observation=choice["observation"],
                                           **{key: choice[key] for key in direct.REPORT}))
            self._hand_changes = self._hand_changes[-6:]
        self._session, self._usage, self._last = session, usage.copy(), sensed
        self._next += len(actions)
        self.turn += 1
        self._state = "ready"
        return record
