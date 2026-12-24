"""Transfer-v20 CPU fixtures. Use synthetic public observations and local model doubles."""
from types import SimpleNamespace
import json
import h5py
import numpy as np
import pytest
from . import actor,approach_a,arm_evidence as ae,bilateral as gate,ab_operator as op,common as c
from . import single_support as ss,restore_policy as rp
from .test_restore_policy import trial,sense,decision,MOVE,SEGMENTS


def obs(t,closed=(True,True),move=False,opened=False):
    action=np.zeros((2,9))
    if move:action[0,1]=.04
    if opened:action[0,8]=-1
    return dict(gripper_close_command=np.array(closed)[:,None],previous_action=action,
                fingertip_origin_distance=np.array([.06 if x else .09 for x in closed])[:,None],
                rgb=np.full((5,256,256,3),t,np.uint8))


def arm_claim(t,**changes):
    d=dict(at=t,stage='arms',load_test=True,arms_bearing=True,arm_response='held under slack',
          center_target='unknown',left_state='held',right_state='held',left='left retained',right='right retained',
          effect='progress',settled_both=True,bilateral_now=True,request_review=False,save=True,segments=[],
          close_run=False,selected_slot='none',goal_delta='retained')
    return dict(d,**changes)


@pytest.fixture
def environment(tmp_path,monkeypatch):
    monkeypatch.setattr(c,'LANE','B')
    v=ss.Verifier(tmp_path,paired=True)
    log=[]
    side=dict(view_a='R0_head',view_b='R1_head',evidence_a='under and over',
              evidence_b='continuous loop',past_fist=True,continuous_wrap=True,arm_retains=True)
    ret=dict(left=dict(side),right=dict(side),before=0,moved=1,tool='R0',event='unload',
             slack='panel falls loose',unloaded=True,settled=True,remaining_secure=True,open_clear=True,
             panel='unknown',panel_evidence='',distinct_cuffs=False,cuff_evidence='',
             neck_and_shoulders=False,neck_evidence='',reason='both visibly retain')
    def ask(dst,effort,prompt,schema,images,kind):
        assert len(images)>=3 and kind=='consult' and 'SECRET' not in prompt
        assert effort=='ultra'
        c.jsonschema.validate(ret,schema)
        log.append(prompt)
        out=dst/'local'
        out.mkdir()
        (out/'prompt.txt').write_text(prompt)
        c.write(out/'response.json',ret)
        c.write(dst/'accepted.json',dict(attempt='local',sha=c.sha(out/'response.json'),effort='ultra'))
        c.write(out/'receipt.json',dict(model=c.astra.MODEL,agent_spawns=0,effort='ultra',
                 status='verified',prompt_sha256=c.sha(out/'prompt.txt')))
        return json.loads(json.dumps(ret))
    monkeypatch.setattr(c,'ask',ask)
    frames={}
    def sample(t,mm,**kwargs):
        o=obs(t,**kwargs)
        o['jaws']=np.array([[0,mm/1000,0],[0,0,0]])
        frames[t]=o
        v.observe(t,o,o['jaws'],'wrists')
    monkeypatch.setattr(actor,'frames',lambda f,t:frames[t])
    monkeypatch.setattr(actor,'jaws',lambda o:o['jaws'])
    return v,ret,log,sample,frames


def test_load_release_retest_and_center(environment):
    v,ret,log,sample,frames=environment
    sample(0,0);sample(1,2,move=True);sample(2,2)
    q=dict(history=['SECRET'])
    assert v.check(2,arm_claim(2),q,[]) and not log
    v.arm.origin=0
    assert not v.check(2,arm_claim(2),q,[]) and len(log)==1
    assert v.arm.transferred and v.confirmed==dict(left=2,right=2) and not v.tools
    opened=(False,True)
    sample(3,2,closed=opened,opened=True);sample(4,2,closed=opened)
    ret.update(before=2,moved=3,event='release')
    assert v.check(4,arm_claim(4,arms_bearing=False),q,[])
    assert not v.check(4,arm_claim(4,stage='grasp'),q,[])
    assert v.check(4,arm_claim(4,stage='sleeves'),q,[])
    assert len(log)==2
    sample(5,2,closed=opened)
    ret.update(panel='linked',panel_evidence='central blue follows')
    assert not v.check(5,arm_claim(5,stage='sleeves'),q,[])
    assert v.check(5,arm_claim(5,stage='head'),q,[])
    sample(6,2,closed=opened)
    ret.update(distinct_cuffs=True,cuff_evidence='hands visible through own cuffs')
    assert not v.check(6,arm_claim(6,stage='head'),q,[])
    assert v.check(6,arm_claim(6,stage='finish'),q,[])


