"""Free-tool route around the back of the wearer. Never grants a grasp or arm load."""
from . import common as c, rear_geometry, center_shift
from .arm_evidence import switches,center_mode,direct_mode,left_regrip,left_patch,HIGH_LEFT_PROBE,LEFT_SITE

GUIDE=('Trace the entire open tool, both pads, camera and housing in two views. Wearer +Y is forward. '
       'Exit toward the BACK of the mannequin via clear space on the same side. Check torso, head, chair, '
       'cloth, tool shaft and other arm. A rear base pose or the tip height alone proves nothing. '
       'Hold the loaded partner fixed. Only manual segments for the free tool. Use stage wrists while '
       'support is unresolved. Do not repeat static inspection. Branch if there is no safe corridor. '
       'Mark rear_seen only at a verified rear staging pose, high_seen only after lifting there on a later '
       'observation. Describe current visual evidence in route_views. Candidates are geometric screens only.')
EXIT=('Withdraw the OPEN tool clear of cloth and arm toward the rear side. Do not lift or aim at yellow '
      'from underneath. Use safe base displacement and heading to unload the housing. A small lowering or '
      'outward retreat can unhook a low tool. Check the actual sweep. Never drag a pad across the arm.')
UP=('Once rear_candidate AND visual rear clearance agree, save and lift outside the arm envelope behind '
    'the wearer. Stay at the rear until the lowest part clears the arms. Do not return through the gap below.')
OVER=('After rear and high verification, enter from ABOVE on the same side, clear of head and hair. '
      'Point the pads down in open space. Descend to ONE distinct position just inside that wrist on '
      'the long upper yellow lip with blue backing. No reach underneath or over the head. Protect grip span. '
      'Report top_target only if the open pads visibly straddle that one upper edge from above. '
      'Require independent support, upper_ready and an isolated saved close. Then test the new grip alone.')
RESTORE=('First test the open restoration. Only the free jaw makes one effective, clear rearward withdrawal '
         'and a neutral settling tail. Leave the loaded jaw motionless. Use wrists and no held, load or release '
         'claim. Check fresh_forearms before worked with arms_retained. Never borrow old approvals.')
LEFT_OVER=('Hold R0 fixed. Move open R1 in the verified overhead corridor, clear of head, hair, '
           'arms and the entire R0 assembly. On the long yellow upper lip choose a live two-view '
           'blue-backed point toward the left hand. {site} '
           'Keep separation and check the full sweep. No reach under the arm or over the head. '
           'Report top_target only when the open pads visibly straddle that edge at depth from above. '
           'Require seated_ready and fresh independent upper_ready. Save and close R1 alone, '
           'settle and test the new purchase. No support follows from an overhead pose.')


def enabled(a,p):
    if getattr(a,'wrist_mode','adaptive')!='adaptive' or not getattr(a,'approach',None):return False
    arm=a.approach.verifier.arm
    if arm.advanced:return False
    if p.get('stage') not in ('check','align','enter','wrists','arms','grasp','sleeves'):return False
    # Start at a paired checkpoint, or at a newly observed paired transition.
    return bool((a.source or {}).get('support') in ('arms','both') or arm.origin is not None or
                any(isinstance(x,dict) and x.get('operator_update') and x.get('rear_entry') for x in a.lessons or ()))


def permitted(g,key):
    return bool(g.get('valid') and g.get(key))


