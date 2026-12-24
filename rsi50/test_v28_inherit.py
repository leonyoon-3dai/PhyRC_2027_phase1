"""Handoff, geometry and isolation tests. All writes go to pytest tmp_path."""
import os
from pathlib import Path
import pytest

from . import common as c, cross_origin as cross, hitl_lineage as h, upper_origins as u
from . import strategy_director as director
from .test_hitl_lineage import instruction, task, automatic, record, SCOPE


def assignment():
    return dict(instruction('R1'),retain_wrap=True,upper_mission=u.MISSION)


def foreign():
    return dict(id=36,at=83,lane='A',parent_lane='A',root=cross.ROOT,
                origin_label=cross.A036_LABEL,run=cross.A036,digest='opaque')


def test_one_time_transfer_preserves_intent_for_local_branch_and_reset(tmp_path,monkeypatch):
    source=foreign()
    book=dict(scope=SCOPE,cases=[])
    local=dict(id=50,at=24)
    root=record(tmp_path,book,'B',50,[assignment()],task(51,local),src=source)
    def verified(job,m):
        assert job==root and m['id']==50 and m['source']==source
        return tmp_path/'source-A'
    monkeypatch.setattr(cross,'parent',verified)
    branch=automatic(tmp_path,book,'B',51,local)
    assert branch[0]['exchange_lineage']['origin']==50
    record(tmp_path,book,'B',51,branch,task(52),src=local)
    reset=automatic(tmp_path,book,'B',52)
    for x in (branch[0],reset[0]):
        assert x['upper_mission']==u.MISSION and x['retain_wrap'] and x['rear_entry']
        assert x['exchange_goal']=='R1' and not {'support','arms_bearing','open_now','lower_free'} & x.keys()
        assert cross.A036 not in str(x) and 'parent_wrap_observed' not in x
    assert not automatic(tmp_path,book,'B',52,test=task(52,mode='independent'),lessons=[])


def test_unverified_foreign_and_alias_not_relayed(tmp_path):
    book=dict(scope=SCOPE,cases=[])
    record(tmp_path,book,'B',50,[assignment()],task(51),src=foreign())
    assert len(automatic(tmp_path,book,'B',51))==1
    record(tmp_path,book,'B',51,[assignment()],task(52),src=foreign())
    assert len(automatic(tmp_path,book,'B',52))==1


def test_frozen_and_adaptive_handoff_are_distinct(tmp_path,monkeypatch):
    root=tmp_path/'000037'
    root.mkdir()
    previous=dict(id=37,lane='A',revision=director.nemesis.VERSION,lessons=[assignment()],
                  policy={'upper_hem.py':'x'},test={'mode':'adaptive'},series=director.SERIES)
    c.write(root/'launch.json',previous)
    c.write(root/'closed.json',{'release':True})
    probes=[]
    def watch(job):
        probes.append(job)
        raise ValueError('stop before handoff')
    monkeypatch.setattr(director.nemesis,'protect',watch)
    monkeypatch.setattr(c,'LANE','A')
    for mode in ('active_test','independent','adaptive'):
        proposal=dict(test=dict(mode=mode))
        assert director.bootstrap(tmp_path/'000038',root,proposal)==proposal
    assert probes==[root]
    c.write(root/'launch.json',dict(previous,policy={'upper_origins.py':'x'}))
    director.bootstrap(tmp_path/'000038',root,proposal)
    assert probes==[root]


def test_changed_mechanism_and_alternatives_remain_eligible():
    readings=dict(upper_origins=dict(both_inside=['36@83'],inside_candidates=['36@83','35@224'],
        low_or_outside=['40@40'],adverse={'40@40':'Lower R0 by 12 mm'}))
    review=dict(gain={'slot':'35@224'},passage_change=dict(first_intervention='Lower R0 by 5 mm'))
    answer=dict(selected_slot='40@40',origin_review=review)
    assert 'both_inside' in u.check(answer,readings)
    review['alternatives']=[dict(slot='36@83')]
    assert 'changed physical' in u.check(answer,readings)
    review['passage_change']['first_intervention']='Deliver the free fold onto the forearm before release.'
    assert not u.check(answer,readings)
    assert not u.check(dict(answer,research={'next_mode':'active_test'}),readings)


def test_closed_inner_jaw_with_low_yellow_never_counts_as_upper():
    q={'side':'left','inward_mm':10,'normal_mm':15,'yellow':{'normal_mm':-2,'inward_mm':5}}
    p=dict(step=20,closed=[[1],[0]],upper_hem=dict(at=20,R0=q,R1=dict(q,side='right')))
    assert [v[0] for v in u.geometry(p)]==['low','open']
    q['yellow']=None
    assert u.geometry(p)[0][0]=='upper_trim_unknown'
    p['step']=21
    assert not u.geometry(p)


def test_real_owner_only_terminal_geometry_and_origin(tmp_path):
    path=os.getenv('PHYRC_AB_ARCHIVE')
    if not path:pytest.skip('Optional archive')
    home=Path(path)
    a=home/'runs/000036'
    b=home/'parallel/runs/000048'
    s=c.read(a/'checkpoints.json')[-1]
    assert s['at']==83
    src=dict(s,lane='A',parent_lane='A',origin_label=cross.A036_LABEL)
    job=home/'parallel/runs/000050'
    observed=h.parent_wrap_observed(job,'B',src)
    assert observed['slot']==cross.A036_LABEL and observed['right']['lane']=='A'
    assert not h.parent_wrap_observed(job,'B',dict(src,digest='invalid'))
    m=dict(c.read(b/'launch.json'),id=50,source=src,lessons=[assignment()])
    local=c.read(b/'checkpoints.json')[-1]
    opts={'36@83':src,'48@74':local}
    data={}
    u.attach(home,m,opts,data)
    view=data['upper_origins']
    assert [r[0] for r in view['parent_only_geometry']]==['inside_upper','inside_upper']
    assert '48@74' in view['low_or_outside'] and not view['inside_candidates']
    assert set(view['examples'])=={'48@74'}
    info={}
    u.attach(home,dict(c.read(a/'launch.json'),lessons=[assignment()]),{'36@83':s},info)
    assert info['upper_origins']['both_inside']==['36@83']
