"""Compare measured restoration and subsequent motion against the public parent frame."""
from copy import deepcopy
from pathlib import Path

import h5py
import numpy as np

from participant.score_first import operator_sensors
from participant.score_first.v9_host import _observation
from participant.table_pickup_pilot.eval_isaac import RGBD_FIELDS
from .common import add


_GUIDE = (
    'mm. Deltas = current minus named observation. Jaws R0,R1. W right/away/up. '
    'span = jaw distance. cloth25 = 25th nearest wrist-camera cloth return to jaw. '
    'Hand samples from tip [right,along toward wrist,normal up,cameras]. '
    'Central bands [along,normal,cameras]. Lip pairs use W relative to tip, '
    'in observed order. gap30 is projected clearance, not an insertion test. '
    'wristward_mm projects both jaw moves onto each finger-to-wrist axis. Lateral slack and wristward travel differ. '
    'Null or absent is unresolved. Compare the same fold in images. '
    'Samples can switch, disappear or be occluded. Jaw motion, finger spacing '
    'and opposite layers alone do not prove grip, fabric travel or wrist support.'
)


def _public(path, i):
    with h5py.File(path, 'r') as f:
        return _observation({k: np.asarray(f[k][i]) for k in RGBD_FIELDS})


def _hand(wearer, side):
    surface = (wearer.get('hand_surfaces') or {}).get(side) or {}
    sec = (wearer.get('tip_sections') or {}).get(side) or {}
    central = surface.get('center') or {}
    direct = sec.get('at_tip20') or {}
    if not surface and not sec:
        return None
    data = dict(wrist_at=surface.get('wrist_at'), jaw=sec.get('jaw'),
                upper=(central.get('above') or [])[:3] or None,
                lower=(central.get('below') or [])[:3] or None)
    if central.get('bridge') is not None:
        data['bridge'] = central['bridge']
    for name in ('yellow_above', 'yellow_mid', 'yellow_below', 'blue_tip', 'blue_wrist'):
        if surface.get(name):
            data[name] = surface[name]
    if direct:
        data.update(lips=direct['lips_minus_tip_W'], gap30=direct['signed_gap_30deg'],
                    dual=direct['two_robot_fraction'])
    return data


def _snapshot(i, actual):
    wearer = actual.get('wearer') or {}
    fixed = wearer.get('source') == 'reset' and wearer.get('jaw_W') is not None
    return deepcopy(dict(at=int(i), axes='W' if fixed else 'T',
                         jaws=wearer['jaw_W'] if fixed else actual.get('jaw_T'),
                         tips_W=wearer.get('tips_right_left_W') if fixed else None,
                         wrists_W=wearer.get('wrists_right_left_W') if fixed else None,
                         finger_gap=actual.get('finger_origin_spacing'),
                         span=actual.get('jaw_separation_3d'),
                         cloth25=[row.get('cloth_25th_nearest')
                                  for row in actual.get('wrist_view', [])],
                         tool_clearance=wearer.get('min_tool_axis_or_camera_to_arm_axis'),
                         left=_hand(wearer, 'left'), right=_hand(wearer, 'right')))


def _diff(a, b):
    if a is None or b is None:
        return None
    return np.round(np.asarray(a, float) - np.asarray(b, float), 1).tolist()


def _change(now, then):
    if then is None:
        return None
    out = {k: _diff(now[k], then[k]) for k in ('finger_gap', 'span', 'tool_clearance')}
    out['cloth25'] = [_diff(x,y) for x,y in zip(now['cloth25'], then['cloth25'])]
    out['jaws'] = _diff(now['jaws'], then['jaws']) if now['axes'] == then['axes'] else None
    if now['axes'] != 'W' or then['axes'] != 'W':
        out['uncertain'] = 'No shared reset hand frame. Recheck fold before comparing.'
        return out
    if now.get('tips_W') is not None and now.get('wrists_W') is not None and out['jaws'] is not None:
        axes=np.asarray(now['wrists_W'],float)-np.asarray(now['tips_W'],float)
        norm=np.linalg.norm(axes,axis=1)
        if axes.shape==(2,3) and np.isfinite(norm).all() and np.all(norm>0):
            out['wristward_mm']=dict(zip(('right','left'),
                ((axes/norm[:,None]) @ np.asarray(out['jaws']).T).round(1).tolist()))
    for side in ('left', 'right'):
        a, b = now[side] or {}, then[side] or {}
        delta = {}
        # Compare within the same measurement channel. Never promote a new
        # visible patch to the continuation of a previously hidden one.
        for k in ('upper','lower','yellow_above','yellow_mid','yellow_below',
                  'blue_tip','blue_wrist','gap30'):
            x, y = a.get(k), b.get(k)
            if x is not None and y is not None:
                if k == 'gap30':
                    delta[k] = _diff(x,y)
                else:
                    delta[k] = _diff(x[:-1], y[:-1])
                    if x[-1] != y[-1]:
                        delta.setdefault('view_change', []).append(k)
            elif x is not None or y is not None:
                delta.setdefault('hidden' if x is None else 'appeared', []).append(k)
        if a.get('jaw') != b.get('jaw'):
            delta['jaw_assignment_changed'] = True
        if 'lips' in a and 'lips' in b:
            delta['lips'] = _diff(a['lips'], b['lips'])
            if a['dual'] != b['dual']:
                delta.setdefault('view_change', []).append('lips')
        if delta:
            out[side] = delta
    return out


class RestoreCheck:
    """One per run. Record evidence without deciding what to do with it."""

    def __init__(self, folder, source, initial=None):
        self.parent = self.last = self.result = None
        if not source:
            return
        self.log = Path(folder) / 'restore-comparison.jsonl'
        if initial is None:
            initial = _public(source['root_trace'], 0)
        tick = source['at']
        saved = operator_sensors.telemetry(_public(source['trace'], tick), initial)
        self.parent = _snapshot(tick, saved)
        self.parent.update(job=source.get('id'), stage=source.get('stage'))

    def observe(self, i, actual):
        if self.parent is None:
            return None
        if self.last is None or i != self.last['at']:
            now = _snapshot(i, actual)
            self.result = dict(guide=_GUIDE, parent=self.parent, current=now, previous=self.last,
                               vs_parent=_change(now,self.parent), vs_previous=_change(now,self.last))
            add(self.log, self.result)
            self.last = now
        return deepcopy(self.result)
