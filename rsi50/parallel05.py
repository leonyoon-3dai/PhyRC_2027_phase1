"""Use a completed parallel turn to reach the low V9 presentation in closed loop."""
from types import SimpleNamespace
import numpy as np
from wrist_control import hands, policy, transfer, forearm_review, trajectory_refs
from wrist_control.recovery_entry import RecoveryPolicy
from wrist_control.presentation_entry import APPROACH, _wrap

UP=np.array([0.,0.,1.])

def reference(pos,yaw,q,paired=False):
    """First make a useful compensated test. Then join the recorded *poses* in hand coordinates."""
    probe=pos.copy()
    probe[:,0]+=[.004,-.004]
    if paired:
        # A005@89 already has opposing headings. Probe the SAME synchronized
        # descent we intend to use, without another turn or a raised R1.
        probe[:,2]-=.016
        yield 'paired_probe',probe,yaw.copy(),q[:,[1,3,4]].copy()
        route=(('paired_lower',APPROACH[-1]),('parallel_pocket',trajectory_refs.LEFT[0][1:]))
    else:
        yield 'parallel_probe',probe,yaw+np.deg2rad([4.,-4.]),q[:,[1,3,4]].copy()
        route=(('parallel_spread',APPROACH[-2]),('low_presentation',APPROACH[-1]),
               ('parallel_pocket',trajectory_refs.LEFT[0][1:]))
    # Final two free-space poses are shared with the unmodified S02 presentation.
    reach=.48-.1709-.295358*np.cos(.22)
    for name,(left,right,headings,rolls) in route:
        yield name,.001*np.array([left,right]),np.deg2rad(headings),np.column_stack((
                np.full(2,reach),np.full(2,.22),np.deg2rad(rolls)))

class Pivot:
    """Synchronize translation, opposed yaw, retraction, pitch and counter-roll."""
    def __init__(self,axes,tip,paired=False):
        self.axes=axes
        self.tip=tip
        self.paired=paired
        self.path=None
        self.leg=None

    def waypoints(self,pos,yaw,q):
        return reference(pos,yaw,q,self.paired)

    def step(self,o,g):
        bases=o['base_pose_world']
        q=o['controller_target'].astype(float)
        pos=(g-self.tip)@self.axes
        heading=np.stack([policy.rot(b)[:,0] for b in bases])@self.axes
        yaw=np.arctan2(heading[:,1],heading[:,0])
        actual=q[:,[1,3,4]]
        if self.path is None:
            self.path=self.waypoints(pos,yaw,q)
            self.count=0
            self.p=pos.copy()
            self.y=yaw.copy()
            self.j=actual.copy()
        if not self.count and (self.leg is None or (
                np.max(np.linalg.norm(pos-self.p,axis=1))<.009 and
                np.max(abs(_wrap(self.y-yaw)))<.035 and np.max(abs(self.j-actual))<.018)):
            waypoint=next(self.path,None)
            if waypoint is None:return None
            self.leg,self.dest,self.theta,self.joints=waypoint
            distance=max(np.linalg.norm(self.dest-self.p,axis=1))
            travel=max(distance/.16,max(abs(_wrap(self.theta-self.y)))/.44,
                       np.max(abs(self.dest[:,2]-self.p[:,2]))/.094,
                       np.max(abs(self.joints-self.j)/np.array([.052,.24,.36])))
            self.count=max(1,int(np.ceil(20*travel)))
        # Freeze the shared trajectory parameter if either tool falls behind.
        tracking=(np.max(np.linalg.norm(self.p-pos,axis=1))<.024 and
                  np.max(abs(_wrap(self.y-yaw)))<.09)
        if self.count and tracking:
            dp=(self.dest-self.p)/self.count
            dy=_wrap(self.theta-self.y)/self.count
            self.j+=(self.joints-self.j)/self.count
            self.count-=1
        else:dp,dy=np.zeros_like(pos),np.zeros(2)
        v=20*dp+3.4*(self.p-pos)
        omega=np.clip(20*dy+3*_wrap(self.y-yaw),-.52,.52)
        self.p+=dp
        self.y+=dy
        a=np.zeros((2,9),np.float32)
        for k,b in enumerate(bases):
            local=v[k]@self.axes.T@policy.rot(b)
            x,y=o['grasp_pose_base'][k,:2]
            # Invert the same published linkage as S02, accounting for the
            # change of horizontal reach and vertical offset during pitch.
            arm,pitch,roll=self.j[k]
            prev=q[k]
            dx=arm-prev[1]+.295358*(np.cos(pitch)-np.cos(prev[3]))
            dz=v[k,2]/20+.295358*(np.sin(pitch)-np.sin(prev[3]))
            a[k,:2]=(local[:2]+omega[k]*np.array([y,-x])-[20*dx,0])/.616
            a[k,2]=omega[k]/2.86
            a[k,3]=(np.clip(prev[0]+dz,0.,1.20)-prev[0])/.077
            a[k,4]=(arm-prev[1])/.0605
            a[k,5:8]=np.array([-prev[2],pitch-prev[3],roll-prev[4]])/.275
            a[k,8]=1
        return np.clip(a,-1,1)

