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


PLANS = ("pocket", "slack")


def source_hashes(plan="pocket"):
    if plan not in PLANS:
        raise ValueError("Unknown operator plan")
    extra = ("operator_slack.md",) if plan == "slack" else ()
    # Keep the original local keys in the launch record. Shared paths are repo-relative.
    return {**{name: digest(SOURCE/name) for name in LOCAL+extra},
            **{name: digest(SOURCE.parents[1]/name) for name in SHARED}}


def bundle(files, horizon=direct.HORIZON):
    """Rebuild the exact three members and their deterministic ZIP from trusted sources."""
    identity = hashlib.sha256(json.dumps(files, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    policy = (SOURCE/"direct.py").read_bytes() + f'\nOPERATOR_FILES_SHA256 = "{identity}"\n'.encode()
    if direct.horizon(horizon) != direct.HORIZON:
        policy += f'PACKAGE_STEPS = {horizon}\n'.encode()
    members = {"entry.txt": b"v9-operator", "policy.py": policy,
               "v9_port.py": (SOURCE/"v9_port.py").read_bytes()}
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        for name, content in members.items():
            archive.writestr(ZipInfo(name), content)
    return data.getvalue(), {name: hashlib.sha256(content).hexdigest() for name, content in members.items()}


def check_bundle(files, candidate, horizon=direct.HORIZON):
    data, expected = bundle(files, horizon)
    if (candidate.get("files") != expected
            or candidate.get("zip_sha256") != hashlib.sha256(data).hexdigest()):
        raise ValueError("Operator bundle does not match current host sources")
