"""Name raw public measurements. Checkpoint prose is never a coordinate source."""
import hashlib
import json
import math
from pathlib import Path
import re

SIDES=('right','left')
SAMPLES=('blue_tip','blue_wrist','yellow_above','yellow_mid','yellow_below')
GUIDE="""Hand samples in mm FROM fingertip (including blue_wrist). right is wearer right,
along is tip toward wrist, normal is perpendicular up. Negative along is NOT below.
Only normal describes above/below the hand axis. W lip coordinates use right,away,up.
Central bands use along,normal. Slot table channels BT=blue_tip, BW=blue_wrist, YA/YM/YB=yellow_above/mid/below.
R/L are anatomical hands. Each slot cell is [right,along,normal,cameras]. at_save is that key, interval result belongs to until. Cameras can
change. Each patch is a sample, not a tracked material point. Missing/hidden is
unresolved. Plans and predictions are unverified hypotheses. Reject historical coordinate claims. Infer neither opening nor passage
from these samples. Verify against views and actual response after restore."""
BAD=(OSError,ValueError,TypeError,KeyError,IndexError,AttributeError)
SLOT=re.compile(r'([1-9]\d*)@(0|[1-9]\d*)$')
MARKER=b'\nULTRA_OPERATOR_INPUT\n'


def _read(path):
    return json.loads(path.read_bytes())


def _sha(b):
    return hashlib.sha256(b).hexdigest()


def _numeric(v):
    return type(v) in (float,int) and math.isfinite(v)


def _vector(v,axes):
    if isinstance(v,(list,tuple)) and len(v)>=len(axes) and all(_numeric(x) for x in v[:len(axes)]):
        return dict(zip(axes,v))


def _hand(hand,delta=False):
    if not isinstance(hand,dict):
        return {}
    out={}
    center=hand.get('center') or {}
    for k in (*SAMPLES,'upper','lower'):
        v=hand.get(k)
        if k in ('upper','lower') and not v:
            v=center.get('above' if k=='upper' else 'below')
        axes=('along','normal') if k in ('upper','lower') else ('right','along','normal')
        named=_vector(v,axes)
        if not named:
            continue
        if not delta:
            if len(v)<=len(axes) or not isinstance(v[len(axes)],list):
                continue
            cams=v[len(axes)]
            if not cams or not all(type(c) is int and 0<=c<=4 for c in cams):
                continue
            named['cameras']=cams
        out[k]=named
    if delta:
        for k in ('appeared','hidden','view_change'):
            if hand.get(k):
                out[k]=hand[k]
    return out


def _both(hands,delta=False):
    return {s:row for s in SIDES if (row:=_hand((hands or {}).get(s),delta))}


def _live(packet):
    wearer=(packet.get('actual') or {}).get('wearer') or {}
    out=_both(wearer.get('hand_surfaces'))
    for side,section in (wearer.get('tip_sections') or {}).items():
        lips=((section or {}).get('at_tip20') or {}).get('lips_minus_tip_W') or []
        if side in SIDES and lips:
            out.setdefault(side,{})['lips_W']=[_vector(v,('right','away','up')) for v in lips]
    return out


def _table(row):
    tags=dict(zip(SAMPLES,('BT','BW','YA','YM','YB')))
    return {side[0].upper():{tags[k]:[v['right'],v['along'],v['normal'],v['cameras']]
            for k,v in hand.items() if k in tags} for side,hand in row.items() if any(k in tags for k in hand)}


# Strip retrospective numeric readings, not intended travel, plans or live measurements.
# Ambiguous historical descriptions get no conversion from prose.
_DISTANCE=re.compile(r'\d(?:\.\d+)?\s*(?:mm|cm|millimet)|\b(?:above|below|beneath|underneath|wristward|inboard|outboard)\b',re.I)
_PATCH=re.compile(r'\b(?:blue|yellow|cloth|fabric|rim|lip[s]?|tip[s]?|fingertip[s]?|upper|lower|edge[s]?|fold[s]?|underside)\b',re.I)


_PROSPECTIVE=set('''instructions rule checks guide test tests expected physical_test next_test registered_test
operator_update next_experiment retain falsifier prediction disproof goal check protect command intent
proposed probe_goal proposed_test prediction_if_applied new_mechanism reject_if abort_cue'''.split())


def _clean(node):
    if isinstance(node,list):
        return [_clean(v) for v in node]
    if isinstance(node,dict):
        return {k:(_clean(v) if k not in _PROSPECTIVE else v)
                for k,v in node.items()}
    if isinstance(node,str) and _DISTANCE.search(node) and _PATCH.search(node):
        parts=re.split(r'(?<=[.!?])\s+',node)
        keep=[s for s in parts if not (_DISTANCE.search(s) and _PATCH.search(s))]
        return ' '.join(keep) or '[unverified geometry withheld]'
    return node


