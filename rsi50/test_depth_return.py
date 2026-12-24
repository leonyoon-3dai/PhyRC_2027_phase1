from types import SimpleNamespace as N
from collections import deque
import numpy as np
import pytest
from . import depth_return as dr,upper_strategy as up,common as c,ab_operator

def setup_probe(path):
    rows=[(i,np.array([[0.,0.,0.],[i*.001,0.,0.]]),None) for i in range(6)]
    arm=N(ring=[(t,dict(closed=[True,True],release=[False,False],travel=[False,t in (1,2)])) for t in range(6)])
    ver=N(arm=arm,frames=rows,grip_change=None,boundaries=deque())
    events=[dict(side='left',at=t,depth=b) for t,b in ((0,True),(1,False),(5,True))]
    ev=N(held='right',rechecked=True,sides=dict(left='hidden',right='below'),events=events,grip=[True]*2)
    g=N(step=0,settled=False,n=4,hold=5,part=0,trial=False,following=None,freeze=None,changed_view=False,
        window=N(pausing=False),target=np.array([[0.,0.,0.],[.012,0.,0.]]))
    return N(stage='wrists',evidence=ev,release=False,confirmed=False,source={'id':45},folder=path,
             approach=N(verifier=ver,unresolved=set()),helper=None,history=[dict(at=0)],pending='',
             guided=g,moves=deque([np.zeros((2,9))]*4),status={'left':True,'right':True},
             bore=False,retained={'left':dict(start=5,travel=0),'right':dict(start=0,travel=5)})

def finish(a,why=None,bands=None):
    event='new opening or depth cue at left; check actual layers'
    return dr.finish_neutral(a,5,{'gripper_close_command':[True,True]},dict(right=True),
                             bands or dict(a.evidence.sides),event,event,why)

def test_reappearance_is_context_only(tmp_path):
    a=setup_probe(tmp_path)
    p=dict(retention=ab_operator.observations(a),step=5)
    dr.describe(a,p)
    assert p['retention']['interrupted_depth']['left']['peak_from_start_mm']==5
    assert not p['retention']['both_opposite_motions'] and not p['retention']['advanced_load']
    assert finish(a) and a.guided.settled and len(a.moves)==4 and not np.any(a.moves)
    assert c.lines(tmp_path/'wrist-settle.jsonl')==[dict(at=5,owner=0,side='left',until=9)]
    assert finish(a) and len(a.moves)==4 and len(c.lines(tmp_path/'wrist-settle.jsonl'))==1

def test_brake_never_issues_travel_or_extends_settle(tmp_path):
    a=setup_probe(tmp_path)
    a.guided.n=7
    a.moves.extend([np.ones((2,9))]*3)
    assert finish(a) and len(a.moves)==5 and not np.any(a.moves) and a.guided.neutral_review['until']==10

@pytest.mark.parametrize('change',['loss','fixed','restore','grip','switch','missing','released','claim','twotools','protected','frozen'])
def test_no_authority_to_hide_hazard(tmp_path,change):
    a=setup_probe(tmp_path)
    v=a.approach.verifier
    if change=='loss':a.evidence.held='lost'
    if change=='fixed':a.wrist_mode='independent'
    if change=='restore':a.evidence.rechecked=False
    if change=='grip':a.evidence.grip=[False,True]
    if change=='switch':v.grip_change=3
    if change=='missing':v.frames.pop(2)
    if change=='released':v.arm.ring[3][1]['release'][0]=True
    if change=='claim':a.confirmed=True
    if change=='twotools':a.guided.target[0,0]=1
    if change=='protected':a.approach.unresolved={'left'}
    if change=='frozen':a.guided.freeze={'at':4}
    assert not finish(a) and not a.guided.settled

def test_another_event_or_bands_stop(tmp_path):
    a=setup_probe(tmp_path)
    assert not finish(a,'jaw recoiled') and not finish(a,bands=dict(left='below',right='below'))
    assert not a.guided.settled
    a.evidence.events=a.evidence.events[1:]
    assert not finish(a)

def test_preserve_anchor(tmp_path):
    p=dict(step=24,lane='B',job=46,restore_from=dict(parent_id=45,parent_step=89),
           lessons=[dict(operator_update='left',left_first=[46,45,89])])
    d=dict(segments=[dict(robots=[[0]*9,[0]*8+[-1]])])
    assert up.exchange_order(d,p)
    p['bilateral_check']=dict(exchange=dict(repinch=dict(R0=dict(tested=None))),
        forearm_preview=dict(at=24,status='confirmed',R0_upper_linked=True))
    assert up.exchange_order(d,p)
    p['bilateral_check']['exchange']['repinch']['R0']['tested']=20
    assert not up.exchange_order(d,p)
    p['bilateral_check']['forearm_preview']['at']=23
    assert up.exchange_order(d,p)
    p['job']=47
    assert not up.exchange_order(d,p)
    p['job']=46
    p['bilateral_check']['upper_complete']=True
    assert not up.exchange_order(d,p)
    p['bilateral_check'].clear()
    p['stage']='sleeves'
    assert not up.exchange_order(d,p)


def test_manual_observation_never_continues_motion(tmp_path):
    a=setup_probe(tmp_path)
    a.guided=None
    a.approach.verifier.arm.origin=0
    a.approach.verifier.arm.upper=True
    event='new opening or depth cue at left; check actual layers'
    def eligible():
        return dr.manual_tail(a,5,{'gripper_close_command':[True,True]},dict(right=True),
                       dict(a.evidence.sides),event,event)
    a.moves[-1][1,7]=.02
    assert not eligible()
    for row in a.moves:row.fill(0)
    assert eligible() and len(a.moves)==4 and not np.any(a.moves)
    assert c.lines(tmp_path/'wrist-settle.jsonl')[-1]['manual']
    a.status['right']=False
    assert not eligible()
    a.status['right']=True
    a.evidence.grip[0]=False
    assert not eligible()
