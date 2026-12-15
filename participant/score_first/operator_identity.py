"""Bind the standalone operator bridge to its host, without importing the actor."""
import hashlib
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile, ZipInfo

from participant.score_first import direct
from participant.score_first.check_zip import digest


SOURCE = Path(__file__).parent
LOCAL = (
    "operator_host.py", "operator_context.md", "operator_sensors.py", "operator_progress.py",
    "hand_evidence.py", "rim_observation.py", "tip_sections.py", "arm_center.py",
    "wrist.py", "guide.py", "hands.py", "forearm_review.py", "forearm_live.py", "retention.py",
    "facing.py", "policy.py", "middle.py", "hem.py",
    "direct.py", "v9_port.py", "v9_host.py", "v9_service.py", "astra63.py",
)
SHARED = (
    "participant/collection/boundary.py", "participant/collection/codex_actor.py",
    "participant/collection/codex_client.py", "participant/initial_experiment/training_capture.py",
    "participant/table_pickup_pilot/eval_isaac.py", "config/policy_interface.json",
)


WRIST_PLANS = ("pocket", "slack")
CUFF_PLANS = ("cuff-align", "cuff-release", "cuff-diagonal")
PLANS = WRIST_PLANS + CUFF_PLANS
CUFF_LOCAL = (
    "cuff_search.py", "cuff_window.py", "upper_entry.py", "offline_entry.py", "wrist_recheck.py",
    "operator_identity.py", "package.py", "pilot.py", "series.py", "history.py", "check_zip.py",
    "transfer.py",
)
CUFF_SHARED = ("participant/initial_experiment/astra.py", "participant/initial_experiment/stage_instructions.json")


def check_plan(plan, horizon):
    if plan not in PLANS or (plan in CUFF_PLANS and horizon != 3000):
        raise ValueError("Unknown operator plan or wrong duration for cuff search")


def source_hashes(plan="pocket"):
    if plan not in PLANS:
        raise ValueError("Unknown operator plan")
    extra = ("operator_slack.md",) if plan == "slack" else ()
    shared = SHARED
    if plan in CUFF_PLANS:
        extra = CUFF_LOCAL
        shared += CUFF_SHARED
    # Keep the original local keys in the launch record. Shared paths are repo-relative.
    return {**{name: digest(SOURCE/name) for name in LOCAL+extra},
            **{name: digest(SOURCE.parents[1]/name) for name in shared}}


def bundle(files, horizon=direct.HORIZON, plan="pocket"):
    """Rebuild the exact three members and their deterministic ZIP from trusted sources."""
    check_plan(plan, horizon)
    identity = hashlib.sha256(json.dumps(files, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    policy = (SOURCE/"direct.py").read_bytes() + f'\nOPERATOR_FILES_SHA256 = "{identity}"\n'.encode()
    if direct.horizon(horizon) != direct.HORIZON:
        policy += f'PACKAGE_STEPS = {horizon}\n'.encode()
    if plan in CUFF_PLANS:
        # The cuff strategies have identical source lists. Bind the selected
        # branch into the ZIP too, so changing just the launch plan fails.
        policy += f'OPERATOR_PLAN = "{plan}"\n'.encode()
    members = {"entry.txt": b"v9-operator", "policy.py": policy,
               "v9_port.py": (SOURCE/"v9_port.py").read_bytes()}
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        for name, content in members.items():
            archive.writestr(ZipInfo(name), content)
    return data.getvalue(), {name: hashlib.sha256(content).hexdigest() for name, content in members.items()}


def check_bundle(files, candidate, horizon=direct.HORIZON, plan="pocket"):
    data, expected = bundle(files, horizon, plan)
    if (candidate.get("files") != expected
            or candidate.get("zip_sha256") != hashlib.sha256(data).hexdigest()):
        raise ValueError("Operator bundle does not match current host sources")