@pytest.mark.parametrize('bad',['drift','one_view','snag','slack','settling','lost','hand','release','late','missing_pad'])
def test_no_self_certification(environment,bad):
    v,r,log,sample,frames=environment
    sample(0,0);sample(1,2,move=bad!='drift');sample(2,2)
    v.arm.origin=0
    if bad=='one_view':r['left']['view_b']=r['left']['view_a']
    if bad=='snag':r['right']['continuous_wrap']=False
    if bad=='slack':r.update(slack=' ')
    if bad=='settling':r.update(settled=False)
    if bad=='lost':r.update(remaining_secure=False)
    if bad=='hand':r['left']['past_fist']=False
    if bad=='release':r.update(event='release')
    if bad=='late':r.update(moved=2)
    if bad=='missing_pad':v.arm.ring.popleft()
    assert v.check(2,arm_claim(2),{},[])
    assert not v.confirmed and not c.lines(v.folder/'single-support.jsonl')


def test_open_restore_receipt_then_independent_new_check(environment,tmp_path,monkeypatch):
    v,r,log,sample,frames=environment
    a=SimpleNamespace(approach=SimpleNamespace(verifier=v),folder=tmp_path,history=[])
    restore=trial(tmp_path,monkeypatch)
    c.write(tmp_path/'launch.json',dict(revision='transfer-v20',source=dict(stage='wrists')))
    opened=(False,True)
    r['event']='withdraw'
    sample(0,0,closed=opened)
    def take(t,mm):
        q=dict(step=t,closed=[[0],[1]],memory=dict(restore_checked=False),restore_from=dict(stage='wrists'),
               history=[],lane='B',stage='wrists',actual=dict(finger_origin_spacing=[90,60]))
        restore.observe(t,sense(mm),q)
        gate.prepare(a,q,restore.schema(c.fields()))
        return q
    d0=decision(0)
    q=take(0,0)
    assert not rp.error(d0,q['restore_test'])
    restore.record(0,d0,'check',SEGMENTS)
    restore.executed(MOVE)
    sample(1,3,closed=opened,move=True);sample(2,3,closed=opened)
    q=take(2,3)
    ds=dict(decision(2,'comparable','worked','original'),restore_grips='arms_retained',
            right_state='unknown',left_state='enveloped')
    assert q['restore_test']['fresh_forearms'] and not rp.error(ds,q['restore_test'])
    assert rp.error(dict(ds,bilateral_now=True),q['restore_test'])
    assert rp.error(dict(ds,restore_grips='both_follow'),q['restore_test'])
    assert rp.error(ds,dict(q['restore_test'],fresh_forearms=False))
    assert not v.check(2,ds,q,[]) and not v.confirmed
    restore.record(2,ds,'check',SEGMENTS)
    rp.validate(tmp_path,[d0,ds],[dict(action=MOVE.tolist())])
    sample(3,3,closed=opened)
    q.update(step=3,memory=dict(restore_checked=True),retention=dict(both_opposite_motions=False,advanced_load=False))
    restore.observe(3,sense(3),q)
    gate.prepare(a,q,c.fields())
    d=arm_claim(3)
    assert not gate.check(d,q) and not op.check(d,q,{}) and not v.check(3,d,q,[])
    assert len(log)==2
    trace=tmp_path/'trace.hdf5'
    with h5py.File(trace,'w'):pass
    decisions=[dict(d0,right_state='unknown',left_state='unknown'),ds,d]
    assert approach_a.validate_support(tmp_path,trace,decisions)==2
    frames[1]['previous_action'].fill(0)
    with pytest.raises(ValueError,match='support audit'):approach_a.validate_support(tmp_path,trace,decisions)


def test_array_motion():
    actual=np.array([[1.,1.,0],[1.,0.,1]])
    target=np.array([[0.,0,0],[1.,0,1.]])
    assert gate._motion(dict(last_translation=dict(actual_W_mm=actual,target_W_mm=target)))==(1,)
    assert gate._motion(dict(executed_motion=dict(actual=dict(jaws_W_mm=actual))))==(0,1)


def test_grip_sequence_isolation():
    p=dict(closed=[[0],[1]],bilateral_check=dict(arm_only=True,arm_retest=True))
    def step(g):
        return dict(steps=3,robots=[[0]*8+[g],[0]*9])
    assert gate.check(arm_claim(5,stage='grasp',arms_bearing=False),p)
    assert gate.check(arm_claim(5,segments=[step(1),step(-1)]),p)
    assert gate.check(arm_claim(5,segments=[step(1)],save=False),p)
    assert not gate.check(arm_claim(5,segments=[step(1)]),p)
