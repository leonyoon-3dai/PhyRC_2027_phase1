"""Offline limits for the Ultra review, independent of model access."""
from copy import deepcopy
import json

import pytest

from . import common as c, prompt_fit as fit, review


def test_exact_utf8_limit_and_stable_corrections():
    rules='규칙\n'
    data={'note':'실제 관측 🟡'}
    data['note']+='x'*(fit.LIMIT-fit.RESERVE-len((rules+c.compact(data)).encode()))
    message=fit.render(rules,data)
    assert message()==rules+c.compact(data)
    assert len(message('a'*fit.RESERVE).encode())==fit.LIMIT
    for correction in (' Correction: Keep the original test. ','다'*5000,'🟡'*4097):
        text=message(correction)
        assert len(text.encode())<=fit.LIMIT and text.endswith(c.compact(data))
    assert message()==rules+c.compact(data)


def test_image_limit_keeps_restore_boundaries_and_corrections(tmp_path,monkeypatch):
    for i in range(25):
        (tmp_path/f'parent-{i}.png').touch()
    c.write(tmp_path/'chapters.json',[[0,'wrists']])
    c.write(tmp_path/'probe.json',dict(at=5,observed_at=7))
    c.add(tmp_path/'restore-tests.jsonl',dict(at=10))
    c.add(tmp_path/'restore-comparison.jsonl',dict(vs_parent={}))
    d=dict(stage='wrists',check='test',effect='initial',observed='visible',
           intent='observe',change='',left='unknown',right='unknown',restore_check='')
    decisions=[dict(d,at=i) for i in (0,3,30)]
    launch=dict(id=51,source=dict(id=50,at=36),lessons=[])
    end=dict(step=30,start=1,end=2,wait=0)
    seen=[]
    def fake_review(folder,effort,prompt,schema,images,kind):
        assert len(images)==16 and len(prompt.encode())<=fit.LIMIT
        assert images[0].name=='parent-0.png' and images[6].name=='parent-24.png'
        assert [i.name for i in images[7:]]==[f'check-{i}.png' for i in (0,1,3,5,7,10,20,27,30)]
        seen.append(prompt)
        return dict(selected_slot='unlisted' if len(seen)==1 else 'reset')
    from contextlib import nullcontext
    monkeypatch.setattr(review.h5py,'File',lambda *a:nullcontext({'rgb':range(31)}))
    monkeypatch.setattr(review,'photo',lambda path,img:path)
    monkeypatch.setattr(review,'ask',fake_review)
    monkeypatch.setattr(review,'peer_state',lambda:None)
    review.assess(tmp_path,tmp_path,launch,end,[],decisions,{})
    assert len(seen)==2 and 'Use a listed key' in seen[-1]


@pytest.mark.parametrize('mode',['adaptive','active_test','independent'])
def test_b051_size_and_branch_evidence(mode):
    test=dict(mode=mode,parent_run='prior',slot='50@36',prediction='under load',disproof='recoil')
    active=dict(lane='B',run=51,live_suggestion='40@781',live_next_path='adapt',
        current_image_steps=[0,1,11,15,81,93,94,95,107,110,117,119,120],saved_images=3,
        earlier_lessons=[dict(operator_update='retain both grips')],probe=dict(observed_at=11),
        independent_support_ledger=[[78,'right','confirmed'],[107,'right','revoked']],
        failed_origins={'40@781':dict(test='counterexample')},
        research=dict(preregistered=test,origin='50@36',baseline=dict(test='anchored')),
        axis_audit=dict(slots={'40@781':[2,5]}),catalog=[dict(key='40@781',intent='test')])
    rows=[dict(ref=f'A{i:06d}',prediction='회전'*480) for i in range(16)]
    rows.append(dict(ref='B000040',prediction='relevant origin'))
    packet=dict(active,other='',candidate_review=dict(prior_predictions=rows,restore_diagnostics=dict(match='same_slot')))
    packet['other']='x'*(266241-len(('rules'+c.compact(packet)).encode()))
    saved=deepcopy(packet)
    message=fit.render('rules',packet)
    parsed=json.loads(message()[5:])
    assert packet==saved and len(('rules'+c.compact(packet)).encode())==266241
    assert len(message('x'*5000).encode())<=fit.LIMIT
    for key,value in active.items():
        assert parsed[key]==value
    prior=parsed['candidate_review']
    assert 0<len(prior['prior_predictions'])<len(rows)
    assert prior['prior_predictions'][-1]==rows[-1]
    assert prior['restore_diagnostics']==packet['candidate_review']['restore_diagnostics']


