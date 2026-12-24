"""Public frame geometry for one tool. No command, contact or clearance authority."""
import numpy as np
from participant.score_first import policy

# Same public shaft and wrist mount as participant.score_first.middle.wrist_clearance.
SHAFT = .295358
NEAR = 49.  # XY display / corridor extent, matching actor.guard's arm-axis distance in mm
GUIDE = ('W mm right, front, up. Points jaw, finger origins 0/1, shaft rear, camera. '
         'Rear requires all three front points behind elbows and tool outboard. '
         'High checks the entire tool above both arms. Over_arm is XY proximity. '
         'Above_corridor checks local arm height on descent. Axis distances only. '
         'No proof of torso, back, open pad, cloth or swept-path clearance.')


def _minimum(edges, others):
    """Minimum over continuous segment pairs including parallel and point projections."""
    p, u = edges[:, 0, None], (edges[:, 1]-edges[:, 0])[:, None]
    q, v = others[None, :, 0], (others[:, 1]-others[:, 0])[None]
    def dot(x, y):
        return np.sum(x*y, axis=-1)
    w = p-q
    a, b, c = dot(u,u), dot(u,v), dot(v,v)
    d, e = dot(w,u), dot(w,v)
    def ratio(x,y):
        return np.divide(x,y,out=np.zeros_like(x),where=y>0)
    # Test the four clamped boundaries and the internal closest point.
    det = np.maximum(0., a*c-b*b)
    s = np.clip(ratio(b*e-c*d,det),0,1)
    ss = np.stack((np.zeros_like(s),np.ones_like(s),np.clip(ratio(-d,a),0,1),
                   np.clip(ratio(b-d,a),0,1),s))
    tt = np.clip(ratio(e+b*ss,c),0,1)
    return float(np.linalg.norm(w+ss[...,None]*u-tt[...,None]*v,axis=-1).min())


def _corridor(edges, arms):
    """Compare to both sloping arm axes, clamped at tips and elbows.

    The height difference on a straight tool section is piecewise linear.
    Check its exact breakpoints. Outboard camera and shaft points cannot
    veto descent unless inside the arm envelope or close to it.
    """
    lo,hi = arms[...,0].min()-NEAR,arms[...,0].max()+NEAR
    p = edges[:,0]
    v = edges[:,1]-p
    def cut(i, bounds):
        num = np.asarray(bounds)-p[:,i,None]
        den = v[:,i,None]
        return np.divide(num,den,out=np.zeros_like(num),where=den!=0)
    frac = np.clip(np.column_stack((np.zeros(len(p)),np.ones(len(p)),
                     cut(0,[lo,hi]),cut(1,arms[...,1].ravel()))),0,1)
    points = p[:,None]+frac[...,None]*v[:,None]
    near = (points[...,0]>=lo-1e-8)&(points[...,0]<=hi+1e-8)
    near[:2] = True  # jaw and both fingers, including during the turn
    marks = points[near]
    return min(float(np.min(marks[:,2]-np.interp(marks[:,1],arm[::-1,1],arm[::-1,2])))
               for arm in arms)


