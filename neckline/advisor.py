"""Bounded Astra decisions. The live operator never receives outcomes or review text."""
from __future__ import annotations

import json
from threading import Event

from jsonschema import Draft202012Validator

from . import astra, lineage
from .controller import ANGLES, validate_strategy
from .results import LANES, SITE, read, sha, write


class ModelError(RuntimeError):
    pass


def schema(**fields):
    return {"type": "object", "required": list(fields), "additionalProperties": False,
            "properties": {key: {"type": "string", **({"enum": values} if values else {})}
                           for key, values in fields.items()}}


def request(path, effort, instruction, spec, pictures, stop, timeout):
    """One retry with identical evidence and profile. No actions on missing provenance."""
    validator = Draft202012Validator(spec)
    for attempt in (1, 2):
        if stop.is_set():
            raise ModelError("Cancelled")
        call = path / f"try-{attempt}"
        try:
            reply = astra.ask(call, effort, instruction, spec, pictures, timeout=timeout, stop=stop)
            receipt = read(call / "receipt.json")
            if (receipt["status"], receipt["model"], receipt["effort"]) != (
                    "verified", "gpt-6.3-astra", effort) or not receipt["usage"]:
                raise ValueError("Missing matching model usage")
            validator.validate(reply)
            if any(not value.strip() or len(value) > 240 or not value.isprintable()
                   for value in reply.values()):
                raise ValueError("Expected compact single-line output")
            write(path / "accepted.json", {"attempt": attempt, "reply": reply,
                                           "receipt_sha256": sha(call / "receipt.json")})
            return reply
        except Exception as exc:
            if attempt == 2 or stop.wait(2):
                raise ModelError(f"Astra {effort} failed. Inspect {call}") from exc
            instruction += "\nRetry. Follow the schema exactly. Keep each text field under 80 characters."


def probe(folder, stop):
    """Test the installed client's access before spending hours in CP3."""
    version = astra.preflight()
    for effort in ("max", "ultra"):
        path = folder / f"check-{effort}"
        path.mkdir()
        request(path, effort, 'Compatibility check only. Return {"check":"ready"}. No tools.',
                schema(check=["ready"]), [SITE / "reference.jpg"], stop, 165)
    return version


# The review can select an attention cue. Only these fixed instructions reach Max.
CUES = {
    "support": "Check both forearms again. Occlusion alone is not evidence of support.",
    "edge": "Distinguish the curved neck trim from the two long parallel hem stripes.",
    "fold": "Look for a disconnected fold between the blue patch and yellow trim.",
    "slip": "Compare cloth movement against jaw travel. Watch for asymmetric retreat.",
}
OPERATOR = """You control a simulated two-robot dressing trial from public observations only.
R1 is left in each montage, R0 right. R0 will grasp blue cloth beside a central curved yellow
neckline. Preserve support on BOTH wrists. Select one available action now, without asking anyone.
Jaw order is R0, R1. Coverage, gain and stability rows are wearer left, right. gain_mm is blue coverage change, not actual sleeve entry.
Release: proceed opens both after verified support, wait briefly if still settling.
Grasp: proceed pinches at the observed candidate. Rescan a doubtful view when available.
Pull: proceed authorizes three 5 mm strokes. At zero sets check the test lift before the first pull. Retry only if one weak set is plausibly
recoverable. Stop for clear support loss, wrong garment layer, obstruction or slip.
The servo enforces all geometric gates. Do not call tools or issue coordinates.
Images in time order, current last. Give one short Korean note about visible evidence (under 80 characters).
"""


FOLLOWUP = """You are the live operator of a two-robot simulated T-shirt dressing continuation.
Use only current public evidence. The prior action sequence was replayed and may have drifted.
R1 is at screen left, R0 at screen right. Jaw order is R0 then R1. Side always means wearer side.
A bare hand outside a cuff may be normal. Check proximal fabric support rather than hiding the hand.
The motion field describes exactly the proposed primitive. Proceed authorizes that motion only.
R0 alone may open for a regrasp. Stop for clear slip, a trapped arm, wrong layer or unsafe direction.
Opposite: guide the remaining sleeve toward the target hand without losing the other.
Neck: require the short curved neckline, lift above the head before crossing, then lower behind it.
Shoulders: ease the side seam outboard to cover the upper arm. Front: settle with V on the chest.
Use retry only if progress is plausible. The controller enforces geometry and action limits.
Images are in time order, current last. Do not call tools or request input. Return one allowed
choice and a short Korean note on the evidence. Never infer points from visibility alone.
"""


