"""Stage gates and the local-parent lane, with no simulator or model calls."""
from types import SimpleNamespace
from zipfile import ZipFile
import numpy as np
import pytest

from participant.score_first import approach_host, approach_sim, measured_package, measured_trial as trial
from participant.score_first.check_zip import digest, read
from participant.score_first.entry_stages import StageEvidence
from test_approach_host import case
from test_offline_trial import setup
from test_measured_trial import model_input


def fixture():
    tests = dict(left=dict(start=1, end=7, jaw="R1", inward_mm=5.4),
                 right=dict(start=9, end=16, jaw="R0", inward_mm=6.6))
    arms = [dict(rim=.26, blue=.23, grip=True), dict(rim=.28, blue=.22, grip=True)]
    support = SimpleNamespace(step=26, started=26, closed=True, tests=tests, current={"sustained": True})
    entry = SimpleNamespace(upper=False, tested=[True]*2, evidence=SimpleNamespace(streak=[11]),
                            _measure_arms=lambda obs, pos: arms, length=np.array([.34, .34]), pos=None)
    return support, entry, arms


def test_reuse_requires_fresh_proofs():
    s,e,arms = fixture()
    q = StageEvidence()
    q.observe(e,s,None)
    assert list(q.pending)==["wrists"]
    approach_sim._proof("wrists",26,q.pending["wrists"],None)
    e.upper = True
    for step in range(27,42):
        s.step=step
        q.observe(e,s,None)
        assert not q.pending
    s.step = 42
    q.observe(e,s,None)
    assert list(q.pending)==["elbows"] and q.ready
    approach_sim._proof("elbows",42,q.pending["elbows"],26)
    s.step += 4
    q.observe(e,s,None)
    assert not q.pending
    s.tests.pop("left")
    q.observe(e,s,None)
    assert not q.ready and q.wrists is None


@pytest.mark.parametrize("fault", ["short","drift","same","overlap","retreat","hidden","open","late","gap"])
def test_gates(fault):
    s,e,arms=fixture()
    if fault=="short": e.evidence.streak=[10]
    if fault=="same": s.tests["right"]["jaw"]="R1"
    if fault=="overlap": s.tests["right"]["start"]=5
    if fault=="late": s.tests["right"]["end"]=17
    if fault=="open": s.closed=False
    q=StageEvidence()
    q.observe(e,s,None)
    if fault in {"short","same","overlap","open","late"}:
        assert not q.pending
        return
    e.upper=True
    for k in range(27,43):
        s.step=k
        arms[0]["rim"]=.26
        if k==34:
            if fault=="drift":arms[0]["rim"]=.31
            if fault=="retreat":arms[0]["rim"]=.22
            if fault=="hidden":arms[0]["rim"]=None
            if fault=="gap":s.closed=False
        q.observe(e,s,None)
        assert not q.pending and not q.ready


@pytest.mark.parametrize("variant", ["bridge", "bridge-soft", "bridge-left7"])
def test_same_mlp_two_start_ledgers(case, tmp_path, monkeypatch, variant):
    other, parent, kind, _, _, code = case
    primary = parent.parents[2]
    cp = model_input(tmp_path, "mlp")
    plan = trial.Comparison(33 if variant in measured_package.ADAPTIVE else 29, "mlp", variant, code, cp)
    zipfile = tmp_path/"bridge.zip"
    measured_package.build(zipfile, "mlp", cp, variant)
    with ZipFile(zipfile) as z:
        assert "wrist_control/entry_stages.py" in z.namelist()
        assert not any("slot" in n or "approach_start" in n for n in z.namelist())
    monkeypatch.setitem(trial.PARENTS, "r13", dict(parent=parent.name, parent_step=90,
         parent_launch_sha256=digest(parent/"launch.json"), receipt_sha256=digest(parent/kind/"receipt.json"),
         reference_sha256=digest(parent/(kind+".npz"))))
    run = approach_host.reserve(primary, parent, kind, variant, zipfile, code,
                                comparison=plan, reservation_peer=other)
    assert read(run/"launch.json")["steps"]==1200
    trial.validate(read(run/"launch.json"),practice=True)
    with pytest.raises(FileExistsError):
        approach_host.reserve(other,parent,kind,variant,zipfile,code,comparison=plan)
