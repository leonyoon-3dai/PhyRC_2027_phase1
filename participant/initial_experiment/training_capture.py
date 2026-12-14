"""Training-origin checks and completion receipts for newly executed Astra demonstrations."""
import hashlib
import json

from participant.collection.codex_actor import DEFAULT_EFFORT, DEFAULT_MODEL, SUPPORTED_CLI

ACTOR_CONFIG = dict(model=DEFAULT_MODEL, effort=DEFAULT_EFFORT, cli_version=SUPPORTED_CLI)
CAPTURE_IDENTITY = dict(model_id=DEFAULT_MODEL, effort=DEFAULT_EFFORT, cli_version=SUPPORTED_CLI)

# Fixed calibration, existing training, reserved start-probe and formal A/B layouts.
RESERVED_SEEDS = frozenset({42, 43, 240, 435, 531, 18207, 26385, 30481, 80131, 92821})


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def check_decision_identity(result):
    """Reject missing usage evidence or a model switch before dispatch and at QC."""
    if (any(result.get(k) != v for k, v in ACTOR_CONFIG.items())
            or result.get("cli_usage_model") != DEFAULT_MODEL
            or result.get("response_model") not in (None, DEFAULT_MODEL)):
        raise ValueError("Astra decision does not match the required model, effort and CLI evidence")


def collection_plan(args):
    if args.collect_family is None:
        if args.training_prefix_review or args.diagnosis:
            raise ValueError("Training provenance flags apply only to collection")
        return None
    if args.model != "astra" or args.condition != "B" or args.seed < 0 or args.seed in RESERVED_SEEDS:
        raise ValueError("Collection requires Astra, condition B and a dedicated training reset seed")
    family = f"astra-training-seed-{args.seed}"
    if args.collect_family != family:
        raise ValueError(f"The root split family for this reset is {family}")
    if not args.diagnosis or not args.diagnosis.is_file() or not args.diagnosis.stat().st_size:
        raise ValueError("Provide the recorded round-A development failure diagnosis")
    if bool(args.prefix) != bool(args.training_prefix_review):
        raise ValueError("A training prefix requires its reviewed training-origin sidecar")
    source = {
        "purpose": "training_collection", "split": "train", "operator_source": "gpt",
        "source_group": family, "root_seed": args.seed, "stage": args.stage,
        **CAPTURE_IDENTITY, "friction": 0.5,
        "first_new_action": 0, "diagnosis_sha256": digest(args.diagnosis),
        "examples_sha256": digest(args.examples), "parent": None,
    }
    if args.prefix:
        review = json.loads(args.training_prefix_review.read_bytes())
        manifest = (args.training_prefix_review.parent / review["capture_dir"] / "capture.json")
        parent = json.loads(manifest.read_bytes())
        if (review.get("review") != "accepted" or review.get("stage") != args.stage
                or not str(review.get("visual_evidence", "")).strip()
                or review.get("prefix_sha256") != digest(args.prefix)
                or not parent.get("complete") or parent.get("split") != "train"
                or parent.get("purpose") != "training_collection" or parent.get("root_seed") != args.seed
                or parent.get("source_group") != family or not parent.get("source")
                or review.get("capture_manifest_sha256") != digest(manifest)):
            raise ValueError("The reviewed prefix must match its verified training parent, seed, family and stage")
        verify_prefix(args.prefix, manifest.parent, parent, review)
        source["parent"] = {"source": parent["source"], "prefix_sha256": review["prefix_sha256"],
                            "model_id": parent["model_id"], "effort": parent["effort"],
                            "capture_manifest_sha256": digest(manifest),
                            "review_sha256": digest(args.training_prefix_review)}
    return source