class Operator:
    def __init__(self, folder, lane, strategy):
        validate_strategy(strategy)
        self.folder, self.lane, self.strategy = folder, lane, strategy
        self.stop, self.count, self.previous = Event(), 0, None
        plan = read(folder.parent / "plan.json")
        self.cue = plan.get("cue", "support")
        self.objective = plan.get("objective")

    def decide(self, phase, features, options, image):
        phases = ("release", "grasp", self.objective["stage"] if self.objective else "pull")
        if features.get("objective") != self.objective or phase not in phases or self.count >= 12:
            raise ValueError("Out of decision budget or unexpected stage")
        self.count += 1
        path = self.folder / "max" / f"{self.count:02d}"
        path.mkdir(mode=0o700, parents=True)
        current = path / "frame.png"
        image.save(current)
        pictures = ([self.previous] if self.previous else []) + [current]
        data = dict(phase=phase, options=options, setting=self.strategy, sensors=features)
        write(path / "input.json", data)
        status = dict(phase=phase, action="thinking", count=self.count, note="")
        write(self.folder / "max.json", status)
        prompt = (FOLLOWUP if self.objective else OPERATOR) + CUES[self.cue] + "\n" + json.dumps(data, allow_nan=False)
        reply = request(path, "max", prompt, schema(action=options, note=None),
                        pictures, self.stop, 165)
        self.previous = current
        write(self.folder / "max.json", {**status, **reply})
        return reply["action"]


def first_plan():
    a = dict(angle="flat", offset=0, lift=7.5)
    return dict(lanes={"A": a, "B": dict(a, angle="down")}, cue="support",
                hypothesis="양팔을 지지한 채 아래로 기울여 당기면 소매가 더 전진하는지 비교", lesson="")


def validate_plan(plan):
    if "parent" in plan or "objective" in plan:
        if not plan.get("parent") or not plan.get("objective"):
            raise ValueError("A continuation requires both a parent and an objective")
        lineage.validate_parent(plan["parent"])
        lineage.validate_objective(plan["objective"])
    if set(plan["lanes"]) != set(LANES) or plan["cue"] not in CUES:
        raise ValueError("Unexpected lanes or cue")
    a, b = (plan["lanes"][key] for key in LANES)
    for setting in (a, b):
        validate_strategy(setting)
    if sum(a[k] != b[k] for k in a) != 1:
        raise ValueError("Change exactly one experimental variable")


def evidence(folder):
    """Public evidence alone, including commanded versus observed movement per set."""
    out, images = {}, []
    for key in LANES:
        lane = folder / key
        result = read(lane / "result.json")
        if result["verified"] is not True or result["plan_sha256"] != sha(folder / "plan.json"):
            raise ValueError("Unverified run or plan")
        record = {k: result.get(k) for k in ("stage", "reason", "pull_sets", "pre_release_mm",
                                             "post_release_mm", "coverage_mm", "support", "measured_lift_mm")}
        record["actions"], record["effects"] = [], []
        if result.get("objective"):
            record["objective"] = result["objective"]
        frames = []
        # Post-run input is deliberately narrow. No score, seed, audit or raw prompt.
        with (lane / "events.jsonl").open() as events:
            for line in events:
                event = json.loads(line)
                if event.get("decision"):
                    movement = dict(event["decision"])
                    if movement["phase"] == "grasp":
                        movement["observed_patch_mm"] = event.get("candidate_mm")
                    record["actions"].append(movement)
                if event.get("pull_sets", 0) > len(record["effects"]):
                    record["effects"].append(dict(target_mm=None if result.get("objective") else 15,
                                                  jaw_delta_mm=event.get("travel_mm"),
                                                  coverage_gain_mm=event.get("gain_mm")))
        for frame in sorted((lane / "max").glob("*/frame.png")):
            entry = read(frame.parent / "input.json")
            if entry["phase"] == "grasp" or entry["phase"] in lineage.STAGES:
                frames.append(frame)
            if entry["phase"] in lineage.STAGES:
                record.setdefault("motions", []).append(entry["sensors"].get("motion"))
        images += frames[-1:] + [lane / "preview.jpg"]
        record["images"] = "last proposal then final" if frames else "final"
        out[key] = record
    return out, images


