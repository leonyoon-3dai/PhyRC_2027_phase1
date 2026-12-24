"""Post-run Max observations of unsuccessful A/B restorations only.

Use the sealed public evidence and independent review. This module has no
trajectory, slot, support, controller, trial grading or publication interface.
"""
import math
from . import experience as exp
from . import cross_origin
from .common import read, sha, fields, lines


TEXT = dict(type='string',minLength=1,maxLength=190)
STEP = dict(type='integer',minimum=0)
REPORT = fields(at=STEP,until=STEP,r0_effect=TEXT,r1_effect=TEXT,mismatch=TEXT,
                recheck=TEXT,compensation=TEXT,reject_if=TEXT,uncertainty=TEXT)

POLICY = """Max post-run restoration researcher. Describe a restoration discrepancy, never a technique trial.
Use only the provided public RGB mosaics and measured evidence. First image is the original parent,
then fresh frames in frames order. Treat historical statements as fallible observations. No tools.
Choose one observed interval by exact at and until. Compare the requested test and measured change
of EACH jaw including nominally stationary drift, span, direction and settling. Distinguish finger
spacing from grip and jaw movement from movement of the same hem. Describe disagreement with
the saved fold and any confound. If a boundary is hidden or the patch changes, mark it unresolved.
Give a conditional compensation hypothesis for observed drift only, the fresh evidence needed to
recheck both grips and layers and a specific observation that would disprove it. No action sequence,
copied pose, fixed correction, slot selection, inferred support, training credit or success verdict.
Jaws W in mm [wearer right, away, up] in R0,R1 order. Cloth hand coordinates use separate named
axes. Negative toward_wrist means farther from wrist, never below. Never infer passage from height.
"""


def eligible(c):
    d=c.get('restore_diagnostic')
    return bool(c.get('kind')=='restore_only' and c.get('version') and not c.get('historical')
                and c.get('branch') and not c.get('events') and c.get('eligible_after') is None
                and c.get('slot') is None and c.get('support') is None
                and d and d.get('first_axes') and d.get('first_at') is not None)


def _view(surface):
    out={k:surface.get(k) for k in ('at','finger_gap','span','tool_clearance')}
    out['jaws_W_mm']=surface.get('jaws')
    for side in ('left','right'):
        hand=surface.get(side) or {}
        cues={}
        for name in ('blue_tip','yellow_mid','yellow_above','yellow_below','upper','lower'):
            xyz=hand.get(name)
            if not xyz:continue
            fields=('right','toward_wrist','normal_up','cameras') if len(xyz)==4 else ('toward_wrist','normal_up','cameras')
            if len(xyz)==len(fields):cues[name]=dict(zip(fields,xyz))
        out[side]=cues
    return out


def context(job,c):
    """Reconstruct the exact sealed metadata even when reading an old report."""
    from . import nemesis, nemesis_evidence
    if not eligible(c):raise ValueError('restore-only diagnostic required')
    m,n=nemesis.protect(job)
    src=m['source']
    init=read(job/'initial-observation.json')
    e=read(job/'physical-evidence.json')
    if not (m['run']==n['run']==init['run']==e['run']==c['run']
            and m['lane']==e['lane']==c['id'][0] and c['review']==n['review'] and c['trace']==n['trace']
            and n['verdict']=='restore_unmatched' and n['applied'] is True
            and init['source']['receipt']==src['digest']==c['restore_diagnostic']['from_slot']
            and init['source']['frame']==src['frame'] and e['trace']['usable'] is True
            and e['trace']['actions_match'] is True and e['trace']['previous_actions_match'] is True):
        raise ValueError('restore research origin')
    parent=cross_origin.parent(job,m) or job.parent/f"{src['id']:06d}"
    verified=read(parent/'verified.json')
    if (sha(parent/'commands.jsonl')!=verified['commands']
            or sha(parent/'decisions.jsonl')!=verified['decisions']):
        raise ValueError('parent commands changed')
    row=lines(parent/'commands.jsonl')[src['at']]
    if row['step']!=src['at'] or row['frame']!=src['frame']:raise ValueError('wrong parent frame')
    # A historical narrative can confuse the direction toward the wrist with
    # height. Recover named coordinates only from the verified operator input.
    decisions=[x for x in lines(parent/'decisions.jsonl') if x['at']==src['at']]
    parent_view=nemesis_evidence._surfaces(parent,decisions).get(src['at'])
    saved=_view(parent_view) if parent_view and parent_view['axes']=='W' else None
    probes={x['at']:x for x in lines(job/'decisions.jsonl')}
    surfaces={s['at']:s for s in e['surfaces'] if s.get('axes')=='W'}
    events=[]
    for x in e['events']:
        lo,hi=x['at'],x['until']
        if (x['blocked'] or not x['nonzero_steps'] or not x['sent'] or not 0<=lo<hi<=e['trace']['steps']
                or lo not in surfaces or hi not in surfaces):continue
        jaws=x['measured'].get('jaws_W_mm')
        if not jaws or len(jaws)!=2 or not all(len(r)==3 and all(map(math.isfinite,r)) for r in jaws):continue
        after=probes[hi]
        events.append(dict(at=lo,until=hi,test=x['test'][:180],sent=x['sent'],jaws_W_mm=jaws,
                           reported_grips=after.get('restore_grips'),reported_opening=after.get('opening_match'),
                           rotation_deg=x['measured'].get('wrist_yaw_pitch_roll_deg'),
                           span_mm=x['span_before_after_mm'],path_mm=x['path_mm'],
                           cloth_report=x['cloth_report'][:160],recheck=x['restore']))
    if not events or 0 not in surfaces:raise ValueError('no confirmed restoration evidence')
    # Bound the review payload. Preserve the earliest perturbation, strongest
    # isolated movement per jaw and the latest response (including compensation).
    selected={x['at']:x for x in (events[0],events[-1])}
    for arm in range(2):
        best=max(events,key=lambda x:math.hypot(*x['jaws_W_mm'][arm])-math.hypot(*x['jaws_W_mm'][1-arm]))
        selected[best['at']]=best
    events=[selected[i] for i in sorted(selected)]
    frames=sorted({0}|{i for x in events for i in (x['at'],x['until'])})
    d=c['restore_diagnostic']
    return dict(case=exp.digest(c),purpose='restore_diagnostic_only',frames=frames,
                effects=n['effects_sha'],parent_frame=src['frame'],parent_view=saved,review_mismatch=d['mismatch'],
                review_reject_if=d['reject_if'],events=events,views=[_view(surfaces[i]) for i in frames])


def verify(meta,report):
    event=next((e for e in meta['events'] if e['at']==report['at'] and e['until']==report['until']),None)
    if event is None or any(isinstance(v,str) and not v.strip() for v in report.values()):
        raise ValueError('unobserved restoration interval')
    return event


def diagnostic(verified):
    c=verified['source']
    q=verified['report']
    ev=verify(verified['meta'],q)
    return dict(ref=c['id'],run=c['run'],review=c['review'],response=verified['response'],
                jaws_W_mm=ev['jaws_W_mm'],sent=ev['sent'],span_mm=ev['span_mm'],**q)
