"""Restore diagnostics. Optional archived RGB-D checks never launch a simulator or model."""
import json
import os
from copy import deepcopy
from pathlib import Path

import pytest

from . import restore_check as rc


def _data():
    return dict(jaw_separation_3d=375., finger_origin_spacing=[60.,62.],
                wrist_view=[dict(cloth_25th_nearest=12.),dict(cloth_25th_nearest=None)],
                wearer=dict(source='reset', jaw_W=[[0.,0.,0.],[375.,0.,0.]],
                            hand_surfaces=dict(right=dict(
                                center=dict(above=[5,28,[2,4],[2]],below=[15,-23,[2],[]]),
                                yellow_mid=[1,-10,6,[2,4]], blue_tip=[-3,-7,-22,[2]]))))


def _fake(tmp_path, monkeypatch, initial=None):
    reads = []
    def frame(path, tick):
        reads.append((path,tick))
        return dict(trace=path,tick=tick)
    monkeypatch.setattr(rc,'_public',frame)
    def telemetry(obs,reset):
        assert reset == (initial if initial is not None else dict(trace='root',tick=0))
        assert obs == dict(trace='branch',tick=50)
        return _data()
    monkeypatch.setattr(rc.operator_sensors,'telemetry',telemetry)
    source = dict(trace='branch',root_trace='root',at=50,id=2,stage='enter')
    checker = rc.RestoreCheck(tmp_path,source,initial)
    assert reads == ([] if initial is not None else [('root',0)]) + [('branch',50)]
    return checker


def test_fresh_run_no_parent_or_log(tmp_path):
    assert rc.RestoreCheck(tmp_path,None).observe(0,_data()) is None
    assert not list(tmp_path.iterdir())


def test_motion_is_distinct_from_hand_surfaces(tmp_path,monkeypatch):
    w = _fake(tmp_path,monkeypatch)
    data = _data()
    data['finger_origin_spacing'][0] -= 4.
    data['wearer']['jaw_W'][1][2] += 10.
    packet = w.observe(0,data)
    assert packet['previous'] is packet['vs_previous'] is None
    assert packet['vs_parent']['finger_gap'] == [-4.,0.]
    assert packet['vs_parent']['jaws'][1] == [0.,0.,10.]
    assert packet['vs_parent']['right']['upper'] == [0.,0.]
    packet['parent']['at'] = -1
    assert w.observe(0,data)['parent']['at'] == 50
    data['wearer']['jaw_W'][1][2] += 5.
    right = data['wearer']['hand_surfaces']['right']
    right.update(yellow_mid=[1,-6,0,[4]],blue_tip=None,yellow_below=[0,8,-31,[2,4]])
    before = deepcopy(data)
    later = w.observe(17,data)
    assert data == before
    assert later['previous']['at'] == 0
    assert later['vs_parent']['jaws'][1][2] == 15.
    assert later['vs_previous']['jaws'][1][2] == 5.
    change = later['vs_previous']['right']
    assert change['hidden'] == ['blue_tip'] and change['appeared'] == ['yellow_below']
    assert change['view_change'] == ['yellow_mid']
    assert change['yellow_mid'] == [0.,4.,-6.]
    assert later['vs_previous']['cloth25'] == [0.,None]
    lines = (tmp_path/'restore-comparison.jsonl').read_text().splitlines()
    assert len(lines) == 2 and json.loads(lines[1]) == later
    json.dumps(later,allow_nan=False)


def test_fallback_does_not_subtract_unrelated_axes(tmp_path,monkeypatch):
    w = _fake(tmp_path,monkeypatch,initial={'reset':True})
    data = _data()
    data.update(wearer=None,jaw_T=[[0.,0.,0.],[0.,375.,0.]])
    out = w.observe(0,data)
    assert out['current']['axes'] == 'T' and out['current']['right'] is None
    assert out['vs_parent']['jaws'] is None and 'uncertain' in out['vs_parent']
    assert 'right' not in out['vs_parent']


def test_measured_lips_and_disappearance(tmp_path,monkeypatch):
    w = _fake(tmp_path,monkeypatch)
    data = _data()
    reading = dict(lips_minus_tip_W=[[0,140,43],[0,304,-59]],signed_gap_30deg=117.,
                   two_robot_fraction=1.)
    data['wearer']['tip_sections'] = dict(left=dict(jaw='R0',at_tip20=reading))
    assert w.observe(0,data)['current']['left']['gap30'] == 117.
    reading.update(lips_minus_tip_W=[[0,180,36],[0,298,-56]],signed_gap_30deg=89.,
                   two_robot_fraction=0.)
    drift = w.observe(8,data)['vs_previous']['left']
    assert drift['gap30'] == -28.
    assert drift['lips'] == [[0,40,-7],[0,-6,3]]
    assert 'lips' in drift['view_change']
    data['wearer']['tip_sections']['left']['at_tip20'] = None
    hidden = w.observe(9,data)['vs_previous']['left']
    assert hidden['hidden'] == ['gap30'] and 'lips' not in hidden


@pytest.mark.parametrize('n,parent_tick,dx,gap,drift,end,arm_end',[
    (2,1673,-12.,[-.5,-5.4],[-8.,-12.,-7.],174,[2.,-2.,-9.]),
    (3,1668,-11.4,[-.8,-4.6],[-5.,-7.,-10.],72,[-3.,-8.,-15.]),
])
def test_closed_b_replay(tmp_path,n,parent_tick,dx,gap,drift,end,arm_end):
    base = os.environ.get('PHYRC_RESTORE_B_ARCHIVE')
    if not base:
        pytest.skip('Set PHYRC_RESTORE_B_ARCHIVE to the local B archive for replay')
    base = Path(base)
    job = base/'runs'/f'{n:06d}'
    manifest = json.loads((job/'launch.json').read_text())
    assert json.loads((job/'end.json').read_text())['step'] == end
    source = manifest['source']
    root = rc._public(source['root_trace'],0)
    w = rc.RestoreCheck(tmp_path,source,root if n == 2 else None)
    path = base/'B'/'output'/'rsi50'/manifest['run']/'result'/'rgbd.hdf5'
    first = w.observe(0,rc.operator_sensors.telemetry(rc._public(path,0),root))
    assert first['parent']['at'] == parent_tick
    assert first['vs_parent']['jaws'][0][0] == dx
    assert first['vs_parent']['finger_gap'] == gap
    assert first['vs_parent']['right']['yellow_mid'] == drift
    last = w.observe(end,rc.operator_sensors.telemetry(rc._public(path,end),root))
    assert last['previous'] == first['current']
    assert last['vs_previous']['right']['yellow_mid'] == arm_end
    assert last['vs_previous']['jaws'][1][2]>0 and arm_end[2]<0
