from pathlib import Path
import json
import numpy as np
import pytest
from . import guided_motion as gm,continuity as co
from .test_guided_motion import setup
from .test_gap_evidence import _slice


def _context():
    o,data,d=setup()
    sections={'left':_slice()}
    data['wearer'].update(tip_sections=sections,tips_right_left_W=[[180,0,0],[-180,0,0]],
                          wrists_right_left_W=[[180,-65,0],[-180,-65,0]])
    p=dict(stage='enter',actual=data,progress_watch=dict(focus='left'),
           memory=dict(near_cloth=[True,True]),restore_test=dict(verified=True))
    d['jaw_goal_W_mm']=[0,-24,0,0,-24,0,12,4,4]
    return p,o,d,sections

def _begin(tmp_path):
    p,o,d,s=_context()
    hand=co.offer(p,s)
    assert hand=='left'
    resolved,stroke=gm.translate(d,p['actual'],o,hand)
    assert [s['steps'] for s in resolved['segments']]==[12,4]
    position=np.zeros((2,3))
    stroke.start(tmp_path,0,position,s)
    return stroke,o,position,dict(at=0,**d)

def _run(tmp_path,hide=None):
    stroke,o,position,decision=_begin(tmp_path)
    cmds=[]
    for i in range(16):
        gap=None if i==hide else 75
        if i:assert not stroke.assess(i,o,position,{'left':_slice(gap,position[0,1]*1000)},[True,True])
        a=stroke.command(i,o,position)
        cmds.append(dict(action=a.tolist()))
        if i==hide or i>=12:assert not a.any()
        else:assert np.isclose(a[0,1]*30.8,-2)
        position+=np.column_stack((a[:,:2]*.0308,a[:,3]*.077))
    why=stroke.assess(16,o,position,{'left':_slice(75,-24)},[True,True])
    row=stroke.finish(16,position,why)
    assert row['continued'] and why=='target interval complete'
    assert np.isclose(position[0,1],-.024 if hide is None else -.022)
    gm.validate(tmp_path,[decision],cmds)
    return decision,cmds

def test_approved_trial_continues_and_is_checked(tmp_path):
    decision,cmds=_run(tmp_path)
    log=tmp_path/'continuity.jsonl'
    rows=[json.loads(r) for r in log.read_text().splitlines()]
    assert rows[4]['evidence']['progress']['lower_mm']==8
    rows[5]['continued']=False
    log.write_text(''.join(json.dumps(r)+'\n' for r in rows))
    with pytest.raises(ValueError):gm.validate(tmp_path,[decision],cmds)

@pytest.mark.parametrize('hide',[1,4,6])
def test_recheck_uses_existing_authority_no_catchup(tmp_path,hide):
    decision,cmds=_run(tmp_path,hide)
    cmds[hide]['action'][0][1]=.1
    with pytest.raises(ValueError):gm.validate(tmp_path,[decision],cmds)

@pytest.mark.parametrize('block',[dict(restore_test=dict(verified=False)),
    dict(unresolved_opening=['left']),dict(recheck_near_clearance=['right']),
    dict(memory=dict(near_cloth=[False,True])),dict(progress_watch=dict(branch_review=True))])
def test_no_continuation_while_disputed(block):
    p,o,d,s=_context()
    p.update(block)
    assert co.offer(p,s) is None
    with pytest.raises(ValueError):gm.translate(d,p['actual'],o,None)

@pytest.mark.parametrize('bad',[0,2.4,12,15])
def test_internal_check_is_strictly_within_travel(bad):
    p,o,d,s=_context()
    d['jaw_goal_W_mm'][-1]=bad
    with pytest.raises(ValueError):gm.translate(d,p['actual'],o,'left')

@pytest.mark.parametrize('change',['stall','reverse','narrow','cross','grip','protect','close'])
def test_evidence_stops_before_more_travel(tmp_path,change):
    stroke,o,pos,d=_begin(tmp_path)
    sec=_slice(75,-8)
    pos[:,1]=-.008
    if change=='stall':sec=_slice()
    if change=='reverse':sec=_slice(75,10)
    if change=='narrow':sec=_slice(33,-8)
    if change=='cross':sec=_slice(75,-160)
    if change=='protect':sec=_slice(None,-8)
    if change=='close':sec=_slice(-2,-8)
    assert stroke.assess(4,o,pos,{'left':sec},[True,change!='grip'],change=='protect')

def test_visibility_recheck_terminates_on_unchanged_evidence(tmp_path):
    s,o,j,d=_begin(tmp_path)
    assert not s.assess(1,o,j,dict(left=_slice(None)),[True,True])
    assert not s.command(1,o,j).any()
    assert 'unchanged' in s.assess(2,o,j,dict(left=_slice(None)),[True,True])

def test_v13_no_local_observation_log(tmp_path):
    o,data,d=setup()
    _,s=gm.translate(d,data,o)
    j=np.zeros((2,3))
    s.start(tmp_path,0,j,{})
    cmds=[dict(action=s.command(0,o,j).tolist())]
    s.finish(1,j,'external alert')
    (tmp_path/'continuity.jsonl').unlink()
    gm.validate(tmp_path,[dict(d,at=0)],cmds,legacy=True)
    with pytest.raises(ValueError):gm.validate(tmp_path,[dict(d,at=0)],cmds)


def test_duration_pairs_preceding_wait_and_excludes_settling(tmp_path):
    from .nemesis_evidence import durations,_events
    zero=np.zeros((2,9))
    motion=zero.copy()
    motion[0,1]=.1
    commands=[dict(step=i,action=a.tolist()) for i,a in enumerate([motion,motion,zero])]
    calls=[dict(at=0,stage='align',elapsed=57.5,jaw_goal_W_mm=[0,-8,0,0,-8,0,5,3,2]),
           dict(at=3,elapsed=90,stage='align',close_run=True)]
    out=_events(tmp_path,commands,calls,None,{})
    assert out[0]['planned_steps']==8 and out[0]['cloth_check_tick']==2
    assert durations(out)=={'align':[1,3,2,57.5,1]}
