"""Compare eligible local checkpoints using photographed upper hem geometry only."""
from collections import defaultdict
import math
import re

from . import common as c, cross_origin, efficiency, nemesis, transfer_portfolio
from .branch_review import _words

MISSION='overhead-v28'
RULES="""
The operator's overhead goal remains active across automatic branches and resets.
Compare a both_inside candidate when available, else the best offered inside-upper purchase
with the chosen origin in origin_review. Use alternatives for an extra comparison if needed.
Protect actual later progress. Otherwise prefer keeping a useful backed upper grip and
acquiring the missing one over returning to a repeatedly loaded low or outside corner.
Use two distinct inside points on the same upper lip above the arms, lift the connected
blue together clear of the fists, then deliver it toward the elbows. If exchange is needed
observe independent unloading, a single saved opening, rear exit and top-down re-entry.
A jaw position or nearby yellow sample does not verify a purchase. Recheck both returns,
grip, clearance, motion and settling. Avoid reloading the same low/outer fold. If retaining
a difficult origin, name a changed physical contact or delivery in first_intervention,
the differing cloth response, and why a better-looking origin loses useful evidence.
A failed restore does not disprove the original. If every candidate inherits the obstruction,
compare changing the entry or resetting. Never trade real downstream progress for a label.
"""


def assignment(m, *, handoff=False):
    rows=m.get('lessons') or []
    row=rows[0] if rows and isinstance(rows[0],dict) else {}
    if ((m.get('test') or {}).get('mode')=='adaptive' and row.get('operator_update')
            and row.get('rear_entry') is True and row.get('retain_wrap') is True
            and (row.get('upper_mission')==MISSION or handoff)
            and row.get('exchange_goal') in ('R0','R1')):
        return row['exchange_goal']


def _packet(folder,lane,d):
    if not re.fullmatch(r'[0-9]+-[0-9a-f]+',d['folder']):return
    base=folder/'operator'/d['folder']
    a=c.read(base/'accepted.json')
    if not re.fullmatch('[0-9a-f]+',a['attempt']):return
    p=base/a['attempt']
    r=c.read(p/'receipt.json')
    if (r['status']!='verified' or r['model']!=c.astra.MODEL or r['agent_spawns']
            or r['effort']!='ultra' or a['effort']!='ultra'
            or r['prompt_sha256']!=c.sha(p/'prompt.txt') or a['sha']!=c.sha(p/'response.json')
            or c.read(p/'response.json')!={k:v for k,v in d.items() if k not in ('at','elapsed','folder')}):
        return
    _,p=efficiency._decode((p/'prompt.txt').read_text())
    if p['lane']==lane and p['job']==int(folder.name) and p['step']==d['at']:return p


def _terminal(folder,m,slot):
    """An interrupted terminal save may have no accepted operator turn. Check exact RGB-D."""
    import h5py
    from participant.score_first import hands, operator_sensors, wrist_slot
    from participant.score_first.v9_host import _observation
    from participant.table_pickup_pilot.eval_isaac import RGBD_FIELDS
    from . import upper_hem
    if not all(re.fullmatch('dev18207_[a-f0-9]+',x) for x in (m['run'],slot['root'])):return
    out=folder.parent.parent/m['lane']/'output/rsi50'
    def frame(run,t):
        with h5py.File(out/run/'result/rgbd.hdf5','r') as file:
            if not file.attrs.get('complete'):raise ValueError('Incomplete observation')
            return _observation({k:file[k][t] for k in RGBD_FIELDS})
    root=(m.get('source') or {}).get('root',m['run'])
    if root!=slot['root']:return
    initial=frame(root,0)
    t=slot['at']
    actual=frame(m['run'],t)
    if wrist_slot.obs_hash(actual)!=slot['frame']:return
    p=dict(step=t,stage=slot['stage'],actual=operator_sensors.telemetry(actual,initial),
           closed=actual['gripper_close_command'].tolist())
    p['upper_hem']=upper_hem.Observer().observe(p,actual,hands.estimate_limbs(initial))
    return p


