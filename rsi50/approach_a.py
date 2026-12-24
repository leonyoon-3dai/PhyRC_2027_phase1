"""Evidence and recovery for both Ultra lanes. Uses public observations only."""
from . import hem_watch, single_support, progress_watch
from .common import add,fields,TEXT,BOOL
from .restore_policy import multiple_moves

RULES = """
Live review for both lanes: opening_watch tracks visible paired lips near each hand. Its reference
is the last useful local image_step for that side, not a label of support. Compare
the SAME two lips around the fingertip in that image, the latest frames and NOW.
Use observed changes between cloth, jaw and tip, not tool spread, time or hand visibility.
progress_watch projects actual R0,R1 jaws and measured edges onto each tip-to-wrist
axis in mm. Zero is the tip. Positive points toward the wrist. A sample can switch
folds. Confirm the SAME fabric in both images. Compare local recovery to the
furthest observed lower edge and the earlier usable opening separately. A near-hand
reference need not regain the free-space width. Neither proves safe passage.
If branch_review is true, compare an earlier offered state and a physically distinct
test with continued local motion. Protect useful progress and productive settling.
On restore check physical grip, slack and direction again before trusting the method.
If a lip recedes or the gap collapses, cancel insertion. Missing depth can be occlusion.
Protect any credible wrap, regain visibility, reorient or reopen while keeping both grips.
If opening_response is requested, describe the changed physical cause or what is still
settling, give aperture_evidence from the views and use one movement with optional neutral settling, then reobserve.
Set crossing_fold only for passage toward or over the tip through the disputed opening.
For that move, show both views of the same gap and clearance in aperture_evidence and
set passage_visible. Never drive into a closed sheet. A low coupled scoop is possible
when actual clearance and motion agree. Choose an earlier useful branch when tool motion
does not carry the cloth and no new local mechanism remains. Don't oscillate.
A new or challenged held claim will be checked separately, even for a single wrist.
Require a continuous loop in one view corroborated in a second, retained through actual
opposite jaw travel and subsequent settling. If uncertain protect it, call it enveloped
or unknown and plan a discriminating test. Report lost if the loop slips off.
"""

class Approach:
    def __init__(self, folder):
        self.folder=folder
        self.watch=hem_watch.Watch()
        self.progress=progress_watch.Watch()
        self.verifier=single_support.Verifier(folder,paired=True)
        self.images={}
        self.unresolved=set()

    def observe(self,i,obs,jaw,limbs,stage,held):
        event=self.watch.observe(i,obs,jaw,limbs,stage,held)
        self.verifier.limbs=limbs
        self.verifier.sections=self.watch.sections
        self.verifier.observe(i,obs,jaw,stage)
        for side,hand in self.watch.hands.items():
            if hand.last==i:
                self.images[side]=(i,obs['rgb'].copy())
        prior=self.unresolved
        self.unresolved={side for side,h in self.watch.hands.items() if h.risk and
                         side!=held and held not in ('both','arms')}
        if event or prior!=self.unresolved:
            add(self.folder/'opening-alerts.jsonl',dict(at=i,stage=stage,event=event,
                unresolved=sorted(self.unresolved),watch=self.watch.packet()))
        if self.unresolved and (event or self.unresolved-prior):
            return event or 'Recheck opening after change of support. Protect both grips.'

    def references(self,i,images,indices):
        for tick,rgb in self.images.values():
            if tick<i:
                images[tick]=rgb
                indices=sorted(set(indices)|{tick})
        return indices

    def prepare(self,packet,schema):
        packet.update(opening_watch=self.watch.packet(),unresolved_opening=sorted(self.unresolved),
                      single_support=self.verifier.packet())
        packet['progress_watch']=self.progress.observe(packet)
        # A close tilted opening can replace the old free-space image without
        # granting clearance to insert. Keep the existing movement guard when
        # the current depth probe cannot corroborate the local view.
        wearer=(packet.get('actual') or {}).get('wearer') or {}
        slot=wearer.get('yellow_slot') or {}
        near=[side for side,h in self.watch.hands.items() if h.near
              and side not in self.verifier.confirmed and not h.risk
              and packet.get('stage') in ('check','align','enter','wrists')
              and not (slot.get('nearest_tip')==side and slot.get('depth_probe_clear'))]
        if near:packet['recheck_near_clearance']=near
        if not self.unresolved and not near:return schema
        return fields(**schema['properties'],opening_response=TEXT,aperture_evidence=TEXT,
                      crossing_fold=BOOL,passage_visible=BOOL)

    def check(self,i,d,packet,shots):
        if (self.unresolved or packet.get('recheck_near_clearance')) and not d['close_run']:
            if d['use_pickup_transport'] or not d['segments'] or (len(d['segments'])>1 and multiple_moves(d['segments'])):
                return 'Opening in doubt. Use one manual protection, observation or recovery segment, then recheck.'
            if not d['opening_response'].strip() or not d['aperture_evidence'].strip():
                return 'Describe the lip evidence or occlusion and how this action will resolve it.'
            if d['crossing_fold'] and not d['passage_visible']:
                return 'Do not insert through an unverified opening. Reobserve, reshape or change strategy.'
        return self.verifier.check(i,d,packet,shots)


