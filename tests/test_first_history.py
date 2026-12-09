"""Public provenance checks and private Atlas metadata verification, without Hub access."""

import hashlib
import json
import re

import pytest

from participant.first_submission import history


def test_public_index_is_reproducible_and_traceable():
    index = history.build()
    assert history.serialize(index) == (history.ROOT / history.INDEX).read_text(encoding="utf-8")
    assert index["training_authorization"] is False
    assert index["studio"]["control_modes"] == {
        "chat": {"episodes": 1, "transitions": 272},
        "buttons": {"episodes": 5, "transitions": 27361},
    }
    assert len(index["receipts"]) == 49
    receipts = {r["source"]: r["revision"] for r in index["receipts"]}
    for item in index["receipts"] + index["hf_links"]:
        assert re.fullmatch(r"[a-f0-9]{40}", item["revision"])
        assert item["revision"] in (history.ROOT / item["source"]).read_text()
        if "sha256" in item:
            assert re.fullmatch(r"[a-f0-9]{64}", item["sha256"])
    for row in index["catalog_records"] + index["pilot"] + index["pilot_other_attempts"]:
        if row.get("receipt"):
            assert row["receipt"] in receipts
    assert index["atlas"]["revision"] in [r["revision"] for r in index["hf_links"]]


def test_catalog_counts_do_not_promote_failed_branches_or_probes():
    index = history.build()
    runs = index["catalog_records"]
    assert index["catalog_counts"] == {"runs": 47, "attempts": 49, "startpoints": 22, "methods": 29}
    assert len(index["catalog_plans"]) == 3
    assert len({r["id"] for r in runs if r["id"]}) == 47
    labels = {row["label"]: row for row in runs}
    for label in ["E01", "E02", "E03", "E08", "E09", "E32"]:
        assert labels[label].get("new") is None and labels[label].get("raw") is None
    assert labels["E36"]["catalog_parent"] == labels["E34"]["id"]
    assert labels["E36"]["new"] == 98
    assert labels["B"]["new"] + labels["M1"]["new"] == 145
    good = [r for r in runs if r["control"] == "astra" and r["qc"] == "passed"]
    assert (len(good), sum(r["transitions"] for r in good), sum(r["new"] for r in good)) == (31, 24296, 8201)


def test_pilot_replay_and_slot_are_distinct():
    data = history.build()
    demos = {r["number"]: r for r in data["pilot"]}
    assert set(demos) == set(range(1, 46))
    assert [i for i, r in demos.items() if r["status"] == "planned"] == [33, 34]
    assert [r["transitions"] for r in data["pilot_other_attempts"]] == [14, 0]
    assert "demo15" in demos[16]["id"]
    assert demos[26]["new"] == 2905 - 2346
    assert demos[28]["start"] == "slot" and demos[28]["new"] == 299
    assert demos[39]["new"] is None and demos[39]["raw"] is None
    assert demos[45]["receipt"] is None
    good = [r for r in demos.values() if r.get("qc") is True]
    assert (len(good), sum(r["transitions"] for r in good), sum(r["new"] for r in good)) == (42, 39985, 23184)
    assert sum(r["transitions"] + 1 for r in demos.values() if r["transitions"]) == 40191


def test_atlas_subset_retains_retries_and_unscored_runs():
    data = history.build()
    rows = {r["id"]: r for r in data["atlas_public_subset"]}
    assert len(rows) == 121 < data["atlas"]["closed"]
    early = [r for r in rows.values() if "20261130" in r["source"]]
    assert len(early) == 23 and sum(r["steps"] for r in early) == 4170
    assert sum(r["raw"] == 5 for r in early) == 12
    assert rows["atlas-demo0021-a01"]["steps"] != rows["atlas-demo0021-a02"]["steps"]
    assert rows["atlas-demo0033-a03"]["start"] == "replay"
    assert rows["atlas-demo0034-a01"]["start"] == "slot"
    starts = {r["id"]: r for r in data["atlas_guidance_starts"]}
    assert len(starts) == 229
    assert (starts["atlas-demo0098-a01"]["step"], starts["atlas-demo0098-a01"]["display"]) == (76, 120)
    for rid in rows.keys() & starts.keys():
        if rows[rid]["parent"]:
            assert rows[rid]["parent"] == starts[rid]["donor"]
            assert rows[rid]["boundary"] == starts[rid]["step"]
    final = [r for r in rows.values() if r["source"] == history.ARCHIVE]
    assert len(final) == 7 and sum(r["steps"] for r in final) == 288
    assert data["atlas_dec7_discrepancy"]["reported_transitions"] == 300
    assert data["atlas_dec7_discrepancy"]["row_sum"] == 288
    assert sum(r["qc"] for r in final) == 5 and all(r["raw"] is None for r in final)


def test_private_ledger_validates_manifest_counts_and_repeated_attempts(tmp_path):
    path = tmp_path / history.CAMPAIGN
    path.parent.mkdir(parents=True)
    criteria = dict(ledger=history.CAMPAIGN, snapshot="snapshot.json", files=1, closed=2, qc_passed=1)
    rows = [dict(run_id="atlas-demo0001-a01", qc=False, step=0, extra="not exported"),
            dict(run_id="atlas-demo0001-a02", qc=True, step=4, score=0)]

    def write_fixture():
        content = json.dumps({"completed": rows}).encode()
        path.write_bytes(content)
        entry = {"sha256": hashlib.sha256(content).hexdigest(), "bytes": len(content)}
        (tmp_path / "snapshot.json").write_text(json.dumps({"files": {history.CAMPAIGN: entry}}))

    write_fixture()
    result = history.private_ledger(tmp_path, criteria)
    assert result[0]["score"] is None and result[1]["score"] == 0
    assert "extra" not in result[0]
    with pytest.raises(ValueError, match="totals"):
        history.private_ledger(tmp_path, dict(criteria, qc_passed=2))
    path.write_bytes(path.read_bytes().replace(b"extra", b"other"))
    with pytest.raises(ValueError, match="match snapshot"):
        history.private_ledger(tmp_path, criteria)
    rows[1]["run_id"] = rows[0]["run_id"]
    write_fixture()
    with pytest.raises(ValueError, match="IDs"):
        history.private_ledger(tmp_path, criteria)