def geometry(p):
    u=p.get('upper_hem') or {}
    if u.get('at')!=p['step']:return
    def point(x):
        xy=[x.get(k) for k in ('inward_mm','normal_mm')]
        if all(type(v) in (int,float) and math.isfinite(v) for v in xy):return xy
    rows=[]
    for j,k in enumerate(('R0','R1')):
        grip=p['closed'][j]
        closed=bool(grip[0] if isinstance(grip,list) else grip)
        jaw=u.get(k) or {}
        a,b=point(jaw),point(jaw.get('yellow') or {})
        if not a:return
        if not closed:where='open'
        elif jaw.get('side')!=('left','right')[j]:where='other_side'
        elif a[1]<=0 or b and b[1]<=0:where='low'
        elif a[0]<=0 or b and b[0]<=0:where='outside'
        elif not b:where='upper_trim_unknown'
        else:where='inside_upper'
        rows.append([where,a,b])
    return rows


def _table(home,m,slots,readings,progress=None):
    lane=m['lane']
    root=home/('parallel' if lane=='B' else '')/'runs'
    groups=defaultdict(list)
    for key,s in slots.items():
        if (s.get('stage') in ('wrists','arms','grasp','sleeves','head','finish','check')
                and all(s.get(k,lane)==lane for k in ('lane','parent_lane'))
                and key==f"{s['id']}@{s['at']}"):
            groups[s['id']].append((key,s))
    probe=(readings.get('transfer_options') or {}).get('current_restore')
    for n,items in groups.items():
        folder=root/f'{n:06d}'
        if not (folder/'upper-hem.jsonl').is_file():continue
        try:
            meta=c.read(folder/'launch.json')
            if meta['id']!=n or n>m['id']:continue
            rows=transfer_portfolio._views(folder,m,meta['run'])
            if not rows:continue
            terminal=c.read(folder/'verified.json')['steps']
            saved={s['at']:s for s in c.read(folder/'checkpoints.json')}
        except nemesis.BAD:continue
        for key,s in items:
            t=s['at']
            if (s!=saved.get(t) or s.get('run')!=meta['run'] or
                    probe and probe['job']==n and (probe['probe_at'] is None or t<probe['probe_at'])):continue
            try:
                if t in rows:p=_packet(folder,lane,rows[t])
                elif t==terminal:p=_terminal(folder,meta,s)
                else:continue
                pair=geometry(p) if p else None
                if pair:
                    d=rows.get(t,{})
                    if progress is not None:
                        event=p.get('elbow_transfer') or {}
                        lower=(event.get('center') or {}).get('lower') or {}
                        if event.get('at')==t:
                            progress[key]=dict(stage=s['stage'],
                                left=(event.get('left') or {}).get('arm'),
                                right=(event.get('right') or {}).get('arm'),
                                lower=None if lower.get('conflict') else lower.get('since'),
                                center=((p.get('bilateral_check') or {}).get('center_exchange') or {}).get('stage'),
                                observed=d.get('goal_delta'))
                    after=min((n for n in rows if n>t),default=None)
                    yield key,pair,d,rows.get(after,{}) if d and not d.get('close_run') else {}
            except nemesis.BAD:continue


