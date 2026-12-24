"""Local-only context isolation, cost attribution and event retention checks."""
import os
from pathlib import Path
from types import SimpleNamespace
import uuid
import pytest
from . import common as c, efficiency as ef, astra, ab_operator

def _payload(step,**kw):
    packet=dict(step=step,job=11,lane=c.LANE,stage='wrists',route='reference',
        actual={'jaw':[step]},checkpoint_groups=['2@4'],can_branch=True,
        experiment='sensor contract',lessons=['unverified'],wrist_comparison={'scope':'archive'},
        wrist_transition={'at':step},single_support={'confirmed':{}},image_steps=[step])
    packet.update(kw)
    return 'instructions'+ab_operator.MARKER+c.compact(packet)

def seed(tmp_path):
    actor=SimpleNamespace(folder=tmp_path/'000011',history=[dict(at=12)])
    dst=actor.folder/'operator'/'0000012-abc'
    path=dst/'attempt'
    path.mkdir(parents=True)
    (path/'prompt.txt').write_text(_payload(12))
    c.write(path/'response.json',dict(confirmed=False))
    c.write(dst/'accepted.json',dict(attempt='attempt',sha=c.sha(path/'response.json')))
    rec=dict(model=astra.MODEL,effort='ultra',status='verified',agent_spawns=0,
        prompt_sha256=c.sha(path/'prompt.txt'),turn_ids=['T'],session_id=str(uuid.uuid4()),
        usage=dict(input_tokens=200,output_tokens=5),thread_usage=dict(input_tokens=200,output_tokens=5))
    c.write(path/'receipt.json',rec)
    ef.accepted(actor,12,dst,_payload(12))
    return actor,dst.parent/'0000027-bcd'

def test_same_episode_only(tmp_path):
    actor,dst=seed(tmp_path)
    reuse=ef.offer(actor,27,_payload(27),dst)['reuse']
    _,out=ef._decode(reuse['prompt'])
    assert out['actual']==dict(jaw=[27]) and out['wrist_transition']==dict(at=27)
    assert out['checkpoint_groups']==['2@4'] and out['can_branch']
    assert out['single_support']==dict(confirmed={}) and out['image_steps']==[27]
    assert 'experiment' not in out and 'experiment' in out['continuation']['unchanged_references']
    assert 'lessons' not in out and 'wrist_comparison' not in out
    changed=ef.offer(actor,27,_payload(27,lessons=['revoked']),dst)['reuse']
    assert ef._decode(changed['prompt'])[1]['lessons']==['revoked']
    for edit in [dict(stage='check'),dict(stage='grasp'),dict(job=7),dict(lane='other'),
                 dict(route='other'),dict(initial_proposal={}),dict(error='rejected')]:
        assert not ef.offer(actor,27,_payload(27,**edit),dst)
    assert not ef.offer(actor,27,_payload(27),dst.parent.parent/'consult'/dst.name)
    assert not ef.offer(actor,12,_payload(12),dst)
    actor.wrist_mode='independent'
    assert not ef.offer(actor,27,_payload(27),dst)
    actor.wrist_mode='adaptive'
    actor._accepted_operator['turn_ids']=['turn']*ef.WINDOW_TURNS
    assert not ef.offer(actor,27,_payload(27),dst)

def test_bad_resume_retries_same_full_observation(monkeypatch,tmp_path):
    actor,dst=seed(tmp_path)
    prompt=_payload(27)
    reuse=ef.offer(actor,27,prompt,dst)
    seen=[]
    def fake(path,effort,text,schema,images,**opts):
        seen.append((text,effort,images))
        if len(seen)==1:
            assert opts.get('prior')
            raise ValueError('stale')
        if len(seen)>2:raise InterruptedError
        assert not opts.get('prior')
        path.mkdir(parents=True)
        c.write(path/'response.json',dict(ok=True))
        return dict(ok=True)
    monkeypatch.setattr(c,'STOP',tmp_path/'stop')
    monkeypatch.setattr(c,'note',lambda **kw:None)
    monkeypatch.setattr(c.astra,'ask',fake)
    assert c.ask(dst,'ultra',prompt,c.fields(ok=c.BOOL),['same'],'think',**reuse)==dict(ok=True)
    assert len(seen)==2 and seen[1]==(prompt,'ultra',['same']) and seen[0][0]!=prompt

def test_usage_thread_binding(monkeypatch,tmp_path):
    monkeypatch.setenv('CODEX_HOME',str(tmp_path))
    sid=str(uuid.uuid4())
    path=tmp_path/'sessions'/('rollout-test-'+sid+'.jsonl')
    path.parent.mkdir()
    def usage(i):return dict(input_tokens=100*i,output_tokens=5*i)
    def add(i):
        c.add(path,dict(type='turn_context',payload=dict(model=astra.MODEL,effort='ultra',turn_id=str(i))))
        c.add(path,dict(type='token_usage_record',payload=dict(turn_id=str(i),response_id='r'+str(i),
                model=astra.MODEL,thread_id=sid,thread_token_usage=usage(i),turn_token_usage=usage(1))))
    add(1)
    r=dict(session_id=sid,at=12,sha='one')
    assert astra._verify(sid,usage(1),'ultra',receipt=r)==1
    add(2)
    after=dict(session_id=sid,parent_step=12,parent_sha='one')
    assert astra._verify(sid,usage(2),'ultra',r,after)==1 and after['usage']==usage(1)
    p=dict(step=23,continuation=dict(previous_at=12,previous_decision='one'))
    ef.validate_link(r,after,p)
    for error in [dict(parent_step=16),dict(parent_sha='different'),dict(session_id='other'),dict(usage=usage(2))]:
        with pytest.raises(ValueError):ef.validate_link(r,dict(after,**error),p)
    for prior in [None,dict(r,turn_ids=['0']),dict(r,thread_usage=usage(0)),dict(r,session_id='other')]:
        with pytest.raises(ValueError):astra._verify(sid,usage(2),'ultra',prior,{})
    with pytest.raises(ValueError):astra._command('max',[],sid)
    cmd=astra._command('ultra',['view.png'],sid)
    assert cmd[-2:]==[sid,'-'] and 'read-only' in cmd and '--last' not in cmd
    assert 'resume' not in astra._command('ultra',[])

def test_never_lose_intervening_wrist_confirmation():
    rows=[dict(at=i,side='left',verdict='unverified') for i in range(29)]
    rows[12]['verdict']='confirmed'
    r=ef.support_evidence(rows,'17@12',17)
    assert rows[12] in r['independent_support'] and rows[13] in r['independent_support']
    assert len(r['independent_support_ledger'])==len(rows)
    assert r['independent_support_ledger'][12]==[12,'left','confirmed']

def test_b017_regression():
    root=os.getenv('PHYRC_AB_ARCHIVE')
    if not root:pytest.skip('Local B017 archive required')
    p=Path(root)/'parallel/runs/000017'
    claims=c.lines(p/'single-support.jsonl')
    assert c.read(p/'closed.json')['release'] and len(claims)==12
    data=ef.support_evidence(claims,c.read(p/'branch-intent.json')['selected_slot'],17)
    assert [409,'left','confirmed'] in data['independent_support_ledger']
    assert [416,'left','unverified'] in data['independent_support_ledger']
    assert any(x.get('folder')=='0000409-left' for x in data['independent_support'])
    assert c.read(p/'nemesis.json')['milestones'][-1]['at']==409
