"""No model, private archive, environment or simulation required."""
from copy import deepcopy
from hashlib import sha256
import json
import pytest

from . import wrist_cases as w


@pytest.mark.parametrize('packet', [
    dict(stage='wrists',relevant_experience={'status':'unverified'}),
    dict(stage='check',restore_from={'stage':'wrists'}),
    dict(stage='enter',history=[{'left_state':'enveloped'}]),
    dict(stage='enter',first_wrist_controller={'phase':'recovery_view'}),
    dict(stage='enter',memory={'held_at_last_decision':'left'}),
])
def test_retrieval_before_confirmation(packet):
    before=deepcopy(packet)
    result=w.live(packet)
    assert packet==before and len(json.dumps(result))<1800
    assert all(x in result['seating'] for x in ['WRIST','+56/+143','+95/+104','+80/+93',
                                               '+106/+107','Ultra A006','+22/+126','+24/+88','+55/+70'])
    assert 'S02' in result['counterexample'] and 'TIP' in result['spread_and_draw']
    assert 'never targets' in result['scope']
    assert not set(result).intersection({'held','action','support','restore_action','selected_slot'})


def test_comparison_uses_distinct_cases_and_units():
    brief=w.brief()
    assert 'legacy pre-Ultra A006' in brief and 'vs Ultra A006' in brief
    assert 'V9.28/29 visually corroborated' in brief and 'No sleeve exit' in brief
    assert 'wearer right,away,up' in brief and 'past WRIST' in brief and 'from TIP' in brief
    assert len(brief)<2000 and 'low_to_curl' in w.live(dict(stage='align'))
    for stage in ('pickup','init','finish','head','sleeves',None):
        assert w.live(dict(stage=stage)) is None and not w.references(dict(stage=stage))


def test_private_images_optional_sealed_and_separate(tmp_path,monkeypatch):
    monkeypatch.setenv('PHYRC_WRIST_CASE_DIR',str(tmp_path))
    assert w.references()==[]
    data=b'private test evidence'
    for key in ('transfer','entry','contrast'):
        monkeypatch.setitem(w._SHEETS,key,(key,sha256(data).hexdigest()))
        (tmp_path/(key+'.png')).write_bytes(data)
    for packet,name in [(None,'transfer'),(dict(stage='wrists'),'transfer'),(dict(stage='enter'),'entry'),
                        (dict(stage='wrists',history=[dict(goal_delta='stalled')]),'contrast')]:
        [(label,path)]=w.references(packet)
        assert 'ARCHIVE ONLY' in label and path.stem==name
        assert str(path) not in w.brief()
    (tmp_path/'transfer.png').write_bytes(b'corrupt')
    assert not w.references()
    (tmp_path/'transfer.png').unlink()
    (tmp_path/'transfer.png').symlink_to(tmp_path/'entry.png')
    assert not w.references()
