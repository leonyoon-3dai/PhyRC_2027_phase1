from copy import deepcopy
import json

import pytest
from . import axis_audit as aa


def put(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    data=json.dumps(value).encode()
    path.write_bytes(data)
    return aa._sha(data)


def packet():
    return dict(lane='B',job=1,step=1633,actual=dict(wearer=dict(source='reset',
        tip_sections=dict(right=dict(at_tip20=dict(lips_minus_tip_W=[[2,-4,16],[3,-6,-9]]))),
        hand_surfaces=dict(right=dict(blue_tip=[-3,-10,2,[3,4]],blue_wrist=[-31,5,6,[3]],
            center=dict(above=[-4,21,[3,4],[]]),yellow_above=[-1,1,21,[4]])))))


@pytest.fixture
def archive(tmp_path):
    job=tmp_path/'000002'
    parent=tmp_path/'000001'
    slot=dict(at=1633,id=1,run='trial',frame='view',digest='saved')
    put(parent/'checkpoints.json',[slot])
    m=put(parent/'launch.json',dict(id=1,lane='B',run='trial'))
    c=put(parent/'commands.jsonl',dict(step=1633,save=True,frame='view'))
    d=put(parent/'decisions.jsonl',dict(at=1633,folder='0001633-abc',stage='wrists'))
    put(parent/'verified.json',dict(valid=True,closed_valid=True,run='trial',launch=m,commands=c,decisions=d))
    folder=parent/'operator/0001633-abc'
    r=put(folder/'fff/response.json',dict(stage='wrists'))
    put(folder/'accepted.json',dict(effort='ultra',sha=r,attempt='fff'))
    raw=b'operator'+aa.MARKER+json.dumps(packet()).encode()
    (folder/'fff/prompt.txt').write_bytes(raw)
    put(folder/'fff/receipt.json',dict(effort='ultra',status='verified',agent_spawns=0,prompt_sha256=aa._sha(raw)))
    return job,{'1@1633':slot},folder/'fff/prompt.txt'


def test_preserve_raw_live_and_deltas(tmp_path):
    p=packet()
    hand=dict(blue_tip=[-4,7,8,[2]],upper=[6,11,[2]])
    p.update(restore_comparison=dict(current=dict(right=hand),vs_parent=dict(right={
        'blue_tip':[0,-4,6],'view_change':['blue_tip']})))
    raw=deepcopy(p)
    aa.Audit(tmp_path,'B').annotate(p,{})
    assert all(p[k]==v for k,v in raw.items())
    a=p['axis_audit']
    assert a['live']['right']['blue_tip']==dict(right=-3,along=-10,normal=2,cameras=[3,4])
    assert a['live']['right']['lips_W'][1]['away']==-6
    assert a['restore']['current']['right']['upper']==dict(along=6,normal=11,cameras=[2])
    assert a['restore']['vs_parent']['right']['blue_tip']['normal']==6


def test_history_and_retry(archive):
    job,opts,_=archive
    audit=aa.Audit(job,'B')
    bad='Right blue descended from 2 to 10 mm below fingertip height while yellow remained 21 mm above.'
    history=[dict(key='1@1633',at_save=bad)]
    p=dict(checkpoint_outcomes=history,branch_review=dict(origin='1@1633'))
    audit.annotate(p,opts)
    assert '10 mm below' not in str(p) and history[0]['at_save']==bad
    assert p['axis_audit']['slots']['1@1633']['R']['BT']==[-3,-10,2,[3,4]]
    d=dict(selected_slot='1@1633',branch_reason=bad)
    assert 'normal=2' in audit.check(d,p,opts)
    audit.annotate(p,opts)
    assert p['axis_audit']['correction']['slot']=='1@1633'
    assert not audit.check(dict(d,branch_reason='Right blue 2 mm above tip.'),p,opts)
    assert not audit.check(dict(d,branch_reason='At 1@1638 right blue was 10 mm below tip.'),p,opts)
    assert not audit.check(dict(d,branch_reason='If right blue is 10 mm below inspect the fold.'),p,opts)


@pytest.mark.parametrize('bad',['digest','frame','run','lane','prompt','decision','unoffered'])
def test_invalid_evidence_and_no_neighbor_substitution(archive,bad):
    job,opts,path=archive
    if bad in ('digest','frame','run'):
        opts['1@1633'][bad]='altered'
    if bad=='prompt':
        path.write_bytes(path.read_bytes()+b' ')
    if bad=='decision':
        (job.parent/'000001/decisions.jsonl').write_bytes(b'{}')
    if bad=='unoffered':
        opts.clear()
    audit=aa.Audit(job,'A' if bad=='lane' else 'B')
    assert not audit.lookup('1@1633',opts)
    assert not audit.lookup('1@1634',opts)
    p={}
    assert not audit.check(dict(selected_slot='1@1633',branch_reason='Right blue 10 mm below tip.'),p,opts)
    if opts:
        assert p['axis_audit']['correction']['slot']=='1@1633'


def test_cache_and_review_api(archive,monkeypatch):
    job,opts,path=archive
    a=aa.Audit(job,'B')
    p=dict(catalog=[dict(key='1@1633')])
    aa.annotate_review(job,'B',p,opts)
    assert p['axis_audit']['slots']['1@1633']['R']['YA'][2]==21
    assert a.lookup('1@1633',opts)
    monkeypatch.setattr(aa,'_index',lambda *a:pytest.fail('duplicate read'))
    monkeypatch.setattr(aa,'_samples',lambda *a:pytest.fail('duplicate sample'))
    a.annotate(p,opts)
    assert a.lookup('1@1633',opts)


def test_side_not_assumed_when_unspecified(archive):
    job,opts,_=archive
    a=aa.Audit(job,'B')
    d=dict(selected_slot='1@1633',branch_reason='At 1@1633 blue was reported 10 mm below the tip with yellow 21 mm above.')
    assert not a.check(d,{},opts)
    readings=a.lookup('1@1633',opts)
    readings['left']=dict(blue_tip=dict(right=-1,along=-2,normal=4,cameras=[1,3]))
    assert a.check(d,{},opts)
    readings['left']['blue_tip']['normal']=-10
    assert not a.check(d,{},opts)


def test_explicit_misquoted_axis(archive):
    job,opts,_=archive
    a=aa.Audit(job,'B')
    d=dict(selected_slot='1@1633',branch_reason='Right blue_tip normal = -10 mm.')
    assert a.check(d,{},opts)
    assert not a.check(dict(d,branch_reason='Right blue_tip normal=+2 mm.'),{},opts)


def test_hypothesis_and_command_preserved(archive):
    job,opts,_=archive
    proposal='Guide the blue 10 mm below the tip.'
    fields={k:proposal for k in aa._PROSPECTIVE}
    p=dict(lessons=[dict(fields,observed='Blue was 10 mm below the tip.')])
    aa.Audit(job,'B').annotate(p,opts)
    assert all(p['lessons'][0][k]==v for k,v in fields.items())
    assert '10 mm below' not in p['lessons'][0]['observed']