def attach(home,m,slots,readings,*,handoff=False):
    from . import post_wrap
    goal=assignment(m,handoff=handoff)
    if not goal:return
    summary=dict(mission=MISSION,exchange_first_if_needed=goal,
        units='R0,R1 each [region,jaw,near yellow]. mm [inward,above forearm]. Positive inside and up. '
              'Candidates only. Null or omitted = unknown. Current run saves require a verified restoration.',
        examples={},both_inside=[],inside_candidates=[],low_or_outside=[],adverse={})
    src=m.get('source') or {}
    if src.get('run')==cross_origin.A036 and m['lane']=='B' and m['id']==50:
        summary['physical_parent_only']=cross_origin.A036_LABEL+' was assigned once. No new foreign restore.'
        try:
            parent,original=cross_origin.a036_source(home,src)
            p=_terminal(parent,c.read(parent/'launch.json'),original)
            if p:summary['parent_only_geometry']=geometry(p)
        except nemesis.BAD:pass
    groups={}
    progress={} if post_wrap.left_priority(m) else None
    for key,pair,d,after in _table(home,m,slots,readings,progress):
        classes=tuple(row[0] for row in pair)
        if 'inside_upper' in classes:summary['inside_candidates'].append(key)
        if classes==('inside_upper','inside_upper'):summary['both_inside'].append(key)
        if any(x in ('low','outside') for x in classes):summary['low_or_outside'].append(key)
        if (key in summary['low_or_outside'] and (after.get('effect') in ('ineffective','blocked','slipped')
                or after.get('goal_delta') in ('regressed','stalled'))):
            summary['adverse'][key]=(d.get('physical_test') or d.get('intent') or '')[:170]
        # Retain a measured example from each distinct tool arrangement.
        if classes not in groups or tuple(map(int,key.split('@')))>tuple(map(int,groups[classes][0].split('@'))):
            groups[classes]=(key,pair)
    summary['examples']={key:pair for key,pair in groups.values()}
    if progress is not None:
        # Preserve the most recent example of each observed phase per run,
        # with a separate sample of retained material. No progress score.
        samples={}
        for key,row in sorted(progress.items(),key=lambda x:tuple(map(int,x[0].split('@')))):
            state=(key.partition('@')[0],row['stage'],row['center'])
            samples[state]=key
            if row['observed'] in ('retained','advanced'):samples[(*state,row['observed'])]=key
        summary['post_transfer']={key:progress[key] for key in dict.fromkeys(samples.values())}
        summary['transfer_comparison']=(
            'Compare one listed post_transfer alternative in origin_review. Prefer retained '
            'material over tool position. Each arm gives upper, lower, blue and stripe mm from '
            'wrist. Lower center is [body,up] since that run’s local anchor. Check corresponding '
            'views, motion and settling. Neither sample nor linked history grants load or release. '
            'Use portfolio.left_priority while the left lags. Move to balance and front feed on '
            'retained progress. Keep the current center grip when confirmed, no duplicate exchange.')
    readings['upper_origins']=summary


def check(answer,readings):
    table=readings.get('upper_origins')
    if not table or (answer.get('research') or {}).get('next_mode') in ('active_test','independent'):return
    key=answer['selected_slot']
    if key=='reset' and answer.get('terminal_dressed'):return
    review=answer['origin_review']
    options=[review[k] for k in ('gain','before','paired') if k in review]+review.get('alternatives',[])
    progress=table.get('post_transfer') or {}
    if progress and not any(x['slot'] in progress for x in options):
        return ('Compare an offered post_transfer origin with observed material progress in '
                'origin_review, including alternatives if needed. Keep the best justified origin.')
    candidates=set(table['both_inside'] or table['inside_candidates'])
    if candidates and not any(x['slot'] in candidates for x in options):
        return 'Compare a local both_inside (else inside_upper) example in the origin options. Retain a better alternative when justified.'
    if key not in table['low_or_outside']:return
    change=review.get('passage_change') or {}
    if key in table['adverse'] or change.get('shared_constraint'):
        old=(readings.get('portfolio') or {}).get('current_strategy') or {}
        previous=(old.get('passage_change') or {}).get('first_intervention')
        first=_words(change.get('first_intervention'))
        rejected=(change.get('retire'),previous,table['adverse'].get(key))
        if not first or first in {_words(x) for x in rejected}:
            return 'This low or outside contact remains unresolved. Specify a changed physical intervention and cloth effect or choose another eligible origin.'
