from types import SimpleNamespace
import json
import pytest
from . import common as c, origin_choice as choice, stall_review as sr, ab_operator

def option(slot, change):
    return dict(slot=slot,change=change,prediction='two margins sweep separately',cost='lost clearance')

def comparison(winner):
    r=dict(choice=winner, recurring=True, constraint='access lost in transfer',
        rationale='prefer earlier geometry before tightening', peer_role='protect the other route',
        gain=option('3@44','review opposite feed'), before=option('1@21','earlier counter rotation'),
        reset=option('reset','alter corner spread during pickup'))
    return dict(selected_slot=r[winner]['slot'],origin_review=r,next_path='early')

@pytest.mark.parametrize('winner',choice.NAMES)
def test_origins(winner,tmp_path):
    a=comparison(winner)
    assert not choice.error(a,{'3@44','1@21'})
    choice.record(tmp_path,a,'sha',a['selected_slot'])
    item=c.read(tmp_path/'origin-review.json')
    assert item['selected']==item['effective']==a['selected_slot']
    assert item['comparison']['choice']==winner and not item['executed']
    a['selected_slot']='other'
    assert choice.error(a,{'3@44','1@21'})

def test_challenge_repeat_infeasible_and_missing():
    keys={'3@44','1@21'}
    for broken in choice.NAMES:
        a=comparison('gain')
        del a['origin_review'][broken]
        assert choice.error(a,keys)
    a=comparison('before')
    assert choice.error(a,{'3@44'})
    r=a['origin_review']
    r['gain']['slot']='1@21'
    assert choice.error(a,keys)
    r['gain']['slot']='none'
    assert not choice.error(a,keys)
    r['reset']['change']=r['before']['change']
    assert choice.error(a,keys)

def test_fresh_audit_without_actuation(tmp_path,monkeypatch):
    obj=SimpleNamespace(folder=tmp_path,history=[],wrist_mode='independent')
    pkt=dict(can_branch=True,step=90,strategy_review={})
    schema=c.fields(example=c.TEXT)
    for mode in ('independent','active_test'):
        obj.wrist_mode=mode
        assert sr.consider(obj,pkt,schema,[])==schema
    obj.wrist_mode='adaptive'
    for k in [0,12,24,90]:(tmp_path/f'now-{k}.png').write_bytes(b'fixture')
    req=dict(at=90,prior_test=dict(at=12),observed=dict(at=24))
    monkeypatch.setattr(sr.stall_audit,'build',lambda *_:req)
    def mock(root,effort,prompt,schema,shots,kind):
        assert kind=='consult' and effort=='ultra' and root.parent.name=='stall-auditor'
        assert [p.stem for p in shots]==['now-12','now-24','now-90']
        assert json.loads(prompt.split('STALL_OBSERVATIONS\n')[1])['step']==90
        reply=dict(recommend='change_origin',observation='stalled',distinguish='test earlier',protect='dual grip')
        c.jsonschema.validate(reply,schema)
        folder=root/'review'
        folder.mkdir(parents=True)
        (folder/'prompt.txt').write_text(prompt)
        c.write(folder/'response.json',reply)
        c.write(folder/'receipt.json',dict(status='verified',agent_spawns=0,effort=effort,model=c.astra.MODEL,
            session_id='fresh',prompt_sha256=c.sha(folder/'prompt.txt')))
        c.write(root/'accepted.json',dict(attempt='review',sha=c.sha(folder/'response.json'),effort=effort))
        return reply
    monkeypatch.setattr(c,'ask',mock)
    res=sr.consider(obj,pkt,schema,[])
    assert 'audit_response' in res['required']
    assert pkt['independent_stall_review']['advice']['recommend']=='change_origin'
    dec=[dict(at=90,folder='op',audit_response='change approach')]
    op=tmp_path/'operator/op'
    (op/'attempt').mkdir(parents=True)
    c.write(op/'accepted.json',dict(attempt='attempt'))
    c.write(op/'attempt/receipt.json',dict(session_id='different'))
    (op/'attempt/prompt.txt').write_text(ab_operator.MARKER+c.compact(pkt))
    sr.verify(tmp_path,dec)
    c.write(op/'attempt/receipt.json',dict(session_id='fresh'))
    with pytest.raises(ValueError):sr.verify(tmp_path,dec)