def measure(obs, limbs, j, pair=None):
    """Use public base, tool, finger observations and the reset RGB-D landmarks.

    pair is hands.estimate_hands(initial), the same reference as telemetry.
    Without it, label and use a tip/wrist midpoint approximation.
    """
    unknown = dict(valid=False,jaw_W_mm=None,point_W_mm=None,axis_W=None,
            arm_clearance_mm=None,rear_margin_mm=None,outer_margin_mm=None,
            high_margin_mm=None,corridor_margin_mm=None,side=None,
            rear_candidate=False,high_candidate=False,above_corridor=False,
            over_arm=None,guide='Incomplete or inconsistent public geometry. No clearance inference.')
    if not isinstance(j,(int,np.integer)) or isinstance(j,bool) or j not in (0,1):return unknown
    try:
        base, grip, fingers = (np.asarray(obs[k][j],float) for k in
            ('base_pose_world','grasp_pose_base','fingertip_position_base'))
        anchors = np.asarray(limbs,float)
        if anchors.shape!=(2,3,3):return unknown
        palms = anchors[:,:2].mean(1) if pair is None else np.asarray(pair,float)
        if (base.shape!=(7,) or grip.shape!=(7,) or fingers.shape!=(2,3) or palms.shape!=(2,3)
                or not all(np.isfinite(x).all() for x in (base,grip,fingers,palms))
                or any(abs(np.linalg.norm(x[3:])-1)>.001 for x in (base,grip))):return unknown
        gap = np.linalg.norm(fingers[0]-fingers[1])
        if gap<=0:return unknown
        if 'fingertip_origin_distance' in obs:
            spacing = np.asarray(obs['fingertip_origin_distance'],float).reshape(2)
            if not np.isclose(spacing[j],gap,atol=1e-5):return unknown
    except (KeyError,ValueError,TypeError,IndexError,OverflowError):
        return unknown

    right = palms[0]-palms[1]
    right[2] = 0.
    length = np.linalg.norm(right)
    if length<=0:return unknown
    right /= length
    axes = np.column_stack((right,[-right[1],right[0],0.],[0.,0.,1.]))
    def project(xyz):return (xyz-palms.mean(0))@axes*1000
    arms = project(anchors)
    # A mismatched reset pair can put the origin behind both wrists.
    # The observed hand centers must lie between tip and wrist projections.
    centers = project(palms)
    if (np.any(np.diff(arms[...,1],axis=1)>=0) or np.any(arms[0,:,0]<=0)
            or np.any(arms[1,:,0]>=0) or np.any(centers[:,1]>arms[:,0,1])
            or np.any(centers[:,1]<arms[:,1,1])):return unknown
    mount = policy.world(np.array([[-SHAFT,0,0],policy.WRIST[:,3]]),grip)
    tool = project(policy.world(np.vstack((grip[:3],fingers,mount)),base))
    jaw = tool[0]
    edges = tool[[[0,1],[0,2],[0,3],[3,4]]]
    limb_edges = arms[:,[[0,1],[1,2]]].reshape(-1,2,3)
    distance = _minimum(edges,limb_edges)
    projected = _minimum(edges[:,:,:2],limb_edges[:,:,:2])
    rear = arms[:,2,1].min()-tool[:3,1].max()
    outer = max(tool[:,0].min()-arms[...,0].max(),arms[...,0].min()-tool[:,0].max())
    height = tool[:,2].min()-arms[...,2].max()
    margin = _corridor(edges,arms)
    if not np.isfinite([distance,projected,rear,outer,height,margin]).all():return unknown
    def mm(x):return round(float(x),1)
    return dict(valid=True,frame='reset' if pair is not None else 'tip_wrist_estimate',
        side='right' if jaw[0]>0 else 'left' if jaw[0]<0 else None,
        jaw_W_mm=jaw.round(1).tolist(),point_W_mm=tool.round(1).tolist(),
        axis_W=((jaw-tool[3])/(1000*SHAFT)).round(4).tolist(),
        rear_candidate=bool(rear>0 and outer>0),high_candidate=bool(height>0),
        arm_clearance_mm=mm(distance),over_arm=bool(projected<=NEAR),
        above_corridor=bool(margin>0),corridor_margin_mm=mm(margin),
        rear_margin_mm=mm(rear),outer_margin_mm=mm(outer),high_margin_mm=mm(height),
        guide=GUIDE)


# Central exchange only. The actor also enforces this XY limit on commanded motion.
JAW_SEPARATION=105.


def tool_separation(a,b):
    """Distance between the observed two assemblies' modeled axes, not surfaces."""
    if not a.get('valid') or not b.get('valid'):return
    edges=np.array([[0,1],[0,2],[0,3],[3,4]])
    m,n=(np.asarray(g.get('point_W_mm'),float) for g in (a,b))
    if m.shape!=n.shape or m.shape!=(5,3) or not (np.isfinite(m).all() and np.isfinite(n).all()):return
    return round(float(_minimum(m[edges],n[edges])),1)


