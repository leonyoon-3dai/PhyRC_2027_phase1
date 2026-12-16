"""Synthetic port and HDF5 exercise. No access to either simulator or model."""
import json
from types import SimpleNamespace

import numpy as np
import pytest

from participant.score_first import elbow_resume, exit_focus, wrist_stream as w, wrist_verify
from test_score_wrist_sim import FakeActor, harness  # noqa: F401


@pytest.mark.parametrize('variant', w.FOCUS)
def test_replay_then_fixed_sleeve_window(harness, monkeypatch, tmp_path, variant):
    saved = {}
    serve = w.serve
    def setup(port, private, stop, run, inputs, meta):
        m = 32
        meta.update(resume="wrist-advance-012345abcdef", prefix_steps=m,
                    capture="synthetic", receipt_sha256="0"*64, limit=m+400+2400)
        prefix = np.zeros((m, 2, 9), np.float32)
        prefix[0,1,0] = -.7
        prefix[1,0,0] = .7

        def intent(t):
            return dict(stage="retain" if t < 12 else "elbow", lead="left",
                        first_hand="testing" if t == 0 else "retained",
                        second_hand="testing" if t == 1 else "retained",
                        segments=[dict(action=prefix[t].tolist(), steps=1)])
        inputs.update(prefix=prefix, first_elbow=12,
                      recheck_choices={k:intent(k) for k in (0,1,2,12)})
        saved.update(inputs=inputs,meta=meta)
        return serve(port,private,stop,run,inputs,meta)
    monkeypatch.setattr(w, 'serve', setup)
    def cue(self, views):
        return {s:dict(views=[0,1]) for s in ('left','right')}
    monkeypatch.setattr(exit_focus.FocusDressing, '_cue', cue)
    completion, ev, _ = harness(variant=variant)
    # Blind synthetic reviews never obtain a first grasp. Only the new
    # exercises should close after the independently repeated stall checks.
    band = variant in ("band-left", "band-right", "lift-left", "lift-right")
    duration = 600 if band else 1200
    assert completion['steps'] == 32 + duration
    if band:
        reviews = [e['support_20hz']['time_review'] for e in ev
                   if 'time_review' in e.get('support_20hz', {})]
        assert len(reviews) == 1 and reviews[0]['reason'] == 'no_grip_after_search'
        assert reviews[0]['after_s'] == 30 and not reviews[0]['extended']
    assert ev[4]['phase']=='advance' and ev[4]['step']==0
    assert ev[4]['support_20hz']['resume']['remaining_s']==60
    assert ev[-1]['support_20hz']['resume']['remaining_s']==0
    assert sum(e['executed'] for e in ev if e.get('phase')=='advance')==duration
    qc=wrist_verify.verify_branch(tmp_path,**saved)
    assert qc['verified'] and qc['replay_steps']==qc['advance_at']==32
    path=tmp_path/'events/0032.json'
    event=json.loads(path.read_bytes())
    assert event["requested_service_tier"] == "standard"
    if variant in w.FREE:
        assert event["support_20hz"]["resume"]["target"] == variant.split("-")[1]
        assert event["decision"]["stage"] == "regrasp"
        assert event["decision"]["segments"][0]["action"] == [[0.]*8 + [-1.]]*2
        after = ev[5]["support_20hz"]
        assert after["free_sleeve"]["before_release"]["step"] == 32
        assert after["free_sleeve"]["after_release"]["step"] == ev[5]["absolute_step"]
        assert after["free_sleeve"]["closed"] == [False, False]
        assert after["free_sleeve"]["grasped"] == [False, False]
        assert not after.get("tests") and not after.get("elbow_allowed")
        assert not ev[-1]["support_20hz"]["free_sleeve"]["exit_confirmed"]
        # A different declared release keeps the original command hash.
        # Replay must still apply the controller's stage-specific guards.
        altered = json.loads(path.read_bytes())
        altered["decision"]["dressing"]["release"] = "R0"
        path.write_text(json.dumps(altered))
        with pytest.raises(ValueError, match="neckline transfer"):
            wrist_verify.verify_branch(tmp_path, **saved)
    if variant == "pair-left" or variant in w.FREE:
        for tier in ("priority", None):
            altered = dict(event, requested_service_tier=tier)
            if tier is None:
                del altered["requested_service_tier"]
            path.write_text(json.dumps(altered))
            with pytest.raises(ValueError, match="Expected standard request"):
                wrist_verify.verify_branch(tmp_path, **saved)
    event['support_20hz']['resume']['target']='wrong'
    path.write_text(json.dumps(event))
    with pytest.raises(ValueError, match='support evidence'):
        wrist_verify.verify_branch(tmp_path,**saved)


