"""Offline handoffs with synthetic sealed review files only."""
from copy import deepcopy

import pytest

from . import common as c, experience, hitl_lineage as h, nemesis


SCOPE = ['commit','image',.5,18207]


def task(n, source=None, mode='adaptive'):
    return dict(mode=mode, target='forearms', parent_run=f'parent-{n-1}',
                slot=nemesis.origin(source), prediction='Check fresh cloth response.')


def record(tmp_path, book, lane, n, lessons, following, mode='adaptive', src=None):
    root = tmp_path/f'{n:06d}'
    review = root/'ultra'/'abcd'
    review.mkdir(parents=True)
    m = dict(id=n, run=f'parent-{n}', series=h.SERIES, lane=lane, cp3=SCOPE[0],
             image=SCOPE[1],friction=.5,seed=18207,operator='ultra',revision=nemesis.VERSION,
             source=src,test=task(n,src,mode),lessons=lessons)
    c.write(root/'launch.json', m)
    for name in ('physical-evidence.json','initial-observation.json','commands.jsonl','decisions.jsonl'):
        c.write(root/name, {'job':n})
    observations=dict(observed_progress=f'Partial wrap at {n}.',
                      blocked_by=f'Attached cloth followed the grip at {n}.')
    c.write(review/'response.json', observations)
    reviewed=c.sha(review/'response.json')
    c.write(root/'ultra/accepted.json',dict(attempt='abcd',sha=reviewed))
    receipt=dict(run=m['run'], trace='trace', review=reviewed,next_test=following,
                 effects_sha=c.sha(root/'physical-evidence.json'),state_sha=c.sha(root/'initial-observation.json'))
    c.write(root/'nemesis.json',receipt)
    c.write(root/'closed.json',dict(release=True,trace='trace',review=reviewed,nemesis=c.sha(root/'nemesis.json')))
    launch=c.sha(root/'launch.json')
    c.write(root/'verified.json',dict(valid=True,closed_valid=True,trace='trace',run=m['run'],
            launch=launch,commands=c.sha(root/'commands.jsonl'),decisions=c.sha(root/'decisions.jsonl')))
    book['cases'].append(dict(id=lane+root.name,scope=SCOPE[:],kind='candidate',launch=launch,
                              review=reviewed,run=m['run'],observations=observations))
    return root


def automatic(tmp_path, book, lane, n, src=None, lessons=None, test=None, **extra):
    job=tmp_path/f'{n:06d}'
    test=task(n,src) if test is None else test
    lessons=[dict(registered_test={'target':'forearms'})] if lessons is None else lessons
    plan=dict(test=test,lessons=lessons,source=src,**extra)
    pinned=dict(book=book,sha=experience.digest(book))
    before=deepcopy((plan,pinned))
    result=h.carry(job,lane,src,plan,test,lessons,pinned)
    assert before==(plan,pinned)
    return result


def instruction(tool):
    return dict(exchange_goal=tool,rear_entry=True,operator_update='direct branch specifics',
                support='both',open_now=True,lower_free=tool,arms_bearing=True)


@pytest.mark.parametrize('lane,number,tool,src,selector',[
    ('A',36,'R1',dict(id=35,at=375),'right_first'),
    ('B',48,'R0',dict(id=46,at=29),'left_first')])
def test_branch_and_reset_keep_priority_without_reusing_status(tmp_path,lane,number,tool,src,selector):
    book=dict(scope=SCOPE,cases=[])
    note=instruction(tool)
    note[selector]=[number,src['id'],src['at']]
    other=dict(id=8,at=77)  # Older physical source, same chronological feedback lineage.
    record(tmp_path,book,lane,number,[note],task(number+1,other),src=src)
    branch=automatic(tmp_path,book,lane,number+1,other)
    actual=branch[0]
    assert actual['exchange_goal']==tool and actual['rear_entry'] and actual['operator_update']
    assert 'direct branch specifics' not in str(actual)
    assert set(actual)=={'exchange_goal','operator_update','rear_entry','exchange_lineage','past_observations_only'}
    assert actual['exchange_lineage']['origin']==number
    assert 'Partial wrap' in str(actual) and 'Attached cloth' in str(actual)
    assert branch[1]==dict(registered_test={'target':'forearms'})
    record(tmp_path,book,lane,number+1,branch,task(number+2),src=other)
    reset=automatic(tmp_path,book,lane,number+2)
    assert reset[0]['exchange_goal']==tool
    assert [x['ref'] for x in reset[0]['past_observations_only']]==[f'{lane}{i:06d}' for i in (number,number+1)]
    assert reset[0]['exchange_lineage']['previous']==number+1
    assert selector not in str(reset)
    assert len(reset)==2


