"""Local-only reviews. Optional archive fixtures never call a model or simulator."""
import os
from pathlib import Path

import pytest

from . import common as c, nemesis, origin_choice as choice, review
from . import strategy_director as sd, transfer_portfolio as portfolio
from .test_origin_choice import option
from .test_strategy_director import accepted, proposal, roots


def answer(slot='reset', paired='none'):
    value=proposal(slot)
    learning=dict(outcome='right return occluded despite the paired draw',
                  reuse='preserve the earlier low scoop and approach turn',
                  explore='unload the center via the opposite base',
                  changed_cause='change the loaded contact before the snag',
                  revise_if='if the upper border retreats inspect curl before transfer')
    value['origin_review']=dict(choice='reset' if slot=='reset' else slot,
        gain=option('none','retain first enclosure'),before=option('none','change presentation'),
        reset=option('reset','alter corner loading'),paired=option(paired,'unload midspan'),
        alternatives=[] if slot=='reset' else [option(slot,'change moving anchor')],
        constraint='return hidden',recurring=True,rationale='measure the slack response',
        peer_role='preserve another approach',learning=learning)
    return value


def test_all_eligible_slots_can_win_and_probe_required(tmp_path):
    m=dict(id=40,lane='A')
    slots={f'40@{i}':dict(id=40,at=i,stage='wrists') for i in range(1000)}
    out=portfolio.build(tmp_path,m,slots,{})
    context=dict(transfer_options=out)
    assert portfolio.keys(context)==set(slots)
    a=answer('40@247')
    assert not choice.error(a,{'40@999'},context)
    out['current_restore']=dict(job=40,probe_at=248)
    a['restore_action_verified']=True
    assert choice.error(a,set(),context)
    out['current_restore']['probe_at']=247
    assert not choice.error(a,set(),context)
    out['pair_candidates']=[[40,'enveloped','held',[247]]]
    assert choice.error(a,set(),context)
    a['origin_review']['paired']['slot']='40@247'
    assert not choice.error(a,set(),context)
    a['origin_review']['paired']['slot']='1@27'
    assert choice.error(a,set(),context)


def test_failure_repetition_and_new_conditions():
    a=answer()
    a['strategy']['mechanism']='lift R1 by 10 mm'
    event=dict(ref='A105',origin='reset',route='compact',outcome='failure_observed',
               prediction='contradicted',restore='fresh',planned='lift R1 by 5 mm')
    ctx=dict(origin_history=dict(lane='A',outcomes=[event]))
    assert choice.error(a,set(),ctx)
    a['next_path']='early'
    assert not choice.error(a,set(),ctx)
    a['next_path']='late'
    event['restore']='unmatched'
    assert not choice.error(a,set(),ctx)
    ctx.update(transfer_options=dict(current_start=dict(origin='reset',route='compact')),
               portfolio=dict(current_strategy=dict(mechanism=event['planned'])))
    a['research']=dict(actual_action=True,trigger_observed=True,target_status='failed',
                       prediction_result='contradicted',next_mode='adaptive')
    assert choice.error(a,set(),ctx)
    a['research']['next_mode']='independent'
    assert not choice.error(a,set(),ctx)
    a['research']['next_mode']='adaptive'
    a['strategy']['mechanism']='change corner angle before lifting R1'
    assert not choice.error(a,set(),ctx)