def test_extreme_growth_does_not_split_records_or_authorize_a_path():
    active=dict(mode='active_test',target='forearms',prediction='blue reaches stripe',slot='1@4')
    large='쌓인 기록'*70000
    packet=dict(run=17,lane='A',research=dict(preregistered=active,baseline=large),
        live_suggestion='2@87',catalog=[dict(key='2@87',intent='fresh'),dict(key='1@4')],
        failed_origins={'2@87':dict(test='wrong direction'),'3@7':large},
        origin_history=dict(passage=dict(earlier=large,current='protected')),
        history=[dict(at=1),dict(at=2),dict(at=3),dict(at=4)],
        independent_support_ledger=[[2,'left','unverified']])
    message=fit.render('rules',packet)
    assert len(message('x'*5000).encode())<=fit.LIMIT
    parsed=json.loads(message()[5:])
    assert parsed['research']['preregistered']==active
    assert parsed['origin_history']['passage']['current']=='protected'
    assert parsed['catalog']==packet['catalog']
    assert parsed['failed_origins']['2@87']==packet['failed_origins']['2@87']
    assert parsed['independent_support_ledger']==packet['independent_support_ledger']


def _launch(mode='adaptive'):
    return dict(series=review.SERIES,lane='A',policy={'post_wrap.py':'sealed'},test=dict(mode=mode))


def _event(tick,phase):
    center=dict(camera=2,delta=[2,-3],since=[5,-9],conflict=False)
    arm=dict(requested=[0,5,-4,6,0],jaw=[0,3,-3,4,0],gap_change=[0,2,1],
             arm_change=[3,1,None,0],arm_since=[5,1,3,2])
    return dict(at=tick,previous_at=tick-1,since=0,phase=phase,active=True,
        center=dict(upper=center,lower=dict(center,conflict=True)),left=arm,right=arm,
        advice='suggested command is not an observation')


def test_elbow_requires_real_adaptive_post_wrap_log(tmp_path):
    path=tmp_path/'elbow-transfer.jsonl'
    assert review._elbow_summary(tmp_path,_launch()) is None
    path.touch()
    assert review._elbow_summary(tmp_path,_launch()) is None
    c.add(path,_event(0,'follow_slope'))
    for mode in ('independent','active_test'):
        assert review._elbow_summary(tmp_path,_launch(mode)) is None
    assert review._elbow_summary(tmp_path,dict(_launch(),policy={})) is None


def test_elbow_summary_retains_delivery_and_endpoints(tmp_path):
    steps=['ease_height']*5+['follow_slope']*9+['correct_motion']+['settle']*4
    for i,phase in enumerate(steps):
        e=_event(i,phase)
        if i==14:e['motion_shortfall']=['right']
        c.add(tmp_path/'elbow-transfer.jsonl',e)
    report=review._elbow_summary(tmp_path,_launch())
    assert report['phase_bounds']==dict(ease_height=[0,4],follow_slope=[5,13],
                                        correct_motion=[14,14],settle=[15,18])
    rows=report['rows']
    assert len(rows)<=8
    assert {0,4,5,13,14,15,18}.issubset({r['at'] for r in rows})
    row=next(r for r in rows if r['at']==14)
    assert row['motion_shortfall']==['right'] and 'advice' not in row
    assert row['center']['lower']['conflict']
    assert row['center']['upper']['delta']==[2,-3]
    assert row['center']['lower']['since']==[5,-9]
    assert row['left']['gap_change']==[0,2,1] and row['right']['arm_change'][2] is None
