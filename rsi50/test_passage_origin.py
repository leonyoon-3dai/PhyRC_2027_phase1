"""The branch label refers to the actual slot, even if local numbers collide."""
import json
import pytest
from . import common, cross_origin as x, nemesis, publish


def fixture():
    return dict(lane='A',parent_lane='A',id=28,at=234,root=x.ROOT,run=x.A028,origin_label=x.A028_LABEL)


def test_cross_slot_identity():
    slot=fixture()
    assert x.imported_source(slot,'B')
    assert nemesis.origin(slot)=='A028@234'
    assert nemesis.origin(dict(id=28,at=234))=='28@234'
    for prior in (dict(at=408),dict(lane='B'),dict(parent_lane='B'),dict(id=27),dict(root='alien'),
                  dict(run='other'),dict(origin_label='B028@234')):
        with pytest.raises(ValueError):
            x.imported_source(dict(slot,**prior),'B')


def test_lane_only(monkeypatch):
    monkeypatch.setattr(x,'parent',lambda j,m: 'verified')
    row=dict(parent=28,at=234)
    publish.display_parent(None,dict(lane='B',source=fixture()),row)
    assert row==dict(parent=28,at=234,parent_lane='A')
    row=dict(parent=28,at=408)
    publish.display_parent(None,dict(lane='B',source=fixture()),row)
    assert 'parent_lane' not in row


def test_lf_delimited(tmp_path):
    p=tmp_path/'audit.jsonl'
    records=[{'action':'read\u2028frame\u2029ok\u0085after'}, {'tick':4}]
    p.write_bytes(b''.join(json.dumps(v,ensure_ascii=False).encode()+b'\n' for v in records))
    assert common.lines(p)==records
