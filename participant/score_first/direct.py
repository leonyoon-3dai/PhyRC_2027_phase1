"""Time-bounded action rows from the 90, 120 or 150 second development operator."""
from importlib import util
from pathlib import Path

import numpy as np


EARLY = ("approach", "grasp", "lift", "turn", "carry", "open", "align", "thread", "retain", "recover", "elbow")
LATE = ("review", "sleeve", "shoulder", "regrasp", "head", "neck")
STAGES = EARLY + LATE
NOTES = ("observation", "intent", "check")
HAND_STATES = ("outside", "tip", "wrist", "testing", "retained", "unknown", "slipped")
REPORT = {"lead": ("undecided", "right", "left"),
          "first_hand": HAND_STATES, "second_hand": HAND_STATES}
SIDES = ("right", "left")  # Anatomical order, independent of lead and robot ID.
DRESSING = {
    **{side+"_elbow": ("unknown", "short", "past") for side in SIDES},
    **{side+"_exit": ("unknown", "inside", "tip", "through") for side in SIDES},
    **{side+"_upper": ("unknown", "short", "covered", "shoulder") for side in SIDES},
    "center": ("unknown", "free", "secured"),
    "neckline": ("unknown", "visible", "over_crown", "at_neck"),
    "front": ("unknown", "correct", "reversed"),
    "release": ("none", "R0", "R1"),
}
VIEWS = ("right_views", "left_views", "center_views")
HORIZON = 1800
HORIZONS = (HORIZON, 2400, 3000)
PACKAGE_STEPS = HORIZON


def horizon(steps):
    """Only direct control supports the extended development horizon."""
    if type(steps) is not int or steps not in HORIZONS:
        raise ValueError(f"Expected direct operator ticks in {HORIZONS}")
    return steps


def remaining(step, steps):
    if type(step) is not int or not 0 <= step < horizon(steps):
        raise ValueError("Invalid action index")
    return steps-step


def validate(choice):
    # V9.17 predates the hand report. V9.18 reported only the lead hand.
    fields = {"stage", *NOTES, "segments"}
    if (type(choice) is not dict or set(choice) not in (
            fields, fields | {"lead", "first_hand"}, fields.union(REPORT), fields.union(REPORT, {"dressing"}))
            or any(k in choice and choice[k] not in options for k, options in REPORT.items())
            or type(choice["stage"]) is not str or choice["stage"] not in STAGES
            or any(type(choice[k]) is not str or not choice[k].strip() or len(choice[k]) > 240
                   or not choice[k].isprintable() for k in NOTES)
            or type(choice["segments"]) is not list or not 1 <= len(choice["segments"]) <= 4):
        raise ValueError("Invalid operator decision")
    if "dressing" in choice or choice["stage"] in LATE:
        report = choice.get("dressing")
        if (type(report) is not dict or set(report) != {*DRESSING, *VIEWS}
                or any(report[k] not in values for k, values in DRESSING.items())):
            raise ValueError("Invalid dressing report")
        for key in VIEWS:
            ids = report[key]
            if (type(ids) is not list or len(ids) > 5
                    or any(type(v) is not int or not 0 <= v < 5 for v in ids)
                    or len(set(ids)) != len(ids)):
                raise ValueError("Invalid dressing camera IDs")
    for segment in choice["segments"]:
        if (type(segment) is not dict or set(segment) != {"steps", "action"}
                or type(segment["steps"]) is not int or not 1 <= segment["steps"] <= 20):
            raise ValueError("Invalid duration or action fields")
        rows = segment["action"]
        if (type(rows) is not list or len(rows) != 2
                or any(type(row) is not list or len(row) != 9 for row in rows)
                or any(type(x) not in (int, float) or not -1 <= x <= 1 for row in rows for x in row)):
            raise ValueError("Invalid R0/R1 action")
    return choice


def validate_live(choice):
    """Current model dispatches must describe both hands."""
    if not REPORT.keys() <= validate(choice).keys():
        raise ValueError("Missing two-hand report")
    return choice


def decode(choice, step, horizon=HORIZON):
    """Validate even the suffix that falls after the last simulation tick."""
    left = remaining(step, horizon)
    segments = validate(choice)["segments"]
    rows = np.asarray([s["action"] for s in segments], dtype=np.float32)
    return np.repeat(rows, [s["steps"] for s in segments], axis=0)[:left]


class Direct:
    def __init__(self, port, horizon=HORIZON, *, samples=False):
        self.samples = samples
        self.port = port
        self.horizon = remaining(0, horizon)
        self.reset()

    def reset(self):
        self.tick = 0
        self.pending = iter(())
        self.end = 0

    def __call__(self, obs):
        if self.tick >= self.horizon:
            raise ValueError("End of operator episode")
        if self.tick == 0:
            self.port.reference(obs)
        action = next(self.pending, None)
        if action is None:
            rows = decode(self.port.request(obs, self.tick), self.tick, self.horizon)
            self.end = self.tick+len(rows)
            self.pending = iter(rows)
            action = next(self.pending)
        elif self.samples and self.end < self.horizon:
            # Supply the intervening observations for the NEXT decision only.
            self.port.sample(obs, self.tick)
        self.tick += 1
        return action.copy()


def load_policy(checkpoint, observation_space, action_space):
    spec = util.spec_from_file_location("v9_port", Path(__file__).with_name("v9_port.py"))
    port = util.module_from_spec(spec)
    spec.loader.exec_module(port)
    return Direct(port, PACKAGE_STEPS, samples=True)