def validate_support(job,trace,decisions):
    """For each accepted held statement verify the latest independent evidence and provenance."""
    import h5py
    import numpy as np
    from PIL import Image
    from . import actor,common as c,arm_evidence as ae

    launch=c.read(job/'launch.json',{})
    transfer=launch.get('revision') in ('transfer-v20','passage-v21','forearm-v22','upper-v23','rear-v24')
    origin=None
    from . import wrap_continuity as wc
    continuity=wc.enabled(launch.get('lessons'),(launch.get('test') or {}).get('mode'))
    coverage={}
    prior=None
    advanced=False
    events=iter(c.lines(job/'single-support.jsonl'))
    event=next(events,None)
    active={}
    verified=set()

    def require(condition):
        if not condition:
            raise ValueError('Missing or inconsistent support audit')

    with h5py.File(trace,'r') as f:
        for d in decisions:
            now=d['at']
            if now==0 and d.get('release_observation')=='clear':
                from . import direct_open
                require(direct_open.audit(job,launch,d,f))
                origin=now
            if (ae.working_mode(launch) and not d.get('close_run') and not d.get('arms_bearing')
                    and not bool(f['gripper_close_command'][now][1][0])
                    and any(s['robots'][1][8]>.5 for s in d.get('segments',()))):
                # Selected frames can start after the earlier release/restore views.
                # The verified physical origin bounds both parts of the audit.
                require(origin is not None and origin<now and not coverage.get('exposed') and ae.unclaimed(d))
                ae.validate(job,f,d,origin,working_close=True)
            if continuity and 'wrap_test' in d:
                require(not wc.check(d,{'wrap_context':{'audit':True}}))
                # Only a start of an observation window. Every grant below
                # still requires the independent report and raw frame audit.
                if (origin is None and prior and prior.get('effect')!='slipped'
                        and set(coverage.get('protected',()))==set(wc.SIDES)
                        and not coverage.get('exposed') and prior['at']<now
                        and np.all(f['gripper_close_command'][prior['at']:now+1])):
                    origin=prior['at']
                coverage=wc.next_state(coverage,d,now)
                prior=d
            arm=set()
            restored=d.get('restore_grips')=='arms_retained'
            if restored:
                require(transfer and d.get('restore_action')=='worked' and launch.get('source'))
                probe=c.read(job/'probe.json')
                ae.validate_restore(job,probe,d)
                ae.validate(job,f,d,probe['at'],restore=True)
                origin=probe['at']
                advanced=True
            while event is not None and event['at']<=now:
                side=event['side']
                if event['verdict']=='confirmed':
                    if event.get('basis')=='forearms':
                        require(transfer and event['at']==now and event['folder']==f'{now:07d}-forearms'
                                and side in single_support.SIDES and side not in arm)
                        arm.add(side)
                    else:
                        require(event['at']==now and event['folder']==f'{now:07d}-{side}')
                    active[side]=now
                else:
                    active.pop(side,None)
                event=next(events,None)
            if arm or (transfer and d.get('arms_bearing')):
                require(arm==set(single_support.SIDES) and origin is not None and origin<now and not restored)
                ae.validate(job,f,d,origin)
                advanced=True
                verified.update((now,s) for s in arm)
            elif transfer and d.get('bilateral_now'):
                require(not advanced and all(d.get(s+'_state')=='held' for s in single_support.SIDES))
                if origin is None:origin=now
            elif advanced:require(all(d.get(s+'_state')!='held' for s in single_support.SIDES))
            if d.get('effect')=='slipped' or any(d.get(s+'_state')=='lost' for s in single_support.SIDES):
                origin=now if advanced else None
            for side in single_support.SIDES:
                if d[side+'_state']!='held':
                    active.pop(side,None)
                    continue
                require(side in active)
                at=active[side]
                if (at,side) in verified:continue
                folder=job/'single-support'/f'{at:07d}-{side}'
                audit=c.read(folder/'audit.json')
                accepted=c.read(folder/'accepted.json')
                dst=folder/accepted['attempt']
                rec=c.read(dst/'receipt.json')
                require(rec['status']=='verified' and rec['model']==c.astra.MODEL and rec['agent_spawns']==0
                    and accepted['effort']==rec['effort']=='ultra' and accepted==audit['accepted']
                    and c.sha(dst/'response.json')==accepted['sha'] and c.sha(dst/'prompt.txt')==rec['prompt_sha256']
                    and audit['report']==c.read(dst/'response.json') and audit['confirmed'] and audit.get('geometry')
                    and audit['side']==side and audit['now']==at)
                view=c.json.loads((dst/'prompt.txt').read_text().split('\nSINGLE_WRIST_INPUT\n',1)[1])
                require(all(view[k]==audit[k] for k in ('side','now','frames')))
                positions={}
                jaw_origin=None
                for row in audit['frames']:
                    t=row['at']
                    require(0<=t<=at and (not positions or max(positions)<t))
                    obs=actor.frames(f,t)
                    pos=np.asarray(actor.jaws(obs),dtype=float)
                    if jaw_origin is None:jaw_origin=pos
                    positions[t]=(pos-jaw_origin)*1000
                    path=folder/f'{t}.png'
                    require(np.allclose(positions[t],row['R0_R1_mm'],rtol=0,atol=1e-5)
                            and c.sha(path)==audit['images'][path.name])
                    with Image.open(path) as image:
                        require(np.array_equal(np.asarray(image),c.canvas(obs['rgb'])))
                require(at in positions and not single_support._validate(at,side,positions,audit['report']))
                verified.add((at,side))
    return len(verified)