def _index(path,job,lane):
    """Each archive is read once. Match the accepted raw prompt to a sealed frame."""
    launch_raw=(path/'launch.json').read_bytes()
    m=json.loads(launch_raw)
    if m['lane']!=lane or m['id']!=int(path.name):
        return {}
    raw=(path/'decisions.jsonl').read_bytes()
    commands=(path/'commands.jsonl').read_bytes()
    if job!=path:
        v=_read(path/'verified.json')
        if (v['run']!=m['run'] or not v['valid'] or not v['closed_valid']
                or v['decisions']!=_sha(raw) or v['commands']!=_sha(commands)
                or v['launch']!=_sha(launch_raw)):
            return {}
    frames={x['step']:x['frame'] for x in map(json.loads,commands.splitlines()) if x.get('save')}
    slots={s['at']:s for s in _read(path/'checkpoints.json') if s.get('run')==m['run'] and
           s.get('id')==m['id'] and s.get('frame') and frames.get(s['at'])==s['frame']}
    return {d['at']:(slots[d['at']],d) for d in map(json.loads,raw.splitlines()) if d['at'] in slots}


def _samples(path,d,lane):
    if not re.fullmatch(r'[0-9]+-[a-f0-9]+',d['folder']):
        return {}
    folder=path/'operator'/d['folder']
    a=_read(folder/'accepted.json')
    if a.get('effort')!='ultra' or not re.fullmatch('[0-9a-f]+',a['attempt']):
        return {}
    p=folder/a['attempt']
    r=_read(p/'receipt.json')
    raw=(p/'prompt.txt').read_bytes()
    response=(p/'response.json').read_bytes()
    if (r['status']!='verified' or r['effort']!='ultra' or r['agent_spawns']!=0 or
        r['prompt_sha256']!=_sha(raw) or a['sha']!=_sha(response) or
        json.loads(response)!={k:v for k,v in d.items() if k not in ('at','elapsed','folder')}):
        return {}
    x=json.loads(raw.split(MARKER,1)[1])
    if x['lane']!=lane or x['job']!=int(path.name) or x['step']!=d['at']:
        return {}
    wearer=x['actual'].get('wearer') or {}
    return _both(wearer.get('hand_surfaces'))