class Route:
    def __init__(self):
        self.reset(None)
        self.pair=None
        self.snapshot=None

    def reset(self,j):
        self.j=j
        self.restored_route=None
        self.rear=self.high=None
        self.phase='withdraw' if j is not None else 'loaded'
        self.invalidated=None
        self.last=None

    def phase_at(self,t,g):
        if self.high is not None or self.restored_route:
            if not permitted(g,'above_corridor'):
                self.invalidated=t
                self.high=self.rear=None
                self.restored_route=None
                self.phase='withdraw'
        elif self.rear is not None and not permitted(g,'rear_candidate'):
            self.rear=None
            self.invalidated=t
            self.phase='withdraw'
        return self.phase

    def prepare(self,a,p,o):
        self.snapshot=None
        if not enabled(a,p):
            self.reset(None)
            return
        opened=[j for j,x in enumerate(p['closed']) if not x[0]]
        j=opened[0] if len(opened)==1 else None
        if j!=self.j:self.reset(j)
        q=dict(at=p['step'],free_tool=None,phase=self.phase,review_ready=False)
        central=center_mode(p)
        if j is not None or central:
            self.pair=getattr(a,'pair',None)
            if self.pair is None:
                from participant.score_first import hands
                self.pair=hands.estimate_hands(a.initial)
        if central:
            pair=[rear_geometry.measure(o,a.limbs,k,self.pair) for k in (0,1)]
            q['center_target']=rear_geometry.center_target(p,*pair)
        if j is not None:
            g=pair[j] if central else rear_geometry.measure(o,a.limbs,j,self.pair)
            if central:g['other_axis_mm']=rear_geometry.tool_separation(*pair)
            if j==1 and p['step']==0 and central and center_shift.active(p):
                self.restored_route=center_shift.resume(a,p,g)
                if self.restored_route:self.phase='approach'
            phase=self.phase_at(p['step'],g)
            if self.restored_route:q['restored_route']=self.restored_route
            q.update(free_tool=f'R{j}',phase=phase,geometry=g,rear_at=self.rear,high_at=self.high,
                     invalidated_at=self.invalidated,review_ready=phase=='approach' and permitted(g,'above_corridor'),
                     guide=GUIDE,sequence=[EXIT,UP,OVER])
            if (p.get('restore_test') or {}).get('arm_probe'):q['restore_priority']=RESTORE
            if central and direct_mode(p) and j==1:
                q['direct_center']=True
            if central:
                q['sequence'][-1]=LEFT_OVER.format(site=LEFT_SITE[p['lane']]) if left_regrip(p) else OVER.replace(
                    'just inside that wrist','right of midline at the live center_target')
                if left_regrip(p) and j==1 and phase=='approach' and q.get('restore_priority'):
                    q['restore_priority']=HIGH_LEFT_PROBE
            self.last=g
        p['rear_route']=q
        self.snapshot=q

    def describe(self,p,schema):
        q=p.get('rear_route')
        if not q:return schema
        if not q['free_tool']:
            q['order']='Re-establish support. Exchange one purchase at a time via rear clearance, outside lift and overhead approach. Keep independent unload checks.'
            if 'center_target' in q:
                q['order']='Protect R0. Only one possible R1 rear exchange for the center mission. Keep effective grips for closed feed or front transfer.'
            return schema
        task={ 'withdraw':EXIT+' '+UP, 'raise':UP+' '+OVER, 'approach':OVER }[q['phase']]
        left='center_target' in q and left_regrip(p)
        if left and q['phase']=='approach':task=LEFT_OVER.format(site=LEFT_SITE[p['lane']])
        elif 'center_target' in q:task=task.replace('just inside that wrist','right of midline at the live center_target')
        if q.get('restore_priority'):task=RESTORE+' '+EXIT
        if q.get('direct_center'):
            last=(p.get('bilateral_check') or {}).get('last_release') or {}
            q['checked_release']=not last or bool(last.get('detached') and last.get('separation_observed'))
            q['restore_ready']=bool((p.get('restore_test') or {}).get('fresh_forearms'))
            if not q['checked_release']:
                task='Stay neutral until actual R1 separation and both returns are independently visible. Reinspect settling or branch.'
            elif q['phase']=='withdraw':
                if q.get('restore_priority') and not q['restore_ready']:
                    task=RESTORE+' Use a useful manual rearward and outward stroke with a neutral tail. '+EXIT
                else:
                    task=EXIT+' Use actual R1 travel, finish the clear outward and rear exit in one safe stroke if possible. '+UP
            elif left:
                task=HIGH_LEFT_PROBE if q.get('restore_priority') else LEFT_OVER.format(site=LEFT_SITE[p['lane']])
            else:
                task+=' Keep R0 still. Use meaningful clear travel with a neutral tail. A local two-view right-of-center backed lip can qualify. Check both returns before closing.'
        if (center_shift.active(p) and q['phase']=='approach' and q['free_tool']=='R1'
                and (not left or q.get('checked_release'))):
            task=center_shift.instructions(p)
            if q.get('restore_priority'):q['restore_priority']=task
        q['now']=task
        if 'upper_test' in p:p['upper_test'].update(focus=q['phase'],next_check=task)
        return c.fields(**schema['properties'],rear_seen=c.BOOL,high_seen=c.BOOL,top_target=c.BOOL,route_views=c.TEXT)

    def check(self,d,p):
        if d.get('close_run'):return
        q=p.get('rear_route')
        if not q or not q['free_tool']:return
        j=self.j
        g=q['geometry']
        closed=[bool(x[0]) for x in p['closed']]
        acts=set(switches(d,closed))
        if not d.get('route_views','').strip():return 'Give current pad, housing and arm evidence or identify occlusions in route_views.'
        if (d.get('jaw_goal_W_mm') or d.get('use_pickup_transport') or d.get('lift_probe')
                or any(d.get('r0_feed_W_mm_roll_deg') or [])):
            return 'Only manual segments during open-tool routing. Keep the supporting tool stationary.'
        if any(any(s['robots'][1-j]) for s in d.get('segments',())):
            return 'Protect the supporting tool. Send a zero action row for it.'
        if q.get('direct_center') and not q.get('checked_release') and any(
                any(s['robots'][j]) for s in d.get('segments',())):
            return 'Keep both stationary until separation and two retained wraps have been inspected.'
        if center_shift.active(p):
            issue=center_shift.check(d,p,acts)
            if issue:return issue
        if acts:
            if 'center_target' in q:
                goal=q['center_target']
                if left_regrip(p) and not left_patch(goal,p['lane'],closing=True):
                    return 'Require two current views of the backed lip at R1 pad depth. '+LEFT_SITE[p['lane']]
                if j!=1 or not all(goal.get(k) for k in ('clear_candidate','near_target','straddled')):
                    return 'Need a live, clear, straddled central upper R1 target. Do not close on the old fold.'
            if (acts!={(j,'close')} or not q['review_ready'] or not d.get('top_target')
                    or not permitted(g,'above_corridor') or not d.get('save')
                    or (p.get('restore_test') or {}).get('arm_probe')):
                return 'No closing before rear clearance, later overhead lift, above-arm arrival and separate upper target proof.'
            if any(any(r[:8]) for s in d['segments'] for r in s['robots']):
                return 'Close alone at the current verified target. No reaching while closing.'
        if q['phase']=='withdraw' and not self.can_raise(d,q):
            if any(s['robots'][j][3]>0 for s in d.get('segments',())):
                return 'Finish rear withdrawal before lifting. No upward lift command from under the arm.'
        if d.get('stage') not in ('wrists','check') and not d.get('arms_bearing'):
            return 'Use wrists without a support claim while routing the free tool.'
        if (p.get('restore_test') or {}).get('arm_probe') and d.get('restore_action')!='worked':
            if d.get('arms_bearing') or d.get('bilateral_now'):return RESTORE

    def can_raise(self,d,q):
        restored=(q.get('direct_center') and q.get('restore_ready') and d.get('restore_action')=='worked'
                  and d.get('restore_grips')=='arms_retained')
        return (d.get('rear_seen') and permitted(q['geometry'],'rear_candidate')
                and (not q.get('direct_center') or q.get('checked_release'))
                and (not q.get('restore_priority') or restored))

    def record(self,a,d,p):
        q=p.get('rear_route')
        if not q:return
        before=self.phase
        if not d.get('close_run') and self.j is not None:
            if self.phase=='withdraw' and self.can_raise(d,q):
                self.phase='raise'
                self.rear=q['at']
            elif (self.phase=='raise' and self.rear<q['at'] and d.get('high_seen') and d.get('rear_seen')
                    and permitted(q['geometry'],'high_candidate') and permitted(q['geometry'],'rear_candidate')
                    and permitted(q['geometry'],'above_corridor')):
                self.phase='approach'
                self.high=q['at']
        if center_shift.active(p):
            c.add(a.folder/'center-shift.jsonl',dict(at=q['at'],phase=before,
                route=q.get('restored_route'),target=q.get('center_target'),
                jaw=(q.get('geometry') or {}).get('jaw_W_mm'),close=d.get('top_target',False),
                intent=d.get('intent')))
        c.add(a.folder/'rear-route.jsonl',dict(at=q['at'],tool=q['free_tool'],phase=before,
              next_phase=self.phase,geometry=q.get('geometry'),rear_at=self.rear,high_at=self.high,
              invalidated_at=self.invalidated,views=d.get('route_views',''),target=d.get('top_target',False)))
        return self.phase!=before

    def guard(self,i,o,limbs,action):
        # Observe each live tick. An intermediate dip invalidates the entry even if the end pose is high.
        if not self.snapshot or self.j is None:return
        j=self.j
        if bool(o['gripper_close_command'][j][0]):return
        g=rear_geometry.measure(o,limbs,j,self.pair)
        phase=self.phase
        self.phase_at(i,g)
        prior=self.last
        self.last=g
        a=action[j]
        if 'center_target' in self.snapshot:
            g['other_axis_mm']=gap=rear_geometry.tool_separation(g,rear_geometry.measure(o,limbs,1-j,self.pair))
            prev=(prior or {}).get('other_axis_mm')
            if any(a[:8]) and (gap is None or gap<rear_geometry.NEAR and (prev is None or gap<prev-.1)):
                return 'Other assembly approaching or unseen. Protect R0. Replan the R1 sweep.'
        if self.phase!=phase:return 'Lost verified rear or overhead path. Withdraw clear and reassess before re-entry.'
        if not any(a):return
        if a[8]>.5 and (phase!='approach' or not permitted(g,'above_corridor')):
            return 'No closing during rear withdrawal or lift.'
        if phase=='withdraw' and a[3]>0:return 'No lifting from under the arm. Clear the rear first.'
        if not g.get('valid') and any(a[:8]):return 'Missing arm geometry. Observe or change the origin.'
        gap=g.get('arm_clearance_mm')
        previous=(prior or {}).get('arm_clearance_mm')
        if (gap is not None and previous is not None and gap<49 and gap<previous-.1 and any(a[:8])):
            return 'Tool assembly approaching arm axis. Redesign from the actual clearance.'
