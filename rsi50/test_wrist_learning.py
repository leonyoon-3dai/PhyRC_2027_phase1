"""Transfer learning without authority over support, actuation, or cross-lane saves."""
from types import SimpleNamespace
import pytest

from . import common as c, wrist_learning as w, wrist_cases, ab_operator, strategy_director as sd
from . import nemesis, review, test_strategy_director as fixtures

def test_live_reference_is_separate_and_never_displaces_evidence(tmp_path, monkeypatch):
    ref = tmp_path/'historical.png'
    ref.write_bytes(b'fixture')
    monkeypatch.setattr(wrist_cases,'references',lambda q:[('archive',ref)])
    actor=SimpleNamespace(experience=dict(book={}),wrist_mode='adaptive')
    views=[tmp_path/'latest.png']
    packet=dict(lane='A',stage='wrists',single_support=dict(confirmed=dict(left=4)))
    base=c.fields(stage=c.TEXT)
    schema,images=ab_operator.wrist_context(actor,packet,base,views)
    assert images==[ref,*views] and len(views)==1
    assert set(schema['required'])=={'stage','seat_evidence','opposite_transfer'}
    assert 'historical' in packet['wrist_comparison'] and packet['historical_sha256']==c.sha(ref)
    assert packet['single_support']==dict(confirmed=dict(left=4))
    assert ab_operator.check(dict(seat_evidence=' ',opposite_transfer='test'),packet,[]) is not None
    assert ab_operator.wrist_context(actor,dict(stage='wrists'),base,views)[1]==views
    del actor._wrist_archive_seen
    assert ab_operator.wrist_context(actor,dict(stage='wrists'),base,views*16)[1]==views*16
    for mode,stage in [('independent','wrists'),('adaptive','carry'),('adaptive','sleeves')]:
        actor.wrist_mode=mode
        packet=dict(stage=stage)
        assert ab_operator.wrist_context(actor,packet,base,views)==(base,views)
        assert packet==dict(stage=stage)

def test_accepted_prompt_and_previous_action_pairing(tmp_path):
    seq=[]
    for i in (0,20):
        d=dict(at=i,folder=str(i),stage='wrists',seat_evidence='upper has two candidates',
               opposite_transfer='hidden',physical_test=f'test {i}',effect='uncertain')
        row=dict(depth_mm=5,normal_mm=20,cameras=[2],central=True,overlap=[])
        q=dict(step=i,wrist_transition=dict(at=i,source='forearm',
               right=dict(upper=[row,row],lower=[],skew_mm=None)))
        folder=tmp_path/'operator'/d['folder']
        fixtures.accepted(folder,d)
        path=folder/'mock'
        (path/'prompt.txt').write_text('test'+ab_operator.MARKER+c.compact(q))
        c.write(path/'receipt.json',dict(prompt_sha256=c.sha(path/'prompt.txt')))
        seq.append(d)
    report=w.report(tmp_path,seq)
    one,two=c.read(tmp_path/'wrist-transfer.json')
    assert report['sample']==[one,two]
    assert one['test'] is None and two['before']==0 and two['test']=='test 0'
    assert len(two['right']['upper'])==2 and two['right']['skew'] is None
    assert len(c.compact(w.excerpt([two]*200)).encode())<7100
    (path/'prompt.txt').write_text('edited')
    with pytest.raises(ValueError,match='Unverified'):
        w.report(tmp_path,seq)

