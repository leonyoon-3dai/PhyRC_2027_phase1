"""Current adaptive pair rechecks. All reviews are stubbed, including archive replay."""
import json
import os
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from . import bilateral, common as c, depth_recheck, single_support as ss


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.setattr(c, 'LANE', 'B')
    v = ss.Verifier(tmp_path, paired=True)
    prior = dict(at=0, effect='progress', left_state='enveloped', right_state='enveloped')
    p = dict(step=0, stage='wrists', closed=[[1],[1]], lane='B', history=[prior],
             multi_view_evidence=dict(left=True, right=True),
             memory=dict(restore_checked=True), actual={}, restore_from=dict(parent_id=35),
             retention=dict(both_opposite_motions=False))
    a = SimpleNamespace(approach=SimpleNamespace(verifier=v), folder=tmp_path,
                        history=p['history'], wrist_mode='adaptive')
    calls = []

    def review(folder, effort, prompt, schema, files, kind):
        assert effort == 'ultra' and kind == 'consult' and 'operator_update' not in prompt
        view = json.loads(prompt.split('SINGLE_WRIST_INPUT\n')[1])
        calls.append((view['now'],view['side'],[x['at'] for x in view['frames']]))
        return dict(verdict='unverified', settled_now=True, opposite='R1', reason='ambiguous lip')

    monkeypatch.setattr(c,'ask',review)

    def observe(i, pos, motion=(), opened=False):
        action = np.zeros((2,9))
        for j in motion:
            action[j,0] = .1
        obs = dict(previous_action=action, fingertip_origin_distance=[.04,.04],
                   gripper_close_command=[not opened, True],rgb=np.zeros((5,256,256,3), np.uint8))
        v.observe(i,obs,np.array([[x/1000,0.,0.] for x in pos]),'wrists')
        p['step'] = i

    return a,v,p,calls,observe


def _guided(at, start, j=1):
    target = [[0,0,0],[0,0,0]]
    target[j][0] = 1
    return dict(at=at, from_step=start,target_W_mm=target,actual_W_mm=target)


def test_restore_then_flicker_same_motion_class_and_longer_tail(rig):
    a,v,p,calls,observe = rig
    observe(0,[0,0])
    observe(1,[0,1],(1,))
    observe(2,[0,1])
    p['last_translation'] = _guided(2,0)
    bilateral.prepare(a,p,{})
    assert len(calls)==2
    p['multi_view_evidence']['left'] = False
    observe(3,[0,2],(1,))
    p['last_translation'] = _guided(3,2)
    bilateral.prepare(a,p,{})
    assert len(calls)==2
    p['multi_view_evidence']['left'] = True
    p['retention']['measured'] = dict(left=dict(since=4,opposite_mm=0))
    observe(4,[0,2])
    p['last_translation'] = _guided(4,2)
    old = v.boundaries
    bilateral.prepare(a,p,{})
    gate = p['bilateral_check']
    assert gate['recheck']['before']==2 and gate['recheck']['moved']==3
    assert {s for i,s,_ in calls if i==4}==set(ss.SIDES) and len(calls)==4
    assert not gate['independent_pair'] and not v.confirmed and old is v.boundaries
    assert not v.arm.origin and not c.lines(a.folder/'single-support.jsonl')
    assert c.lines(a.folder/'bilateral-check.jsonl')[-1]['recheck']==gate['recheck']
    observe(5,[0,2])
    p.pop('last_translation')
    bilateral.prepare(a,p,{})
    assert len(calls)==4 and not p['bilateral_check'].get('recheck')
    assert all(r['status']=='unchanged' and 'ambiguous' not in r['reason']
               for r in p['bilateral_check']['current'].values())


@pytest.mark.parametrize('bad', ['pending','slip','lost','grip','missing','gap','blocked','drift',
                                 'moving','acceleration','recoil','dual','other_dominant'])
def test_no_force_without_fresh_current_evidence(rig,bad):
    a,v,p,calls,observe = rig
    observe(0,[0,0])
    observe(1,[0,1],(1,))
    observe(2,[0,1])
    p['last_translation']=_guided(2,0)
    bilateral.prepare(a,p,{})
    p['last_translation']=_guided(4,2)
    observe(3,[0,1 if bad=='blocked' else 2],() if bad=='drift' else (0,1),
            opened=bad=='grip')
    final={'blocked':[0,1], 'acceleration':[0,4], 'other_dominant':[2,2], 'recoil':[0,1]}
    observe(4,final.get(bad,[0,2]),(1,) if bad=='moving' else ())
    if bad=='pending': p['memory']['restore_checked']=False
    if bad=='slip': p['history'][-1]['effect']='slipped'
    if bad=='lost': v.since['left']=3
    if bad=='missing': p['multi_view_evidence']['left']=False
    if bad=='gap': v.arm.ring[-2]=(3,None)
    if bad=='dual': p['last_translation']['target_W_mm'][0][0]=1
    bilateral.prepare(a,p,{})
    assert not p['bilateral_check'].get('recheck')
    assert not p['bilateral_check']['independent_pair'] and not v.confirmed
    assert not v.arm.origin