class Audit:
    def __init__(self,job:Path,lane:str):
        self.job=Path(job)
        self.lane=lane
        self.index={}
        self.cache={}

    def lookup(self,key,options):
        """No nearest-frame substitution. Unknown evidence never authorizes a claim."""
        if not isinstance(key,str) or not SLOT.fullmatch(key) or key not in options:
            return {}
        job,step=map(int,key.split('@'))
        path=self.job.parent/f'{job:06d}'
        s=options[key]
        try:
            if (s['id'],s['at'])!=(job,step) or not s['digest'] or not s['frame']:
                return {}
            token=(key,s['run'],s['digest'],s['frame'])
            if token not in self.cache:
                self.cache[token]={}
                if job not in self.index or (path==self.job and step not in self.index[job]):
                    self.index[job]=_index(path,self.job,self.lane)
                saved,d=self.index[job][step]
                if all(saved[k]==s[k] for k in ('run','id','at','frame','digest')):
                    self.cache[token]=_samples(path,d,self.lane)
            return self.cache[token]
        except BAD:
            return {}

    def annotate(self,packet,options):
        cmp=packet.get('restore_comparison') or {}
        restore={k:_both(cmp[k],k.startswith('vs_')) for k in
                 ('parent','previous','current','vs_parent','vs_previous') if cmp.get(k)}
        keys=set()
        for row in packet.get('checkpoint_outcomes',[]):
            key=row.get('key','')
            if not isinstance(key,str) or not SLOT.fullmatch(key):
                continue
            keys.add(key)
            if type(row.get('until')) is int and _DISTANCE.search(str(row.get('cloth_effect',''))):
                keys.add(key.split('@')[0]+'@'+str(row['until']))
        keys.update(row.get('key') for row in packet.get('catalog',[]))
        branch=packet.get('branch_review') or {}
        keys.update(branch.get('failed_slots',[]))
        keys.add(branch.get('origin'))
        keys.update(packet.get('failed_origins',{}))
        keys.update((packet.get('autonomy',{}).get('pending'),))
        slots={k:_table(self.lookup(k,options)) or None for k in sorted(keys.intersection(options))}
        prev=packet.get('axis_audit',{}).get('correction')
        packet['axis_audit']=dict(guide=GUIDE,live=_live(packet),restore=restore,slots=slots)
        if prev:
            packet['axis_audit']['correction']=prev
        for field in ('checkpoint_outcomes','prior_observations','history','earlier_lessons',
                      'lessons','candidate_review','relevant_experience','branch_review','failed_origins',
                      'autonomy','motion','applied_motion'):
            if field in packet:
                packet[field]=_clean(packet[field])
        # Structured observations and preregistered manipulation predictions remain intact.
        for field,subkeys in (('memory',('useful','unsuccessful')),('research',('baseline','physical_summary')),
                             ('restore_test',('previous_result',))):
            if isinstance(packet.get(field),dict):
                packet[field]={k:(_clean(v) if k in subkeys else v) for k,v in packet[field].items()}
        for row in packet.get('checkpoint_outcomes',[]):
            if row.get('outcome')=='observed_gain' and '[unverified geometry' in row.get('cloth_effect',''):
                row['outcome']='unverified'

    def check(self,d,packet,options):
        key=d.get('selected_slot')
        if not key or key in ('none','reset') or key not in options:
            return
        row=self.lookup(key,options)
        audit=packet.setdefault('axis_audit',{})
        audit.setdefault('slots',{})[key]=_table(row) or None
        if not row:
            audit['correction']=dict(slot=key,status='No verified hand samples. Treat prior coordinate prose as unknown.')
            return
        text=d.get('branch_reason','')
        for sentence in re.split(r'(?<=[.!?])\s+',text):
            # Skip comparisons to other times, proposals, ambiguous channels and uncertainty.
            if re.search(r'\b(?:if|would|might|could|uncertain|incorrect|claimed|predicted|not)\b',sentence,re.I):
                continue
            if any(k!=key for k in re.findall(r'\d+@\d+',sentence)):
                continue
            sides=[s for s in SIDES if re.search(r'\b'+s+r'\b',sentence,re.I)]
            direct=re.search(r'\b(blue_tip|blue_wrist|yellow_above|yellow_mid|yellow_below)\b'
                             r'[ .:]+(along|normal|right)\s*(?:=|:|is)?\s*([+−-]?\d+(?:\.\d+)?)\s*mm',sentence,re.I)
            if direct and len(sides)==1:
                channel,axis,reading=direct.groups()
                sample=row.get(sides[0],{}).get(channel.lower())
                if sample and sample[axis.lower()]!=float(reading.replace('−','-')):
                    audit['correction']=dict(slot=key,side=sides[0],channel=channel,sample=sample)
                    return f"{key} {sides[0]} {channel} {axis}={sample[axis.lower()]} mm. Correct the named measurement."
            match=re.search(r'\bblue(?:_tip)?\b(?:(?!yellow|wrist|jaw|clearance|height change).){0,58}?'
                            r'(\d+(?:\.\d+)?)\s*mm\s+(above|below)\b',sentence,re.I)
            if not match:
                continue
            value=float(match[1])*(-1 if match[2].lower()=='below' else 1)
            if len(sides)!=1:
                # No guessed anatomical side. Reject only if BOTH readings rule the
                # assertion out at the explicitly named save, even after changing sides.
                samples={s:row.get(s,{}).get('blue_tip') for s in SIDES}
                if (key in sentence and all(samples.values())
                        and all(value*p['normal']<0 for p in samples.values())):
                    audit['correction']=dict(slot=key,blue_tip_by_hand=samples)
                    return (f"{key} blue_tip normal is right {samples['right']['normal']} mm, "
                            f"left {samples['left']['normal']} mm. Neither supports that claim. "
                            "Name the hand and use fresh evidence, or treat access as unknown.")
                audit['correction']=dict(slot=key,status='Side unspecified. Use named observations.',blue_tip_by_hand=samples)
                continue
            side=sides[0]
            sample=row.get(side,{}).get('blue_tip')
            if not sample:
                audit['correction']=dict(slot=key,status='No verified blue_tip sample. Treat it as unknown.')
                continue
            if value!=sample['normal'] and (value in (sample['along'],sample['right'])
                    or value*sample['normal']<0 and re.search(r'\b(?:tip|fingertip|blue_tip)\b',sentence,re.I)):
                audit['correction']=dict(slot=key,side=side,blue_tip=sample)
                return (f"{key} {side} blue_tip is along={sample['along']} mm, "
                        f"normal={sample['normal']} mm. Reassess the slot with the correct axes. "
                        "Keep it if a different supported reason remains.")


def annotate_review(job,lane,readings,slots):
    Audit(job,lane).annotate(readings,slots)
