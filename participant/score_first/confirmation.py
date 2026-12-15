"""Read-only prerequisites for a future full policy evaluation. No launcher or upload."""
from datetime import datetime
import json
from pathlib import Path

from . import sleeve_score


def _read(path):
    return json.loads(path.read_bytes())


def _result(run):
    report = sleeve_score.audit(run)
    launch, row = _read(run/"launch.json"), _read(run/"publication/row.json")
    if (report != _read(run/"sleeve-score.json") or report["run"] != run.name
            or report["status"] != "complete" or report["valid"] is not True
            or row["run"] != run.name or row["verified"] is not True):
        raise ValueError("Expected an audited and closed original-server sleeve trial")
    start = datetime.fromisoformat(launch["started_kst"])
    end = datetime.fromisoformat(row["finished_kst"])
    if start.tzinfo is None or end.tzinfo is None or start >= end:
        raise ValueError("Invalid original trial times")
    return report, start, end


def evaluate(originals):
    """Do not add scores between arms, trials or servers. Reject inherited-only credit."""
    results = [_result(Path(path).resolve()) for path in originals]
    results.sort(key=lambda item: item[1])
    eligible = [(r, start, end) for r, start, end in results if
                r["raw_points"] >= 10 and r["continuation_raw_points"] > 0]
    pair = next(([a["run"], b["run"]] for a, _, finish in eligible for b, start, _ in eligible
                 if finish <= start and a["run"] != b["run"] and a["samples_sha256"] != b["samples_sha256"]), [])
    return dict(ready_for_full_policy_validation=bool(pair), confirmed_by=pair,
                diagnostic_only=True, automatic_submission=False,
                scores=[dict(run=r["run"], raw=r["raw_points"], new=r["continuation_raw_points"],
                             sleeves=r["continuation_sleeve_points"]) for r, _, _ in results])