class CompactPivot(Pivot):
    """Move the hem midpoint and turn the pair in one sweep, then open the bases.

    All coordinates are reconstructed from the uncovered fingertips and live jaws.
    A001's route stopped too close to the hands. Finish in the A002 free-space
    posture, spread around the jaws as in A005, then reuse A006's paired entry.
    """
    def waypoints(self,pos,yaw,q):
        tips=(self.tip-self.tip.mean(0))@self.axes
        centered=pos+tips
        center=centered.mean(0)
        delta=centered[1]-centered[0]
        angle=np.arctan2(delta[1],delta[0])
        width=np.linalg.norm(delta[:2])
        joints=q[:,[1,3,4]].copy()
        # Withdraw slightly and introduce opposite yaw. The resulting base
        # clearance allows a coordinated turn without stretching the hem.
        spacing=np.deg2rad([5.,-5.])
        initial=center[:2]+np.array([-.018,-.040])
        heading=yaw+spacing
        yield 'carry_space',pos+[-.018,-.040,0.],heading,joints
        # Subdivide the turn so that endpoint interpolation cannot collapse
        # the pocket. The shared parameter advances only with both tools.
        n=max(1,int(np.ceil(angle/np.deg2rad(9.))))
        for u in np.linspace(0.,1.,n+1)[1:]:
            theta=angle*(1-u)
            mid=initial*(1-u)+u*np.array([0.,.272])
            # The first half crosses free space faster. Keep both jaws away
            # from the fingertips throughout, even before they swap sides.
            mid[0]-=.070*np.sin(np.pi*u)
            mid[1]-=.140*np.sin(np.pi*u)
            d=width*np.array([np.cos(theta),np.sin(theta)])
            mid[1]=max(mid[1],.24+abs(d[1])*.5)
            goal=centered.copy()
            goal[:,:2]=mid+np.outer([-.5,.5],d)
            heading=yaw*(1-u)+u*(-np.pi/2)+spacing
            yield 'carry_arc',goal-tips,heading,joints
        # Oppose the bases while supplying slack at both corners. A reduced
        # span is safe here because rotation is compensated at each live jaw.
        goal=goal.copy()
        goal[:,0]=np.array([-.5,.5])*min(width,.386)
        goal[:,1]=[.272,.256]
        yield 'parallel_spread',goal-tips,np.array([0.,-np.pi]),joints
        # Recompute the descent probe from the actual post-spread geometry.
        yield from reference(self.current_pos,self.current_yaw,self.current_q,paired=True)

    def step(self,o,g):
        self.current_pos=(g-self.tip)@self.axes
        h=np.stack([policy.rot(b)[:,0] for b in o['base_pose_world']])@self.axes
        self.current_yaw=np.arctan2(h[:,1],h[:,0])
        self.current_q=o['controller_target'].astype(float)
        return super().step(o,g)