def test_findings_require_matching_review_and_telemetry(tmp_path):
    item = dict.fromkeys(w.FINDING['required'],'evidence')
    item.update(disposition='contrary')
    report=dict(wrist_finding=item)
    c.jsonschema.validate(item,w.FINDING)
    case=dict(kind='candidate',events=[{}],run='run',review='accepted',slot='match')
    launch=dict(source={'id':5})
    trace=tmp_path/'wrist-transfer.json'
    c.write(trace,[dict(at=5)])
    c.write(tmp_path/'nemesis.json',dict(transfer_sha=c.sha(trace),run='run',review='accepted'))
    c.write(tmp_path/'closed.json',dict(nemesis=c.sha(tmp_path/'nemesis.json')))
    for mod,probe in [({'kind':'restore_only'},{}),({'slot':None},{}),({'review':'different'},{}),
                      ({'events':[]},{}),({},dict(baseline='new_local')),({},dict(original_mismatch=True))]:
        x=dict(case,**mod)
        c.write(tmp_path/'probe.json',probe)
        w.attach_case(tmp_path,x,launch,report)
        assert 'wrist_finding' not in x
    c.write(tmp_path/'probe.json',dict(basis='parent'))
    x=dict(case)
    w.attach_case(tmp_path,x,launch,report)
    assert x['wrist_finding']==item
    c.write(trace,[dict(at=6)])
    w.attach_case(tmp_path,case,launch,report)
    assert 'wrist_finding' not in case

def test_retains_contrary_evidence_beyond_later_occlusion():
    def trial(i,result,scope='known'):
        finding=dict(disposition=result,condition='c',opposite_effect='e',contrary_or_unknown='u')
        return dict(id='A'+str(i),finished=i,scope=scope,kind='candidate',wrist_finding=finding)
    pin=dict(book=dict(scope='known',cases=[trial(1,'contrary'),trial(2,'consistent'),
                 trial(3,'unresolved'),trial(4,'contrary','wrong')]))
    history=w.history(pin,'A')
    assert [x['ref'] for x in history]==['A3','A1','A2']
    assert all('slot' not in x for x in history)

@pytest.mark.parametrize('lane,num,step',[('A',6,1383),('B',1,1409)])
def test_earlier_origins_are_local_and_must_exist(lane,num,step):
    key=f'{num}@{step}'
    item=dict(stage='wrists',intent='left',support='left',id=num,at=step,run='local',root='local')
    available={key:item}
    listing=[]
    w.opportunities({key:dict(item,root='other')},listing,lane)
    assert not listing
    for _ in range(2):
        w.opportunities(available,listing,lane)
    assert [x['key'] for x in listing]==[key]

@pytest.mark.parametrize('mode',['adaptive','active_test','independent'])
def test_v15_boundary_replans_adaptive_only(tmp_path,monkeypatch,mode):
    prev,job,m=fixtures.roots(tmp_path)
    m.update(revision='strategy-v15')
    c.write(prev/'launch.json',m)
    fixtures.accepted(prev/'ultra',dict.fromkeys(['observed_progress','blocked_by','retain','avoid_repeating',
        'next_experiment','falsifier','why_this_start','restore_evidence'],'prior'))
    c.add(prev/'decisions.jsonl',dict(at=4,stage='wrists',right_state='approaching'))
    c.add(prev/'commands.jsonl',dict(step=4,status=dict(left_probe_mm=[99,162,74])))
    monkeypatch.setattr(nemesis,'protect',lambda _: (m,{}))
    monkeypatch.setattr(sd,'context',lambda *_:dict(trials=[]))
    monkeypatch.setattr(review,'catalog',lambda _: {})
    def ask(folder,effort,prompt,schema,images,state):
        assert mode=='adaptive' and w.CHOICE[c.LANE] in prompt and 'S02' in prompt
        assert 'first_middle_last' in prompt
        value=fixtures.proposal('reset')
        c.jsonschema.validate(value,schema)
        fixtures.accepted(folder,value)
        return value
    monkeypatch.setattr(c,'ask',ask)
    initial=dict(test=dict(mode=mode))
    plan=sd.bootstrap(job,prev,initial)
    if mode!='adaptive':
        assert plan is initial and not (job/'portfolio-start.json').exists()
    else:
        r=c.read(job/'portfolio-start.json')
        assert r['previous_transfer']['first_middle_last']==[[4,25,88,'approaching']]
        assert sd.validated_mandate(job,plan,plan['test'],None)['decision']=='transition'