def recommendations(history, anchor):
    """Keep a confirmed candidate in A, explore an unseen one-variable neighbour in B."""
    seen = [s for h in history for s in h["lanes"].values()]
    # If a baseline scored, reserve it for an independent reproduction even if
    # the immediate comparison ran out of new neighbours.
    parents = [anchor] if anchor else list(reversed(seen))
    if anchor and anchor not in seen:
        seen.append(anchor)
    options = {}
    for parent in parents:
        if any(pair["A"] == parent for pair in options.values()):
            continue
        for field, values in (("angle", ANGLES), ("offset", [-22, 0, 22]), ("lift", [6, 7.5, 9])):
            for value in values:
                candidate = dict(parent, **{field: value})
                if candidate not in seen:
                    options[f"p{len(options)+1}"] = dict(A=parent, B=candidate)
        if len(options) >= 12:
            break
    return options


ANALYST = """You are the offline analyst for a simulated two-robot T-shirt dressing experiment.
Review public A and B evidence separately, then compare move intent, measured effect and failure stage.
R1 is on the left in the montage and R0 on the right. Images grouped A then B, in listed order.
Do not equate visibility, blue coverage or crossing a hem with sleeve passage. If a gate blocked
a trial before an intervention, do not attribute it to an untested parameter. Choose exactly one
listed next pair, retaining the parent in A and changing one parameter in B. Angle values specify
chest/down mm per 0.5 s, offset is preferred grasp location in mm toward wearer left, lift is the
test height in mm. For a wrong grasp prefer a different offset. For lost purchase consider lift.
Choose a cue for both live operators. Use prior measured failures and lessons. Give the lesson
and next hypothesis in Korean, one short line each under 80 characters. If only 'end' is offered,
report a future research direction. You may delegate separate A and B reviews. No other tools, requests for user input or code."""


def review(folder, history, anchor, stop, final=False, *, parent=None, objective=None, continuous=False):
    evidence_ab, images = evidence(folder)
    ref = {k: parent[k] for k in ("pair", "lane")} if parent else None
    # The same geometry tests a different physical hypothesis at the next stage.
    local = [h for h in history if h.get("from_trial") == ref and h.get("objective") == objective]
    options = {} if final else recommendations(local, anchor)
    if not options and not final and anchor:
        options = recommendations(local, None)
    if continuous and not local and not anchor and not final:
        options = recommendations([], first_plan()["lanes"]["A"])
    repeat = continuous and not options and not final
    if repeat:
        # The finite grid has been covered. Offer the least repeated
        # comparisons, keeping one setting fixed and the same safe ranges.
        baseline = anchor or local[-1]["lanes"]["B"]
        choices = recommendations([], baseline)
        def uses(pair):
            return sum(pair["B"] in h["lanes"].values() for h in local)
        fewest = min(map(uses, choices.values()))
        options = {k: v for k, v in choices.items() if uses(v) == fewest}
    spec = schema(choice=list(options) or ["end"], cue=list(CUES), lesson=None, hypothesis=None)
    data = dict(angles=ANGLES, cues=CUES, history=history[-48:] if continuous else history, evidence=evidence_ab, options=options,
                next_target=objective or "first sleeve", source_trial=ref)
    path = folder / "ultra"
    path.mkdir(mode=0o700)
    write(path / "evidence.json", data)
    instructions = ANALYST
    if repeat:
        instructions += "\nAll settings covered. Test reproducibility with a least-repeated alternative."
    if objective:
        instructions += """
Design the next comparison for next_target, using the accepted pose from source_trial.
Both A and B replay the exact same parent actions before trying these new settings.
Opposite targets the wearer's remaining sleeve. Neck lifts the collar, crosses above the
crown and lowers it behind the head. Shoulders draws outward then down. Front eases tension
and settles. The angle defines a direction for opposite, a depth bias for the other stages.
Offset controls lateral preference and lift controls the grip test. Give one testable change
for this target even if the last trial addressed an earlier stage. Prior actions do not
prove a successful replay. Do not ask to repeat the original pickup as the new intervention."""
    decision = request(path, "ultra", instructions + "\n" + json.dumps(data, ensure_ascii=False,
                       allow_nan=False), spec, images, stop, 360)
    plan = None
    if options:
        plan = dict(lanes=options[decision["choice"]], cue=decision["cue"],
                    lesson=decision["lesson"], hypothesis=decision["hypothesis"])
        if objective:
            plan.update(parent=parent, objective=objective)
        validate_plan(plan)
    write(folder / "review.json", dict(decision, next_plan=plan))
    return decision, plan
