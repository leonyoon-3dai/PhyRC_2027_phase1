"""CPU-only fixtures. No live data or remote calls."""
import json
import pytest
from . import experience as exp, ab_learning as ab, restore_research as rr, nemesis, nemesis_evidence
from .test_experience import SCOPE
from .test_restore_memory import setup


def sealed(home,monkeypatch):
    parent,job,src=setup(home,monkeypatch)
    commands=[dict(json.loads(x),frame='rgb') for x in (parent/'commands.jsonl').read_text().splitlines()]
    (parent/'commands.jsonl').write_text(''.join(json.dumps(x)+'\n' for x in commands))
    exp.store(parent/'verified.json',dict(exp.read(parent/'verified.json'),commands=exp.sha(parent/'commands.jsonl')))
    exp.store(job/'launch.json',dict(exp.read(job/'launch.json'),revision=nemesis.VERSION))
    exp.store(job/'verified.json',dict(exp.read(job/'verified.json'),launch=exp.sha(job/'launch.json')))
    surface=dict(axes='W',right=dict(blue_tip=[-3,-10,2,[2,4]]),finger_gap=[60,62],span=300,tool_clearance=53)
    event=dict(at=0,until=1,test='hold R0 move R1',blocked=[],nonzero_steps=1,sent=['R1.forward+'],
               measured=dict(jaws_W_mm=[[-5.4,0,0],[0,7,0]]),restore='different',path_mm=[5.6,7.1],
               span_before_after_mm=[300,306],cloth_report='hidden')
    exp.store(job/'physical-evidence.json',dict(run='B2',lane='B',events=[event],
              surfaces=[dict(surface,at=0),dict(surface,at=1,span=306)],
              trace=dict(steps=3,usable=True,actions_match=True,previous_actions_match=True)))
    exp.store(job/'initial-observation.json',dict(run='B2',source=dict(receipt=src['digest'],frame=src['frame'])))
    closed=exp.read(job/'closed.json')
    exp.store(job/'nemesis.json',dict(run='B2',trace=closed['trace'],review=closed['review'],
              verdict='restore_unmatched',applied=True,effects_sha=exp.sha(job/'physical-evidence.json'),
              state_sha=exp.sha(job/'initial-observation.json')))
    exp.store(job/'closed.json',dict(closed,nemesis=exp.sha(job/'nemesis.json')))
    exp.store(home/'reference-book.json',{})
    monkeypatch.setattr(ab,'reference',lambda home:dict(cases=[],scope=SCOPE))
    return parent,job,src,exp.case(job,'B')


def fake_call(folder,effort,prompt,schema,images,**kwargs):
    assert effort=='max' and prompt.startswith(rr.POLICY) and schema==rr.REPORT
    assert 'raw_points' not in prompt and 'next_experiment' not in prompt
    assert images==['parent','fresh']
    folder.mkdir(parents=True)
    (folder/'prompt.txt').write_text(prompt)
    exp.store(folder/'receipt.json',dict(status='verified',model=ab.astra.MODEL,effort=effort,
              agent_spawns=0,prompt_sha256=exp.sha(folder/'prompt.txt'),wall_s=31,
              usage=dict(input_tokens=120,output_tokens=9)))
    report=dict(at=0,until=1,r0_effect='left drift',r1_effect='travel',mismatch='hidden pinch',
                recheck='inspect the same edge',compensation='conditional relief only',
                reject_if='opening recedes',uncertainty='occlusion')
    exp.store(folder/'response.json',report)
    return report


def test_research_diagnostics_are_isolated_and_frozen(tmp_path,monkeypatch):
    p,j,s,c=sealed(tmp_path,monkeypatch)
    assert ab.restore_candidates(tmp_path,[c])==[c] and ab.candidates([c])==[]
    meta=rr.context(j,c)
    xyz=meta['views'][0]['right']['blue_tip']
    assert xyz['toward_wrist']==-10 and xyz['normal_up']==2
    assert meta['events'][0]['jaws_W_mm'][0][0]==-5.4
    with pytest.raises(ValueError):rr.verify(meta,dict(at=1,until=2))
    before=exp.freeze(tmp_path,tmp_path/'pinned',SCOPE)
    monkeypatch.setattr(ab,'screenshots',lambda root,job,*a:['parent' if job==p else 'fresh'])
    monkeypatch.setattr(ab.astra,'ask',fake_call)
    calls=[]
    monkeypatch.setattr(nemesis,'refresh_costs',calls.append)
    ab.analyze(tmp_path,c,ab.Stopped(tmp_path))
    assert calls==[j]
    folder=tmp_path/'learning'/ab._id(c)
    assert nemesis_evidence._learning(j,tmp_path,exp.read(j/'launch.json'))==folder
    with monkeypatch.context() as offline:
        offline.delenv('PHYRC_ULTRA_AB',raising=False)
        assert nemesis_evidence._learning(j,tmp_path,exp.read(j/'launch.json'))==folder
    costs,attempts=nemesis_evidence._calls(j,folder)
    assert costs['learning']['wall_s']==31 and costs['learning']['input_tokens']==120
    assert attempts and costs['learning']['accepted']==1
    assert not ab.restore_candidates(tmp_path,[c])
    assert ab.catalog([ab._verified(folder,c)])==[]
    pin=exp.snapshot(tmp_path,SCOPE)
    assert not pin['book']['catalog']
    assert pin['sha']!=before['sha'] and before==exp.freeze(tmp_path,tmp_path/'pinned',SCOPE)
    assert pin['book']['cases'][-1]==c
    info=exp.retrieve(pin,'wrists',restoring=True,lane='B',source=s)
    card=info['restore_diagnostics']['max_restore_research'][0]
    assert card['jaws_W_mm'][0][0]==-5.4 and card['compensation']=='conditional relief only'
    assert not info['review_examples'] and not info['observed_examples']
    assert [x['id'] for x in info['cards']]==['restore.recheck']
    for other in [exp.retrieve(pin,'wrists','left',lane='B',source=s),exp.discoveries(pin),
                  exp.restore_diagnostics(pin,'A',s),exp.restore_diagnostics(pin,'B',dict(s,root='other'))]:
        assert 'conditional relief only' not in str(other)
    marker=exp.read(folder/'accepted.json')
    (folder/marker['attempt']/'prompt.txt').write_text('changed')
    after=exp.snapshot(tmp_path,SCOPE)
    assert 'analysis-B000002' in after['excluded'] and not after['book'].get('restore_research')


@pytest.mark.parametrize('file',['nemesis.json','physical-evidence.json','initial-observation.json',
                                 'interrupted.json','commands.jsonl','ultra/abc/response.json'])
def test_tampering_prevents_scheduling(tmp_path,monkeypatch,file):
    p,j,s,c=sealed(tmp_path,monkeypatch)
    (j/file).write_text('{}')
    assert not ab.restore_candidates(tmp_path,[c])


def test_parent_commands_required(tmp_path,monkeypatch):
    p,j,s,c=sealed(tmp_path,monkeypatch)
    (p/'commands.jsonl').write_text('{}')
    assert not ab.restore_candidates(tmp_path,[c])
