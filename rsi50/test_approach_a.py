"""A approach integration without model or simulator calls."""
import numpy as np
import pytest
from . import actor, approach_a as a, common as c, hem_watch
from .test_hem_watch import _section


def test_recovery_and_anchor(tmp_path,monkeypatch):
    monkeypatch.setattr(hem_watch,'_read',lambda obs,*args:obs['visible'])
    monkeypatch.setattr(c,'LANE','A')
    m=a.Approach(tmp_path)
    obs={'rgb':np.zeros((5,2,2,3),np.uint8),'visible':{'left':_section()}}
    jaw=np.zeros((2,3))
    assert not m.observe(0,obs,jaw,None,'check',None)
    obs['visible']['left']=_section(5)
    obs['rgb']+=1
    assert 'left' in m.observe(1,obs,jaw,None,'align',None)
    images={}
    assert m.references(1,images,[])==[0] and not images[0].any()
    packet={}
    schema=m.prepare(packet,actor.ACT)
    assert 'opening_response' in schema['required']
    assert packet['unresolved_opening']==['left']
    d=dict(close_run=False,use_pickup_transport=True,segments=[{}],opening_response='reshape',
           aperture_evidence='hidden',crossing_fold=True,passage_visible=False)
    assert 'manual' in m.check(1,d,packet,[])
    d['use_pickup_transport']=False
    assert 'unverified' in m.check(1,d,packet,[])
    d['crossing_fold']=False
    assert not m.check(1,d,packet,[])
    assert not m.observe(2,obs,jaw,None,'enter',None)
    assert m.unresolved=={'left'}
    obs['visible']['left']=_section()
    assert not m.observe(3,obs,jaw,None,'enter',None)
    assert not m.unresolved and m.prepare({},actor.ACT)==actor.ACT
    assert [x['at'] for x in c.lines(tmp_path/'opening-alerts.jsonl')]==[1,3]

def test_audit_missing_or_stale(tmp_path):
    import h5py
    trace=tmp_path/'trace.hdf5'
    with h5py.File(trace,'w'):pass
    d=dict(at=1,left_state='held',right_state='unknown')
    assert not a.validate_support(tmp_path,trace,[dict(d,left_state='unknown')])
    with pytest.raises(ValueError,match='support audit'):
        a.validate_support(tmp_path,trace,[d])
    c.add(tmp_path/'single-support.jsonl',dict(at=1,side='left',verdict='revoked'))
    with pytest.raises(ValueError,match='support audit'):
        a.validate_support(tmp_path,trace,[d])

def test_ab_verifier_on_b_and_no_legacy_change(monkeypatch,tmp_path):
    monkeypatch.setattr(actor,'AB',True)
    monkeypatch.setattr(actor,'LANE','B')
    monkeypatch.setattr(actor.entry05,'pick',lambda *args:None)
    monkeypatch.setattr(c,'LANE','B')
    assert actor.Policy(tmp_path,None,[]).approach.verifier.enabled
    monkeypatch.setattr(actor,'AB',False)
    assert not actor.Policy(tmp_path,None,[]).approach