def test_no_handoff_from_history_alone():
    m=dict(prefix_steps=32, variant='exit-left', mode='advance', limit=2832)
    r=elbow_resume.ElbowResume(m,dict(prefix=np.zeros(32),first_elbow=12))
    p=SimpleNamespace(closed=True,tests=dict(left=1,right=1))
    state,_,stop=r.visit(p,dict(elbow_allowed=True),None,32)
    assert not stop and state['resume']['phase']=='recheck'
    assert r.visit(p,{},None,432)[2]=='rejected' and r.start is None


def test_divergence_does_not_consume_practice_clock(monkeypatch):
    m=dict(prefix_steps=32,variant='exit-right',mode='advance',limit=2832)
    i=dict(first_elbow=12,prefix=np.zeros(32),reference=lambda t:None)
    r=elbow_resume.ElbowResume(m,i)
    monkeypatch.setattr(w,'source_step',lambda *args:None)
    p=SimpleNamespace(closed=True,tests=dict(left=1,right=1))
    s,b,stop=r.visit(p,{},None,20)
    assert b is stop is None and r.until==420 and s['resume']['reason']=='grasp_diverged'
    cue=dict(side='right',evidence={'left':{},'right':{}})
    state=dict(dressing=dict(cuff_search=dict(exit_focus=cue),allowed=['sleeve']))
    assert r.visit(p,state,None,35)[0]['resume']['remaining_s']==60
    assert r.start==35 and r.until==1235 and r.replayed==20


@pytest.mark.parametrize('variant', w.PAIRED)
def test_two_camera_approach_precedes_sleeve_permission(variant):
    side = variant.split('-')[1]
    m = dict(prefix_steps=32, variant=variant, mode='advance', limit=2832)
    r = elbow_resume.ElbowResume(m, dict(prefix=np.zeros(32), first_elbow=12))
    p = SimpleNamespace(closed=True, tests=dict(left=1, right=1))
    cue = dict(side=side, evidence=None)
    state = dict(dressing=dict(cuff_search=dict(exit_focus=cue), allowed=['elbow']))
    assert r.visit(p, state, None, 32)[0]['resume']['phase'] == 'recheck'
    assert not hasattr(p, 'pair_until')
    cue['evidence'] = dict(left=dict(views=[1, 3]), right=dict(views=[2, 4]))
    p.closed = False
    assert r.visit(p, state, None, 40)[0]['resume']['phase'] == 'recheck'
    p.closed = True
    start, chunk, end = r.visit(p, state, None, 45)
    assert start['resume']['phase'] == 'advance' and chunk is end is None
    assert 'sleeve' not in start['dressing']['allowed']
    assert p.pair_until == 1245
    assert r.visit(p, state, None, p.pair_until)[2] == 'complete'


@pytest.mark.parametrize('fault', ['missing_proof', 'wrong_arm', 'stale', 'frozen', None])
def test_cooperative_handoff_uses_remaining_clock(fault):
    m = dict(prefix_steps=32, variant='pair-right', mode='advance', limit=2832)
    r = elbow_resume.ElbowResume(m, dict(prefix=np.zeros(32), first_elbow=12))
    p = SimpleNamespace(closed=True, tests=dict(left=1, right=1))
    cue = dict(side='right', evidence=dict(left={}, right={}))
    cuff = dict(exit_focus=cue)
    dressing = dict(cuff_search=cuff, allowed=['elbow'])
    state = dict(dressing=dressing)
    r.visit(p, state, None, 32)
    dressing['confirmed'] = {} if fault == 'missing_proof' else dict(right_exit=[{}, {}])
    cue['side'] = 'right' if fault == 'wrong_arm' else 'left'
    cuff['pair'] = dict(initial='right', focus='left', handoff_step=91 if fault == 'stale' else 92,
                        frozen=fault == 'frozen')
    result = r.visit(p, state, None, 92)[0]['resume']
    assert result['target'] == ('right' if fault else 'left')
    assert result['remaining_s'] == 57 and p.pair_until == 1232
    assert r.visit(p, state, None, 1232)[2] == 'complete'