@pytest.mark.parametrize('mode',['independent','active_test'])
def test_frozen_modes_keep_prior_screening(rig,mode):
    a,v,p,calls,observe = rig
    a.wrist_mode=mode
    observe(0,[0,0])
    for t in (2,4):
        observe(t-1,[0,t],(1,))
        observe(t,[0,t])
        p['last_translation']=_guided(t,t-2)
        bilateral.prepare(a,p,{})
    assert len(calls)==2 and not p['bilateral_check'].get('recheck')


def test_one_current_approval_never_combined_with_a_past_partner(rig,monkeypatch):
    a,v,p,calls,observe = rig
    observe(0,[0,0])
    observe(1,[1,0],(0,))
    observe(2,[1,0])
    observe(3,[1,2],(1,))
    observe(4,[1,2])
    v.confirmed['right']=2
    old = c.ask
    def reader(*args):
        negative = old(*args)
        if calls[-1][1]=='right': return negative
        return dict(verdict='confirmed',side='left',supporting='R0',opposite='R1',
                    view_a='R0_head',view_b='R1_head',reason='retained',evidence_a='over',
                    evidence_b='under',actual_motion=True,settled_now=True,same_loop=True,
                    under_and_over_in_a=True,continuity=True,before=2,moved=3)
    monkeypatch.setattr(c,'ask',reader)
    bilateral.prepare(a,p,{})
    b=p['bilateral_check']
    assert b['current']['left']['status']=='verified_now' and not b['independent_pair']
    assert v.check(4,dict(bilateral_now=True,left_state='held',right_state='held'),p,[])
    assert not v.arm.origin and not v.confirmed


def test_b045_public_observations_route_current_pairs_only(rig):
    base=os.getenv('PHYRC_AB_ARCHIVE')
    if not base: pytest.skip('Optional local observation archive')
    import h5py
    a,v,p,calls,_=rig
    lane=Path(base)/'parallel'
    job=lane/'runs/000045'
    if not (job/'launch.json').is_file(): pytest.skip('Missing B045')
    name=json.loads((job/'launch.json').read_text())['run']
    packets={}
    for path in sorted((job/'operator').glob('*/*/prompt.txt')):
        row=json.loads(path.read_text().split('\nULTRA_OPERATOR_INPUT\n')[-1])
        packets.setdefault(row['step'],row)
    with h5py.File(lane/'B/output/rsi50'/name/'result/rgbd.hdf5','r') as f:
        pose=f['base_pose_world'][:95].astype(float)
        r=f['grasp_pose_base'][:95,:,:3].astype(float)
        xyz=pose[:,:,4:]
        jaws=pose[:,:,:3]+r+2*np.cross(xyz,pose[:,:,3:4]*r+np.cross(xyz,r))
        keys=('previous_action','gripper_close_command','fingertip_origin_distance','rgb')
        for i, pair in enumerate(jaws):
            v.observe(i,{k:f[k][i] for k in keys},pair,'wrists')
            if i not in packets: continue
            q=packets[i]
            if i==20: v.since['left']=18  # @17 left revoked @18
            if i==74: v.confirmed['right']=74  # single approved, never a pair
            a.history=q['history']
            bilateral.prepare(a,q,{})
            v.boundaries.append(i)
            result=q['bilateral_check']
            assert not result['independent_pair'] and v.arm.origin is None
            if i in (0,3,6,11,94): assert not result.get('recheck')
            if i in (17,81,89):
                proof=result['recheck']
                start,end={17:(6,10),81:(74,79),89:(81,84)}[i]
                assert (proof['before'],proof['moved'],proof['tool'])==(start,end,'R1')
                assert q['retention']['measured']['left']['opposite_mm']==0
                assert {s for t,s,photos in calls if t==i and {start,end,i}<=set(photos)}==set(ss.SIDES)
    assert not any(t in (0,3,6,11,94) for t,_,_ in calls)
    assert {t for t,_,_ in calls} >= {17,81,89}
