"""Offline tests: no model, CP3 run or changes to live lane state."""
import pytest
from . import common as c, nemesis, review, strategy_director as sd


def proposal(key='reset',path='late',replace=True):
    info=dict(replace=replace,condition='fold across underside',evidence='edge retreated',
              hypothesis='pinch tension closes the opening',mechanism='change depth before spread',
              upstream='turn earlier while the wrists are clear',peer_role='peer preserves curl',
              expected='both borders follow')
    return dict(strategy=info,selected_slot=key,next_path=path,target='first_wrist',
                retain='coupled jaws',trigger='low entry',falsifier='lower lip recedes',
                next_experiment='separate the borders before the compact turn')


def accepted(folder,value):
    attempt=folder/'mock'
    attempt.mkdir(parents=True)
    (attempt/'prompt.txt').write_text('offline only')
    c.write(attempt/'response.json',value)
    c.write(attempt/'receipt.json',dict(prompt_sha256=c.sha(attempt/'prompt.txt'),
            status='verified',model=c.astra.MODEL,effort='ultra',agent_spawns=0))
    c.write(folder/'accepted.json',dict(attempt='mock',effort='ultra',sha=c.sha(attempt/'response.json')))


def roots(tmp_path):
    parent=tmp_path/'runs/000004'
    job=tmp_path/'runs/000005'
    job.mkdir(parents=True)
    parent.mkdir()
    old=dict(id=4,run='older',series=sd.SERIES,lane=c.LANE,revision='continuity-v14',
             source=None,cp3='cp3',seed=18207,friction=.5,image='image')
    c.write(parent/'launch.json',old)
    c.write(parent/'closed.json',dict(release=True))
    return parent,job,old


@pytest.mark.parametrize('key',['reset','2@42'])
def test_handoff_uses_lane_keys_and_rejects_tampering(monkeypatch,tmp_path,key):
    prev,job,m=roots(tmp_path)
    accepted(prev/'ultra',dict.fromkeys(['observed_progress','blocked_by','retain','avoid_repeating',
                                         'next_experiment','falsifier','why_this_start','restore_evidence'],'prior'))
    monkeypatch.setattr(nemesis,'protect',lambda _: (m,{}))
    monkeypatch.setattr(sd,'context',lambda *_:dict(trials=[]))
    slot=dict(id=2,at=42,stage='align',intent='secure both folds')
    monkeypatch.setattr(review,'catalog',lambda _: {'2@42':slot})
    def ask(folder,effort,prompt,schema,images,state):
        assert effort=='ultra' and '2@42' in prompt
        value=proposal(key)
        c.jsonschema.validate(value,schema)
        accepted(folder,value)
        return value
    monkeypatch.setattr(c,'ask',ask)
    plan=sd.bootstrap(job,prev,dict(source=dict(id=1,at=915),path='early'))
    assert plan['source']==(None if key=='reset' else slot)
    assert plan['path']=='late'
    assert sd.validated_mandate(job,plan,plan['test'],plan['source'])['mechanism']=='change depth before spread'
    plan['mandate']['mechanism']='unapproved'
    with pytest.raises(ValueError):
        sd.validated_mandate(job,plan,plan['test'],plan['source'])


@pytest.mark.parametrize('replace',[True,False])
def test_review_can_replace_or_retain_verified_live_choice(tmp_path,monkeypatch,replace):
    prev,job,m=roots(tmp_path)
    m.update(revision=nemesis.VERSION,strategy='09')
    c.write(prev/'launch.json',m)
    slot=dict(id=2,at=42)
    branch=dict(selected_slot='2@42',next_path='early',from_run='older')
    choice=proposal('reset' if replace else '2@42',replace=replace)
    goal=choice.pop('target')
    trigger=choice.pop('trigger')
    choice.update(dict.fromkeys(('matched_condition','avoid_repeating','blocked_by','counterexample',
                                'observed_progress'),'example'))
    choice.update(issues=['stall'],change='entry',reviewable=True,terminal_dressed=False,
                  research=dict(actual_action=True,cloth_response='recoiled',next_target=goal,
                                expected_trigger=trigger,regression='unclear',prediction_result='untested'))
    assert not sd.error(choice,branch)
    accepted(prev/'ultra',choice)
    c.write(prev/'portfolio.json',{})
    c.write(prev/'nemesis.json',dict(verdict='unconfirmed'))
    monkeypatch.setattr(review,'BASE',tmp_path)
    monkeypatch.setattr(review.strategy,'verified_choice',lambda *a:branch)
    monkeypatch.setattr(review.strategy,'applied_summary',lambda *a:{})
    def adjudicate(*args):
        return dict(args[-1],test=dict(mode='adaptive',target=goal,trigger=trigger))
    monkeypatch.setattr(nemesis,'adjudicate',adjudicate)
    review.learn(prev,m,dict(stage='enter',step=125),{'2@42':slot},choice,
                 dict(closed_valid=True,raw_points=5,success=False))
    plan=c.read(tmp_path/'next.json')
    assert plan['source']==(None if replace else slot)
    assert plan['path']==('late' if replace else 'early')
    audit=c.read(prev/'autonomy.json')
    assert audit['status']==('replaced' if replace else 'validated')
    assert sd.validated_mandate(job,plan,plan['test'],plan['source'])['replace']==replace
    assert c.read(prev/'strategy-outcome.json')['selected']==plan['mandate']
    assert sd.bootstrap(job,prev,plan) is plan


def test_independent_and_frozen_paths(tmp_path):
    prev,job,m=roots(tmp_path)
    c.write(prev/'launch.json',dict(m,mandate=dict(mechanism='keep test')))
    plan=dict(mandate={'mechanism':'private solution'})
    assert not sd.validated_mandate(job,plan,dict(mode='independent'),None)
    assert sd.validated_mandate(job,plan,dict(mode='active_test'),None)==dict(mechanism='keep test')
    assert sd.error(proposal(replace=False),dict(selected_slot='4@12',next_path='late'))
    assert sd.error(proposal(replace=False),dict(selected_slot='reset',next_path='early'))
    assert not sd.error(proposal(replace=True),dict(selected_slot='reset',next_path='early'))
    frozen=dict(test=dict(mode='independent'))
    assert 'mandate' not in sd.assign(frozen,proposal(),'prior','receipt')