@pytest.mark.parametrize('mode',['adaptive','active_test','independent'])
def test_v19_handover_and_signed_assignment(tmp_path,monkeypatch,mode):
    prev,job,m=roots(tmp_path)
    m.update(revision='bilateral-v19',route='reference',package='old',
             lessons=[dict(operator_update='previous HITL')],test=dict(mode=mode))
    c.write(prev/'launch.json',m)
    accepted(prev/'ultra',dict.fromkeys(['observed_progress','blocked_by','retain','avoid_repeating',
        'next_experiment','falsifier','why_this_start','restore_evidence'],'prior'))
    monkeypatch.setattr(c,'HOME',tmp_path)
    monkeypatch.setattr(nemesis,'protect',lambda _:(m,{}))
    monkeypatch.setattr(review,'catalog',lambda _: {})
    monkeypatch.setattr(sd.wrist_learning,'reference_images',lambda *a:[])
    calls=[]
    def ask(folder,effort,prompt,schema,images,state):
        assert 'transfer_options' in prompt and effort=='ultra'
        result=answer()
        c.jsonschema.validate(result,schema)
        accepted(folder,result)
        calls.append(1)
        return result
    monkeypatch.setattr(c,'ask',ask)
    external=dict(lessons=[dict(operator_update='this HITL')])
    assert sd.bootstrap(job,prev,external) is external and not calls
    plan=sd.bootstrap(job,prev,dict(test=dict(mode=mode)))
    assert len(calls)==1 and plan['test']['mode']=='adaptive'
    assert (job/'deferred-v19.json').exists()==(mode!='adaptive')
    assert sd.validated_mandate(job,plan,plan['test'],None)['transfer']['reuse']
    c.write(prev/'launch.json',dict(m,revision=nemesis.VERSION))
    assert sd.bootstrap(job,prev,plan) is plan and len(calls)==1
    plan['mandate']['transfer']['reuse']='tampered'
    with pytest.raises(ValueError):
        sd.validated_mandate(job,plan,plan['test'],None)


def test_normal_v20_review_transfer_visible_and_pinned_modes_isolated(tmp_path):
    from . import adaptive_context
    import json
    prev,job,m=roots(tmp_path)
    m.update(revision='transfer-v20',lessons=[dict(operator_update='old one-time request')])
    c.write(prev/'launch.json',m)
    signed=answer('2@42')
    signed.update(research=dict(next_target=signed.pop('target'),expected_trigger=signed.pop('trigger')))
    accepted(prev/'ultra',signed)
    test=dict(mode='adaptive',target='first_wrist',trigger='low entry')
    source=dict(id=2,at=42)
    plan=sd.assign(dict(test=test,source=source),signed,m['run'],c.read(prev/'ultra/accepted.json')['sha'])
    assert sd.bootstrap(job,prev,plan) is plan
    mandate=sd.validated_mandate(job,plan,test,source)
    payload=json.loads(adaptive_context.render(dict(experiment_strategy=mandate)))
    assert payload['experiment_strategy']['transfer']['revise_if']==signed['origin_review']['learning']['revise_if']
    assert sd.validated_mandate(job,plan,dict(mode='independent'),source)=={}
    assert not sd.assign(dict(plan,source=None),signed,m['run'],'bad').get('mandate')


@pytest.mark.parametrize('lane,id_,tick',[('A',23,125),('B',24,119)])
def test_archived_postrun_review(monkeypatch,tmp_path,lane,id_,tick):
    archive=os.getenv('PHYRC_AB_ARCHIVE')
    if not archive:
        pytest.skip('Set PHYRC_AB_ARCHIVE to replay local post-run observations')
    home=Path(archive)
    root=home/('parallel' if lane=='B' else '')/'runs'
    job=root/f'{id_:06d}'
    m=c.read(job/'launch.json')
    slots={f"{s['id']}@{s['at']}":s for s in c.read(job/'checkpoints.json')}
    monkeypatch.setattr(c,'HOME',home)
    readings=dict(run=id_,probe=c.read(job/'probe.json'))
    choice.attach(readings,m,slots)
    info=readings['transfer_options']
    assert id_ in info['interrupted_observations_only']
    assert any(row[0]==id_ and tick in row[-1] for row in info['pair_candidates'])
    assert info['examples'] and portfolio.keys(readings)==set(slots)
    assert all(row['ref']!=f'{lane}{id_:03d}' for row in readings['origin_history']['outcomes'])
    assert any(row.get('observed_boundary') for row in readings['origin_history']['outcomes'])
    key=f'{id_}@{tick}'
    a=answer(key,key)
    a['restore_action_verified']=True
    assert not choice.error(a,set(),readings)
    # Interrupted is never interpreted as a regular migration or a supported target.
    initial=dict(source=slots[key])
    assert sd.bootstrap(tmp_path,job,initial) is initial