class ShortCarry(RecoveryPolicy):
    """Keep S02 intact through lift/clear and resume its own live wrist stack."""
    def reset(self):
        super().reset()
        self.pivot=None
        self.transport='compact'
        self.interrupt=None

    def __call__(self,o):
        h=self.approach
        if self.entry is not None or self.transport!='compact':
            return super().__call__(o)
        if self.pivot is None:
            if not h.route or h.index>=len(h.route) or h.route[h.index][0]!='carry':
                return super().__call__(o)
            # The shortcut is applicable only after the original clear
            # waypoint and a positive V-up observation. Keep S02 otherwise.
            if self.limbs is None or h.hands is None or not h.neck_up or h.paused:
                self.transport='reference_fallback'
                return super().__call__(o)
            front=np.cross(h.hands[1]-h.hands[0],UP)
            front/=np.linalg.norm(front)
            axes=np.column_stack((np.cross(front,UP),front,UP))
            g=transfer.grasp_positions(o,policy)
            delta=(g[1]-g[0])@axes
            headings=np.stack([policy.rot(b)[:,0] for b in o['base_pose_world']])@axes
            if (not np.isfinite(axes).all() or delta[0]>=0 or delta[1]<=0
                    or np.any(headings[:,1]<=0) or not np.all(o['gripper_close_command'])):
                self.transport='reference_fallback'
                return super().__call__(o)
            self.pivot=CompactPivot(axes,self.limbs[::-1,0])
            self.turn=SimpleNamespace(front=front,flip=True,remaining=0)
        self.support.observe(o,self.tick)
        g=transfer.grasp_positions(o,policy)
        pivot=self.pivot
        if not np.all(o['gripper_close_command']) or any(
                o['fingertip_origin_distance'][j,0]<.047 and not policy.follows(o,j)
                for j in range(2)):
            self.interrupt='Possible grip loss during compact carry. Inspect both corners before moving.'
        if pivot.leg in ('parallel_spread','paired_probe','paired_lower','parallel_pocket') and (
                (g[1]-g[0])@pivot.axes[:,0]<=0):
            self.interrupt='Unexpected corner order after the turn. Check actual grip and unwind in free space.'
        a=np.zeros((2,9),np.float32) if self.interrupt else pivot.step(o,g)
        if a is None:
            self.support.depth.cameras=((2,4),(1,3))
            self.entry=self._new_entry(h.hands,self.limbs,self.turn.front,policy)
            a=self.entry.step(o,g,self.support)
            self.previous=self.entry.phase
        else:
            self.previous=pivot.leg or 'carry_space'
            self.evidence.observe(self.support)
        self.tick+=1
        return np.asarray(a,np.float32)

class Parallel(RecoveryPolicy):
    def __init__(self,model,initial,paired=False):
        super().__init__(model=model)
        pair=hands.estimate_hands(initial)
        self.limbs=hands.estimate_limbs(initial)
        if pair is None or self.limbs is None:raise ValueError('Missing reset hand geometry')
        front=np.cross(pair[1]-pair[0],UP)
        front/=np.linalg.norm(front)
        axes=np.column_stack((np.cross(front,UP),front,UP))
        self.support.axis=axes[:,0]
        self.support.depth._axes=[forearm_review._axis(limb) for limb in self.limbs]
        self.support.depth.cameras=((2,4),(1,3))
        self.turn=SimpleNamespace(front=front,flip=True,remaining=0)
        self.approach.hands=pair
        self.pivot=Pivot(axes,self.limbs[::-1,0],paired)
        self.interrupt=None

    def __call__(self,o):
        if self.entry is not None:return super().__call__(o)
        self.support.observe(o,self.tick)
        g=transfer.grasp_positions(o,policy)
        if (g[1]-g[0])@self.support.axis<=0 or not np.all(o['gripper_close_command']):
            self.interrupt='grip loss or changed corner order, verify the live layers'
            self.previous='parallel_probe'
            self.tick+=1
            return np.zeros((2,9),np.float32)
        a=self.pivot.step(o,g)
        if a is None:
            self.entry=self._new_entry(self.approach.hands,self.limbs,self.turn.front,policy)
            a=self.entry.step(o,g,self.support)
            self.previous=self.entry.phase
        else:
            self.previous=self.pivot.leg
            self.evidence.observe(self.support)
        self.tick+=1
        return np.asarray(a,np.float32)
