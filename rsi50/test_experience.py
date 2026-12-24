"""Synthetic archives only. No access to simulation, agents, private logs or network."""
import json
from pathlib import Path
import pytest
from . import experience as e, watch_experience as w
from .common import read,sha

SCOPE=['test','cpu',.5,18207]
def fixture(home,lane='A',n=2,source=None,seed=18207):
    j=e.directories(home)[lane]/'runs'/f'{n:06d}'
    run=lane+str(n)
    e.store(j/'launch.json',dict(lane=lane,run=run,id=n,cp3='test',image='cpu',seed=seed,friction=.5,source=source))
    e.store(j/'end.json',dict(run=run,id=n,stage='wrists',step=3,support='left'))
    choices=[dict(at=i,check='check cloth',intent='follow',stage='wrists',left_state='held' if i else 'unknown',
             right_state='unknown',effect=effect,change='motion'+str(i),restore_action='worked',bilateral_now=False,
             arms_bearing=False) for i,effect in enumerate(['initial','progress','ineffective','recovered'])]
    actions=[dict(step=i,action=[[1]+[0]*8,[0]*9] if i!=3 else None) for i in range(4)]
    for name,items in [('decisions',choices),('commands',actions)]:
        (j/(name+'.jsonl')).write_text(''.join(json.dumps(r)+'\n' for r in items))
    e.store(j/'verified.json',dict(trace='trace',steps=3,run=run,valid=True,closed_valid=True,raw_points=42,
        commands=sha(j/'commands.jsonl'),decisions=sha(j/'decisions.jsonl'),launch=sha(j/'launch.json')))
    u=j/'ultra'/'abc'
    e.store(u/'response.json',dict({k:run+' '+k for k in e.FIELDS},change='support',reviewable=True,restore_action_verified=bool(source)))
    (u/'prompt.txt').write_text('Do not import prompt')
    e.store(u/'receipt.json',dict(effort='ultra',status='verified',model='gpt-6.3-astra',agent_spawns=0,prompt_sha256=sha(u/'prompt.txt')))
    e.store(j/'ultra/accepted.json',dict(attempt='abc',effort='ultra',sha=sha(u/'response.json')))
    e.store(j/'closed.json',dict(trace='trace',review=sha(u/'response.json'),release=True,change='support',finished=n))
    return j

def test_freeze_and_detect(tmp_path):
    home=tmp_path/'archive'
    a=fixture(home)
    b=fixture(home,'B')
    (b/'closed.json').rename(b/'pending')
    start=w.signature(home)
    old=e.freeze(home,tmp_path/'old',SCOPE)
    assert len(old['book']['cases'])==1
    (b/'pending').rename(b/'closed.json')
    assert w.signature(home)!=start
    assert old==e.freeze(home,tmp_path/'old',SCOPE)
    new=e.freeze(home,tmp_path/'new',SCOPE)
    assert old['sha']!=new['sha']
    assert len(new['book']['cases'])==2
    assert w.refresh(home,tmp_path/'local',SCOPE)==w.refresh(home,tmp_path/'local',SCOPE)
    assert new==read(tmp_path/'local/current.json')
    info=e.retrieve(new,'wrists','left')
    assert 'B2 next_experiment' in str(info) and 'B2 next_experiment' not in str(old)
    assert {x['kind'] for x in info['observed_examples']}=={'observed_gain','counterexample'}
    assert 'raw_points' not in str(new) and 'Do not import prompt' not in str(new)
    assert 'B2 next_experiment' in str(e.review_context(new,{'wrists'}))
    with pytest.raises(ValueError):w.refresh(home,home/'wrong',SCOPE)
    with pytest.raises(ValueError):e.freeze(home,tmp_path/'old',SCOPE[:-1]+[1])
    data=read(tmp_path/'old/experience.json')
    data['book']['cases']=[]
    e.store(tmp_path/'old/experience.json',data)
    with pytest.raises(ValueError):e.freeze(home,tmp_path/'old',SCOPE)