def verify_prefix(prefix, folder, parent, review):
    """Reconstruct the prefix from the parent's replay and its recorded new actions."""
    import h5py
    import numpy as np
    from participant.collection.validate_capture import validate_capture
    qc = validate_capture(folder)
    if not qc["quality_passed"] or len(qc["episodes"]) != 1:
        raise ValueError("Parent capture failed full QC")
    # Historical actions may be replayed before collection. Keep the original actor on the parent.
    with h5py.File(folder / "audit.hdf5", "r") as audit:
        recorded = json.loads(audit["demo_0"].attrs["metadata_json"])
    fields = ("purpose", "split", "operator_source", "root_seed", "source_group", "source",
              "model_id", "effort", "cli_version", "replayed_before_capture")
    if (parent.get("operator_source") != "gpt" or parent.get("effort") != DEFAULT_EFFORT
            or parent.get("model_id") not in ("gpt-6.2-astra", DEFAULT_MODEL)
            or any(parent.get(k) != recorded.get(k) for k in fields)
            or (parent["model_id"] == DEFAULT_MODEL and
                (parent.get("cli_version") != SUPPORTED_CLI or parent.get("cli_usage_model") != DEFAULT_MODEL))):
        raise ValueError("Parent actor provenance differs from its audited training capture")
    prior_length = parent["replayed_before_capture"]
    stop = review["parent_action_stop"]
    if type(stop) is not int or not 0 < stop <= qc["validated_transitions"]:
        raise ValueError("Review must specify a genuine parent action boundary")
    actual = np.load(prefix, allow_pickle=False)
    if actual.dtype != np.float32 or actual.shape != (prior_length + stop, 2, 9):
        raise ValueError("Unexpected prefix shape or number of actions")
    if prior_length:
        replay = folder.parent / "replayed-prefix.npy"
        if digest(replay) != parent["parent"]["prefix_sha256"]:
            raise ValueError("Parent replay changed")
        if not np.array_equal(actual[:prior_length], np.load(replay, allow_pickle=False)):
            raise ValueError("Earlier ancestor actions changed")
    with h5py.File(folder / "policy.hdf5", "r") as f:
        expected = f["data/demo_0/actions"][:stop].reshape(stop, 2, 9)
        if not np.array_equal(actual[prior_length:], expected):
            raise ValueError("Prefix disagrees with actions actually applied to the parent")


def finish_capture(folder, origin, steps, prefix_steps):
    """Issue a QC receipt only after matching every action to the actual Astra decisions."""
    import h5py
    import numpy as np
    from participant.collection.validate_capture import validate_capture
    cap = folder / "capture"
    config = json.loads((folder / "private/config.json").read_bytes())
    if (any(config.get(k) != v for k, v in ACTOR_CONFIG.items())
            or any(origin.get(k) != v for k, v in CAPTURE_IDENTITY.items())
            or config.get("steps") != steps or steps <= 0
            or config["examples_sha256"] != origin["examples_sha256"]):
        raise ValueError("Actual controller identity/examples differ from collection contract")
    with h5py.File(cap / "audit.hdf5", "r") as audit:
        episode = json.loads(audit["demo_0"].attrs["metadata_json"])
        if any(episode.get(k) != v for k, v in origin.items()) or episode.get("replayed_before_capture") != prefix_steps:
            raise ValueError("Recorded audit origin differs from the training source")
    step = 0
    calls = 0
    with h5py.File(cap / "policy.hdf5", "r") as recorded:
        actions = recorded["data/demo_0/actions"]
        if actions.shape != (steps, 18):
            raise ValueError("Capture did not complete the stage horizon")
        while step < steps:
            v = json.loads((folder / f"private/decision-{step:04d}.json").read_bytes())
            check_decision_identity(v)
            count = v["decision"]["steps"]
            if type(count) is not int or not 1 <= count <= 20:
                raise ValueError("Astra action duration changed")
            end = min(step + count, steps)
            expected = np.asarray(v["decision"]["action"], dtype=np.float32)
            if expected.shape != (2, 9) or not np.all(actions[step:end] == expected.reshape(1, 18)):
                raise ValueError("An observed policy action disagrees with the controller decision")
            calls += 1
            step = end
    manifest = {**origin, "schema": "participant-live-capture-v2", "raw_archive": False,
                "complete": True, "steps": steps, "episodes": 1, "model_decisions": calls,
                "cli_usage_model": DEFAULT_MODEL,
                "first_new_action": 0, "replayed_before_capture": prefix_steps,
                "harness_sha256": config["harness_sha256"], "training_approval": "unreviewed",
                "files": {name: digest(cap / name) for name in ("policy.hdf5", "audit.hdf5")}}
    receipt = cap / "capture.json"
    with receipt.open("x") as f:
        json.dump(manifest, f, indent=2)
    qc = validate_capture(cap)
    qc["actor"] = {**CAPTURE_IDENTITY, "cli_usage_model": DEFAULT_MODEL, "model_decisions": calls}
    with (cap / "qc.json").open("x") as f:
        json.dump(qc, f, indent=2)
    if not qc["quality_passed"]:
        manifest.update(complete=False, termination_reason="capture_qc_failed")
        failed = cap / "capture.failed.tmp"
        failed.write_text(json.dumps(manifest, indent=2))
        failed.replace(receipt)
        raise ValueError(f"Captured data failed full validation: {qc['errors']}")
    return qc
