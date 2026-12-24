"""Synthetic v29 integration and optional owner-only read-only archive checks."""
import os
from pathlib import Path

import pytest

from . import ab_operator, common as c, cross_origin, origin_choice, post_wrap as p, review, strategy
from .test_hitl_lineage import SCOPE, automatic, instruction, record, task


def observed():
    d=dict(stage='wrists',at=72)
    for side in ('left','right'):
        d.update({side:'Blue wraps the wrist.',side+'_state':'enveloped',
                  side+'_wrap':'covered',side+'_exposure_view':'none'})
    return d


def test_only_actual_simultaneous_positive_coverage():
    d=observed()
    assert p.observed(d)
    assert p.observed(dict(d,right_wrap='cuff',stage='sleeves'))
    for variant in [dict(stage='enter'),dict(left=''),dict(left_state='lost'),dict(right_state='unknown'),
                    dict(right_exposure_view='overview'),dict(right_wrap='uncertain'),dict(left_wrap='outside'),
                    dict(right_wrap='occluded',right_state='held'),dict(left_wrap=None,bilateral_now=True)]:
        assert not p.observed(dict(d,**variant))


def test_local_a036_and_v29_transfer_without_carrying_grants(tmp_path):
    src=dict(id=36,at=83,run=cross_origin.A036)
    next_src=dict(id=38,at=81)
    earlier=dict(id=37,at=72)
    goal=dict(instruction('R1'),upper_mission='overhead-v28',retain_wrap=True,
              post_wrap_only=True,release=True,held=True)
    book={'scope':SCOPE,'cases':[]}
    record(tmp_path,book,'A',37,[goal],task(38,next_src),src=src)
    first=automatic(tmp_path,book,'A',38,next_src)
    assert first[0]['exchange_lineage']['origin']==37
    record(tmp_path,book,'A',38,first,task(39,earlier),src=next_src)
    second=automatic(tmp_path,book,'A',39,earlier)
    for result in (first,second):
        row=result[0]
        assert row['post_wrap_only'] and row['exchange_goal']=='R1'
        assert row['retain_wrap'] and row['rear_entry'] and row['upper_mission']=='overhead-v28'
        assert not {'release','held','support'} & set(row)
    for mode in ('active_test','independent'):
        assert automatic(tmp_path,book,'A',39,earlier,test=task(39,earlier,mode),lessons=[])==[]


def test_no_reset_or_earlier_assignment_while_comparison_remains():
    old=dict(series=p.SERIES,lane='A',policy={'upper_origins.py':'x'},operator='ultra',
             revision=review.nemesis.VERSION,source={'id':37},route='reference')
    assert not p.enabled(old) and review._practice_path(old)=='early'
    now=dict(old,policy={'post_wrap.py':'x'})
    assert p.enabled(now) and not review._practice_path(now)
    assert not review._reproduction_error(now,dict(reviewable=True,terminal_dressed=True))
    assert p.enabled(dict(old,lessons=[dict(post_wrap_only=True)]))
    assert not p.enabled(dict(now,series='other'))
    assert 'No reset' in ab_operator.check({'selected_slot':'reset'},{'post_wrap_only':True},set())
    for key,target in [('reset','forearms'),('21@887','forearms'),('37@72','pickup')]:
        why=origin_choice.error(dict(selected_slot=key,research={'next_target':target}),
                                {'37@72'},{'post_wrap_only':True})
        assert 'post-wrap' in why
    assert 'choose reset.' not in p.review_rules(origin_choice.RULES)


def test_current_provisional_excludes_unseen_and_failed_probe(tmp_path):
    from participant.score_first import wrist_slot
    job=tmp_path/'runs'/'000040'
    job.mkdir(parents=True)
    m=dict(id=40,lane='A',run='this',cp3=wrist_slot.CP3,friction=.5,seed=18207,
           series=p.SERIES,image=p._IMAGE,operator='ultra',policy={'post_wrap.py':'x'},source={'id':37})
    c.write(job/'launch.json',m)
    c.write(job/'probe.json',dict(observed_at=36))
    points=(18,36,42,72,85)
    slots=[dict(id=40,run='this',stage='wrists',at=t,frame=str(t),digest='abc') for t in points]
    c.write(job/'checkpoints.json',slots)
    for t in points:
        c.add(job/'commands.jsonl',dict(step=t,save=True,frame=str(t)))
    st=strategy.Strategist(job,'A')
    st.manifest=m
    st.archive={}
    assert st.available(100)=={}
    for t in points:
        c.add(job/'decisions.jsonl',dict(observed(),at=t,restore_action='worked' if t==36 else 'none',
              left_wrap='uncertain' if t==42 else 'covered'))
    assert list(st.available(85))==['40@36','40@72']
    assert not p.eligible(job,slots[1])
    assert not p.eligible(tmp_path/'runs'/'000041',slots[1])
    c.write(job/'probe.json',dict(observed_at=42))
    assert st.available(100)=={}


@pytest.mark.parametrize('lane,number,parent,at',[('A',40,37,72),('B',52,50,36)])
def test_approved_local_only_and_fallback(lane,number,parent,at):
    path=os.getenv('PHYRC_AB_ARCHIVE')
    if not path:pytest.skip('Optional local archive')
    root=Path(path)
    if lane=='B':root=root/'parallel'
    job=root/'runs'/f'{number:06d}'
    rows=c.read(job.parent/f'{parent:06d}'/'checkpoints.json')
    src=next(s for s in rows if s['at']==at)
    assert p.eligible(job,src)
    assert p.eligible(job,dict(src,trace='attached'))
    assert p.fallback(job,lane)==src
    assert p.fallback(job,lane,exclude={f'{parent}@{at}'})!=src
    assert p.fallback(job,'B' if lane=='A' else 'A') is None
    for invalid in [None,dict(src,frame='altered'),dict(src,digest='tamper'),
                    dict(src,parent_lane='B' if lane=='A' else 'A'),dict(src,stage='enter')]:
        assert not p.eligible(job,invalid)
    if lane=='A':
        old=c.read(job.parent/'000021'/'checkpoints.json')
        assert not p.eligible(job,next(s for s in old if s['at']==887))
        assert p.eligible(job,next(s for s in c.read(job.parent/'000038'/'checkpoints.json') if s['at']==81))
    else:
        assert not p.eligible(job,next(s for s in rows if s['at']==18))


def test_no_replacement_available_keeps_review_without_reset(tmp_path):
    job=tmp_path/'runs'/'000040'
    prior={'37@72':dict(id=37,at=72)}
    provisional={'40@14':dict(id=40,at=14)}
    positive=dict(restore_action_verified=True,reviewable=True)
    assert p.pending(job,{},positive)
    assert p.pending(job,provisional,dict(positive,restore_action_verified=False))
    assert not p.pending(job,provisional,positive)
    assert not p.pending(job,prior,{})
    assert p.recovery(job,provisional) is None
    assert p.recovery(job,dict(prior,**provisional))==prior['37@72']