def center_target(p,g0,g1):
    """Current two-view blue-backed representative, never a saved pose or a closing grant."""
    out=dict(at=p['step'],target_W_mm=None,clear_candidate=False,old_inner=False,
             near_target=False,straddled=False,cameras=[])
    from .upper_hem import (direct_center, center_shift, seat_mode, PATCH,
                            SHIFT_X, SHIFT_MAX, SEAT_X, SEAT_MAX)
    from .upper_hem import left_regrip,left_limit
    left=left_regrip(p)
    if left:out.update(left_regrip=True,left_limit_mm=left_limit(p))
    mode=seat_mode(p)
    if mode:
        out.update(seated_ready=False,max_offset_mm=None,max_depth_mm=None)
        if mode=='unknown':return out
    seated=mode=='open'
    aim_x,max_x=(SEAT_X,SEAT_MAX) if seated else (SHIFT_X,SHIFT_MAX)
    shift=center_shift(p)
    if shift:out.update(shift_target=False,shift_aligned=False)
    gap=tool_separation(g0,g1)
    if gap is None or any(g.get('frame','reset')!='reset' for g in (g0,g1)):return out
    a,b=(np.asarray(g['point_W_mm'],float) for g in (g0,g1))
    u=p.get('upper_hem') or {}
    if u.get('at')!=p['step']:return out
    w=(p.get('actual') or {}).get('wearer') or {}
    wrist=np.asarray(w.get('wrists_right_left_W'),float)
    if wrist.shape!=(2,3) or not np.isfinite(wrist).all() or w.get('source')!='reset':return out
    mid=wrist[:,0].mean()
    if a[0,0]>=mid:return out
    limit=(wrist[0,0]+mid)/2
    direct=shift or direct_center(p)
    if left:
        if mode not in ('closed','open'):return out
        mid=a[0,0]
        limit=left_limit(p) if seated else wrist[0,0]
        if limit<=mid:return out
    choices=[]
    pair=u.get('linked_pair') or {}
    # linked_pair alone lacks the peer XYZ for this specific right-side patch.
    patches=[] if shift or left else [(pair,False)]
    if direct:
        patches.extend((row,True) for row in (u.get('right_candidates') or []))
    for row,local in patches:
        if not isinstance(row,dict):continue
        cam=sorted({k for k in (row.get('cameras') or []) if type(k) is int and 1<=k<=4})
        if len(cam)<2:continue
        try:
            target=np.asarray(row['right_W_mm'],float)
            other=np.asarray(row['peer_W_mm' if local else 'left_W_mm'],float)
        except (KeyError,ValueError,TypeError):continue
        if (target.shape!=(3,) or other.shape!=(3,) or not np.isfinite([target,other]).all()
                or not mid<target[0]<limit):continue
        if local:
            if (type(row.get('samples')) is not int or row['samples']<1
                    or not mid+PATCH<other[0]<limit or target[0]<=mid+PATCH
                    or np.linalg.norm(target-other)>PATCH):continue
            if shift and not left and max(target[0],other[0])>mid+max_x:continue
        elif other[0]>=mid:continue
        item=_evaluate(dict(out),g0,g1,a,b,gap,mid,limit,u,target,cam)
        if not direct:return item
        item['target_source']='right_local' if local else 'linked_pair'
        if local:
            # The second view must also satisfy the geometry gates. A camera
            # match never substitutes for the independent visual assessment.
            check=_evaluate({},g0,g1,a,b,gap,mid,limit,u,other,cam)
            for key in ('clear_candidate','old_inner','near_target','straddled'):
                item[key]=item[key] and check[key]
            item.update(peer_W_mm=other.tolist(),samples=row['samples'])
        # On approach preserve the near contact. At the old bite prefer a
        # distinct safe target. Selection grants no release or closure.
        rank=(item['clear_candidate'],item['near_target'] and item['straddled'],
              item['near_target'],item['old_inner'],not local,
              item.get('samples',0),-item['offset_mm'])
        if shift:
            # The generic 63 mm neighborhood includes the old bite. Enforce
            # a fresh lateral match to BOTH views in addition to all 3D gates.
            x=b[0,0]
            match=max(abs(x-target[0]),abs(x-other[0]))
            aligned=bool(mid+PATCH<x<=mid+max_x and match<=PATCH)
            if left:aligned=bool(mid+PATCH<x<limit and match<=PATCH)
            item.update(shift_target=True,shift_aligned=aligned,
                        near_target=item['near_target'] and aligned)
            if seated:
                # The 63 mm tracking envelope admitted a closure 61 mm above
                # the trim. Check both fresh, blue-backed camera positions
                # against the open jaw before any independent contact review.
                # Once commanded closed, retain normal 3D tracking on lift.
                error=b[0]-np.stack((target,other))
                far=float(np.max(np.linalg.norm(error,axis=1)))
                depth=float(np.max(abs(error[:,2])))
                ready=bool(item['near_target'] and item['straddled'] and
                           item['clear_candidate'] and far<=32. and depth<=30.
                           and min(error[:,2])>=-PATCH)
                item.update(max_offset_mm=round(far,1),max_depth_mm=round(depth,1),
                            seated_ready=ready,near_target=ready)
            aim=mid+aim_x
            miss=max(abs(aim-target[0]),abs(aim-other[0]))
            if left:
                gap_xy=min(np.linalg.norm(a[0,:2]-pt[:2]) for pt in (target,other))
                miss=max(target[0],other[0])+2*max(0,JAW_SEPARATION+PATCH-gap_xy)
            rank=(item['clear_candidate'],item['near_target'] and item['straddled'],
                  -miss,item['samples'],-item['offset_mm'])
        choices.append((rank,item))
    return max(choices,key=lambda x:x[0])[1] if choices else out


def _evaluate(out,g0,g1,a,b,gap,mid,limit,u,target,cam):
    sep=float(np.linalg.norm(a[0,:2]-target[:2]))
    actual=float(np.linalg.norm(a[0,:2]-b[0,:2]))
    arm=min(g0['arm_clearance_mm'],g1['arm_clearance_mm'])
    # The gripper origin is not a pad. The target must also lie between the
    # two finger origins along their observed closing axis. Images settle depth.
    vector=b[2]-b[1]
    between=bool(0<(target-b[1])@vector<vector@vector)
    reach=float(np.linalg.norm(target-b[0]))
    def inside(k):
        row=u.get(k) or {}
        return all((v.get('inward_mm') or 0)>0 and (v.get('normal_mm') or 0)>0
                   for v in (row,row.get('yellow') or {}))
    near=bool(reach<=63. and mid<b[0,0]<limit)
    out.update(target_W_mm=target.tolist(),cameras=cam,projected_xy_mm=round(sep,1),
               jaw_xy_mm=round(actual,1),axis_gap_mm=gap,arm_axis_mm=arm,
               offset_mm=round(reach,1),straddled=between,
               old_inner=bool(not near and inside('R0') and inside('R1') and b[0,0]>target[0]+12.),
               near_target=near,
               clear_candidate=bool(min(actual,sep)>JAW_SEPARATION and min(gap,arm)>NEAR))
    return out