@pytest.mark.parametrize('file',['commands.jsonl','decisions.jsonl','launch.json','ultra/abc/response.json',
                                 'ultra/abc/receipt.json','ultra/abc/prompt.txt','verified.json','quarantine.json'])
def test_reject_incomplete_and_corrupt(tmp_path,file):
    j=fixture(tmp_path)
    (j/file).write_text('{}')
    out=e.snapshot(tmp_path,SCOPE)
    assert not out['book']['cases'] and 'A000002' in out['excluded']

def test_scoping_support_and_guard(tmp_path):
    fixture(tmp_path,'B',seed=42)
    fixture(tmp_path)
    snap=e.snapshot(tmp_path,SCOPE)
    assert snap['excluded']=={'B000002':'scope'}
    def ids(status,**opts):
        data=e.retrieve(snap,'wrists',status,**opts)
        return [c['id'] for c in data['cards']]
    assert 'right.follow' in ids('left') and 'left.curl' not in ids('left')
    assert 'right.follow' not in ids('right') and 'left.curl' in ids('check')
    for flags in [dict(restoring=True),dict(uncertain=True)]:
        assert ids('left',**flags)==['restore.recheck']
        d=e.retrieve(snap,'wrists','left',**flags)
        assert not d['observed_examples'] and not d['review_examples']
    assert not e.retrieve(snap,'wrists','right')['review_examples']
    assert 'finish.verify' in str(e.retrieve(snap,'finish','arms'))

def test_restore_evidence_and_lineage(tmp_path):
    fixture(tmp_path)
    j=fixture(tmp_path,n=3,source=dict(root='A2',digest='p'))
    out=e.snapshot(tmp_path,SCOPE)
    x=out['book']['cases'][1]
    assert x['kind']=='restore_only' and not x['events']
    assert 'A3 next_experiment' not in str(e.retrieve(out,'wrists','left'))
    e.store(j/'probe.json',dict(at=0,observed_at=1))
    e.store(j/'restored.json',dict(parent='p',run='A3'))
    new=e.snapshot(tmp_path,SCOPE)
    x=new['book']['cases'][1]
    assert len({x['family'] for x in new['book']['cases']})==1
    assert x['kind']=='candidate' and [r['at'] for r in x['events']]==[1,2]
    e.store(j/'restored.json',dict(parent='other',run='A3'))
    assert 'A000003' in e.snapshot(tmp_path,SCOPE)['excluded']

def test_human_candidate_version(tmp_path):
    cards=read(e.CARDS)
    f=tmp_path/'cards.json'
    e.store(f,cards)
    old=e.freeze(tmp_path,tmp_path/'old',SCOPE,f)
    e.store(f,cards+[dict(cards[0],id='HITL.test',origin='HITL',**{'class':'hypothesis'})])
    assert e.freeze(tmp_path,tmp_path/'old',SCOPE,f)==old
    new=e.freeze(tmp_path,tmp_path/'new',SCOPE,f)
    assert new['sha']!=old['sha'] and 'HITL.test' in str(e.retrieve(new,'pickup'))
    assert 'HITL.test' not in str(e.retrieve(new,'enter'))

def test_transition_index_and_old_lesson_filter(tmp_path):
    fixture(tmp_path)
    fixture(tmp_path,'B')
    snap=e.snapshot(tmp_path,SCOPE)
    idx=e.discoveries(snap)
    assert len(idx['transitions'])==1 and len(idx['transitions'][0]['roots'])==2
    assert idx['transitions'][0]['after']==['wrists','left']
    assert len(idx['reviews'])==2
    own=dict(snap['book']['cases'][0]['observations'],stage='wrists',method='support')
    other=dict(snap['book']['cases'][1]['observations'],stage='wrists',method='support')
    bad=dict(own,retain='invalid')
    hitl={'objective':'keep current manual proposal'}
    kept=e.screen_legacy([bad,other,own,own,hitl],snap,'A')
    assert len(kept)==2 and kept[0]['ref']=='A000002' and kept[1]==hitl
    assert 'invalid' not in str(kept)