@pytest.mark.parametrize('mode',['independent','active_test'])
def test_no_change_in_frozen_plans_or_leak_after_solver(tmp_path,mode):
    book=dict(scope=SCOPE,cases=[])
    test=task(49,mode=mode)
    note=instruction('R0')
    record(tmp_path,book,'B',48,[note],test)
    frozen=[] if mode=='independent' else [note]
    assert automatic(tmp_path,book,'B',49,test=test,lessons=frozen)==frozen
    record(tmp_path,book,'B',49,frozen,task(50),mode=mode)
    next_run=automatic(tmp_path,book,'B',50)
    assert next_run[0]['exchange_goal']=='R0' and next_run[0]['exchange_lineage']['origin']==48


@pytest.mark.parametrize('change', ['other_lane','old_job','old_series','old_scope','unsupported',
    'legacy','new_operator','conflict','missing_marker','no_update','bad_origin','unsigned','quarantine',
    'mismatch','tampered','review_tampered','wrong_source','cross','disputed'])
def test_invalid_or_overridden_lineage_contributes_nothing(tmp_path,change):
    book=dict(scope=SCOPE,cases=[])
    src=dict(id=46,at=29)
    note=instruction('R0')
    if change=='legacy': note.pop('exchange_goal')
    if change=='missing_marker': note.pop('rear_entry')
    if change=='no_update': note.pop('operator_update')
    if change=='unsupported': note['exchange_goal']='both'
    if change=='bad_origin': note['exchange_lineage']=dict(origin=49)
    if change=='conflict': note['right_first']=[48,46,29]
    if change=='old_job': note['left_first']=[47,46,29]
    next_src=dict(id=46,at=29,parent_lane='A') if change=='cross' else None
    test=task(49,next_src)
    prev=record(tmp_path,book,'B',48,[note],test,src=src)
    case=book['cases'][0]
    if change in ('old_series','other_lane'):
        launch=c.read(prev/'launch.json')
        launch.update({'series':'foreign'} if change=='old_series' else {'lane':'A'})
        c.write(prev/'launch.json',launch)
        case['launch']=c.sha(prev/'launch.json')
    if change=='unsigned': case.pop('launch')
    if change=='old_scope': case['scope'][2]=.3
    if change=='quarantine': c.write(prev/'quarantine.json',{})
    if change=='mismatch': test['prediction']='different'
    if change=='tampered': c.write(prev/'launch.json',{})
    if change=='review_tampered': c.write(prev/'ultra/abcd/response.json',{})
    if change=='wrong_source': next_src=src
    if change=='disputed': c.write(prev/'dispute.json',{})
    lessons=[dict(operator_update='use an alternate proposal')] if change=='new_operator' else []
    assert automatic(tmp_path,book,'B',49,next_src,lessons=lessons,test=test)==lessons


def test_latest_explicit_operator_goal_replaces_previous_and_unmatched_only_warns(tmp_path):
    book=dict(scope=SCOPE,cases=[])
    record(tmp_path,book,'A',36,[instruction('R1')],task(37))
    update=[instruction('R0')]
    assert automatic(tmp_path,book,'A',37,lessons=update)==update
    record(tmp_path,book,'A',37,update,task(38))
    book['cases'][-1].update(kind='restore_only',restore_diagnostic={'mismatch':'drift'})
    next_run=automatic(tmp_path,book,'A',38)
    assert next_run[0]['exchange_goal']=='R0'
    assert next_run[0]['past_observations_only']==[dict(ref='A000037',restore_mismatch='drift')]


def test_discarded_origin_carries_priority_only_for_sealed_reset(tmp_path):
    book=dict(scope=SCOPE,cases=[])
    record(tmp_path,book,'A',36,[instruction('R1')],task(37))
    stripped=dict(mode='adaptive',target='forearms',slot='reset')
    output=automatic(tmp_path,book,'A',37,test=stripped)
    assert output[0]['exchange_goal']=='R1'
    assert len(automatic(tmp_path,book,'A',37,test=dict(stripped,target='pickup')))==1
    record(tmp_path,book,'A',37,output,task(38,dict(id=36,at=77)))
    assert len(automatic(tmp_path,book,'A',38,test=stripped))==1


def test_disputed_original_or_misattributed_relay_not_reused(tmp_path):
    book=dict(scope=SCOPE,cases=[])
    first=record(tmp_path,book,'B',48,[instruction('R0')],task(49))
    relay=automatic(tmp_path,book,'B',49)
    record(tmp_path,book,'B',49,relay,task(50))
    assert len(automatic(tmp_path,book,'B',50))==2
    book['cases'][0]['review']='changed'
    assert len(automatic(tmp_path,book,'B',50))==1
    book['cases'][0]['review']=relay[0]['exchange_lineage']['review']
    c.write(first/'dispute.json',dict(from_step=0,run='parent-48',reason='disputed'))
    assert len(automatic(tmp_path,book,'B',50))==1
