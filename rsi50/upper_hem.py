"""Public wearer-frame measurements for upper hem inspection. No controller authority."""
from itertools import combinations
import math

import numpy as np
from scipy.spatial import cKDTree
from scipy.sparse.csgraph import connected_components

from participant.score_first import policy

STAGES=('check','align','enter','wrists','arms','grasp','sleeves','head','finish')
GUIDE=('mm. Side is the wrist on this lateral half. inward + from wrist toward center, normal + above '
       'sloping forearm, along + elbowward. Yellow is visible trim near a tool. linked_pair is a '
       'two-view upper yellow path between wrists with nearby blue at each point. upper_span is '
       'a visible segment lacking paired blue confirmation. Neither is a target. '
       'rise is actual W height change. blue_rise compares blue height in shared XY cells, blue_change '
       'is axial front travel. Compare to previous_at. Positive signs include drift. Check folds in images. '
       'Null is unresolved. No same-layer, grasp, load, clearance or release proof.')
# Sensor sampling only: 12 mm local support follows hand_evidence._nearest,
# 63 mm tool neighborhood follows operator_sensors._wrist. Never motion criteria.
PATCH=12.
LOCAL=63.
# Optional A aim relative to wrist midline. It never supplies XYZ in a blind area.
SHIFT_X=35.
SHIFT_MAX=SHIFT_X+PATCH
# Optional B landing on the narrower inboard part of the upper trim.
SEAT_X=19.
SEAT_MAX=30.
SIDES=('right','left')


def _array(data,shape):
    a=np.asarray(data,dtype=float)
    return a if a.shape==shape and np.isfinite(a).all() else None


def _r(x):
    return round(float(x),1)


def _frame(w):
    wrists=_array(w.get('wrists_right_left_W'),(2,3))
    elbows=_array(w.get('elbows_right_left_W'),(2,3))
    jaws=_array(w.get('jaw_W'),(2,3))
    if wrists is None or elbows is None or jaws is None or wrists[0,0]<=wrists[1,0]:return
    along=elbows-wrists
    length=np.linalg.norm(along,axis=1)
    if np.any(length==0):return
    along/=length[:,None]
    normal=np.cross(along,np.cross([0,0,1],along))
    norm=np.linalg.norm(normal,axis=1)
    if np.any(norm==0):return
    return wrists,along,normal/norm[:,None],jaws


def _projector(w,limbs,frame):
    """Register public world clouds by the same reset wrists as telemetry, with no new scale."""
    limbs=_array(limbs,(2,3,3))
    if limbs is None:return
    wrists=frame[0]
    ref=limbs[:,1]*1000
    a,b=ref[0]-ref[1],wrists[0]-wrists[1]
    angle=math.atan2(b[1],b[0])-math.atan2(a[1],a[0])
    c,s=math.cos(angle),math.sin(angle)
    rot=np.array([[c,s,0],[-s,c,0],[0,0,1]])
    origin=ref.mean(axis=0)
    center=wrists.mean(axis=0)
    def project(xyz):
        return (xyz*1000-origin)@rot+center
    # Reject incompatible or stale limb frames. Telemetry is rounded to .1 mm.
    if (np.max(abs(project(limbs[:,1])-wrists))>1 or
        np.max(abs(project(limbs[:,2])-w['elbows_right_left_W']))>1):return
    return project


def _views(obs,project):
    if not project or obs is None or not all(k in obs for k in ('rgb','depth','depth_valid','base_pose_world')):return {}
    views={}
    for cam in (1,2,3,4):
        robot=(cam-1)%2
        poses=[obs['base_pose_world'][robot]]
        if cam<3:
            if 'grasp_pose_base' not in obs:continue
            poses.append(obs['grasp_pose_base'][robot])
        if any(not np.isfinite(p).all() or abs(np.linalg.norm(p[3:])-1)>.001 for p in poses):continue
        blue,yellow,_=policy.colors(obs,cam)
        z=obs['depth'][cam,...,0]
        valid=(z>.05)&(z<3)
        views[cam]=tuple(project(policy.cloud(obs,cam,mask & valid)) for mask in (yellow,blue))
    return views


def _position(point,idx,frame):
    wrists,along,normal,_=frame
    diff=point-wrists[idx]
    return dict(inward_mm=_r(diff[0]*(1 if idx else -1)),
                normal_mm=_r(diff@normal[idx]),along_mm=_r(diff@along[idx]))


def _near_yellow(views,j,jaw,idx,frame):
    # Keep the nearest dense measured sample. Averaging separated patches at
    # the two fingers would fabricate an invisible point between the pads.
    if j+1 not in views:return
    yellow=views[j+1][0]
    distances=np.linalg.norm(yellow-jaw,axis=1)
    local=yellow[distances<LOCAL]
    if len(local)<6:return
    dense=local[cKDTree(local).query(local,k=[6])[0][:,0]<=PATCH]
    if not len(dense):return
    center=dense[np.argmin(np.linalg.norm(dense-jaw,axis=1))]
    cams=[k for k,(pts,_) in views.items() if np.count_nonzero(np.linalg.norm(pts-center,axis=1)<=PATCH)>=6]
    if j+1 not in cams:return
    return dict(_position(center,idx,frame),cameras=cams,distance_mm=_r(np.linalg.norm(center-jaw)))


def _upper(points,frame):
    """Between wrist centers and above the local interpolation of both arm axes."""
    wrists,along,normal,_=frame
    t=(points[:,0]-wrists[1,0])/(wrists[0,0]-wrists[1,0])
    mask=(t>0)&(t<1)
    pts=points[mask]
    t=t[mask,None]
    def blend(a):return t*a[0]+(1-t)*a[1]
    offset=pts-blend(wrists)
    return pts[np.sum(offset*blend(normal),axis=1)>0]


def direct_center(p):
    lesson=(p.get('lessons') or [None])[0]
    return (p.get('lane') in ('A','B') and p.get('wrist_mode')=='adaptive'
            and isinstance(lesson,dict) and lesson.get('direct_center') is True)


def left_regrip(p):
    row=(p.get('lessons') or [{}])[0]
    return direct_center(p) and all(row.get(k) is True for k in ('left_regrip','center_shift','seated_close'))


def left_limit(p):
    return 0. if p['lane']=='A' else 10.


def seat_mode(p):
    """Only the explicit B mission. A closed command is not proof of grasp."""
    if not left_regrip(p):
        if p.get('lane')!='B' or not direct_center(p):return
        lesson=p['lessons'][0]
        if not all(lesson.get(k) is True for k in ('working_support','center_shift','seated_close')):return
    flags=np.asarray(p.get('closed'),dtype=object)
    if flags.shape!=(2,1) or flags[0,0]!=1:return 'unknown'
    if flags[1,0]==0:return 'open'
    if flags[1,0]==1:return 'closed'
    return 'unknown'


def center_shift(p):
    lesson=(p.get('lessons') or [None])[0]
    if left_regrip(p):return seat_mode(p)=='open'
    return seat_mode(p)=='open' or (p.get('lane')=='A' and p.get('wrist_mode')=='adaptive'
            and isinstance(lesson,dict) and lesson.get('center_shift') is True)


def _local(groups,graph,p,q,backed,mid,right,a,b,shift=False,seated=False):
    """Choose real paired samples, restricting both views before clustering."""
    limit=(mid+right)/2
    if shift:
        aim,maximum=(SEAT_X,SEAT_MAX) if seated else (SHIFT_X,SHIFT_MAX)
        backed=backed&(p[:,0]<=mid+maximum)&(q[:,0]<=mid+maximum)
    idx=np.flatnonzero(backed&(p[:,0]>mid+PATCH)&(q[:,0]>mid+PATCH)
                       &(p[:,0]<limit)&(q[:,0]<limit))
    if not len(idx):return
    sub=graph.tocsr()[idx][:,idx]
    n,labels=connected_components(sub,directed=False)
    for j in range(n):
        group=idx[labels==j]
        distance=np.linalg.norm(p[group]-np.median(p[group],axis=0),axis=1)
        if shift:
            # Wide components can extend to the previous bite. Rank measured
            # matches by the less favorable lateral residual, never interpolate.
            miss=np.maximum(abs(p[group,0]-mid-aim),abs(q[group,0]-mid-aim))
            pos=group[np.lexsort((distance,miss))[0]]
        else:
            pos=group[np.argmin(distance)]
        groups.append(dict(right_W_mm=p[pos].round(1).tolist(),peer_W_mm=q[pos].round(1).tolist(),
                           cameras=[a,b],samples=len(group)))


def _closer(groups,p,q,backed,jaws,limit,a,b,closed):
    # Look left along a measured shared upper edge. Only an open tool has a
    # landing window. After closure track the current pinch through movement.
    from .rear_geometry import JAW_SEPARATION
    anchor,tool=jaws
    mask=backed.copy()
    for pts in (p,q):
        mask &= pts[:,0]>anchor[0]
        if closed:
            mask &= np.linalg.norm(pts-tool,axis=1)<=LOCAL
        else:
            mask &= (pts[:,0]<limit)&(np.linalg.norm(pts[:,:2]-anchor[:2],axis=1)>JAW_SEPARATION)
    idx=np.flatnonzero(mask)
    if not len(idx):return
    dist=lambda pt:np.linalg.norm(pt[idx]-tool,axis=1)
    if closed: cost=np.maximum(dist(p),dist(q))
    else:
        # Prefer leftward progress without using the last millimetres of clearance.
        gap=np.minimum(*(np.linalg.norm(pt[idx,:2]-anchor[:2],axis=1) for pt in (p,q)))
        cost=np.maximum(p[idx,0],q[idx,0])+2*np.maximum(0,JAW_SEPARATION+PATCH-gap)
    pos=idx[np.argmin(cost)]
    groups.append(dict(right_W_mm=p[pos].round(1).tolist(),peer_W_mm=q[pos].round(1).tolist(),
                       cameras=[a,b],samples=len(idx)))


def _linked(views,frame,right=None,shift=False,seated=False,left_limit_mm=None):
    """Seek a *single* shared observed yellow component. Require local blue
    adjacency in both views at each representative. Never bridge an unseen span."""
    mid=float(frame[0][:,0].mean())
    clouds={}
    for cam,(y,b) in views.items():
        y=_upper(y,frame)
        if len(y)<6 or len(b)<6:continue
        # Keep actual observed positions, one per 4 mm cell. Retain only
        # dense patches to avoid joining via single mixed-colour returns.
        tree=cKDTree(y)
        _,index=np.unique(np.floor(y/4),axis=0,return_index=True)
        y=y[index]
        y=y[tree.query(y,k=[6])[0][:,0]<=PATCH]
        if len(y):clouds[cam]=(y,cKDTree(y),cKDTree(b))
    candidates=[]
    span=None
    for a,b in combinations(clouds,2):
        y,_,blue=clouds[a]
        z,other,blue2=clouds[b]
        d,i=other.query(y)
        common=d<=PATCH
        p,q=y[common],z[i[common]]
        if not len(p):continue
        # A link must be short in both depth maps, not just close in projection.
        tree=cKDTree(p)
        graph=tree.sparse_distance_matrix(tree,PATCH,output_type='coo_matrix')
        graph.data[:]=np.linalg.norm(q[graph.row]-q[graph.col],axis=1)<=PATCH
        graph.eliminate_zeros()
        _,component=connected_components(graph,directed=False)
        backed=((blue.query(p,k=[6])[0][:,0]<=PATCH)&
                (blue2.query(q,k=[6])[0][:,0]<=PATCH))
        if right is not None:
            if left_limit_mm is not None:
                _closer(right,p,q,backed,frame[-1],left_limit_mm,a,b,not seated)
            else:_local(right,graph,p,q,backed,mid,frame[0][0,0],a,b,shift,seated)
        for tag in np.unique(component):
            pts=p[component==tag]
            edge0,edge1=pts[np.argmin(pts[:,0])],pts[np.argmax(pts[:,0])]
            if edge0[0]<mid-PATCH and edge1[0]>mid+PATCH:
                extent=_r(edge1[0]-edge0[0])
                if not span or extent>span['width_mm']:
                    span=dict(cameras=[a,b],width_mm=extent,
                              left_W_mm=edge0.round(1).tolist(),right_W_mm=edge1.round(1).tolist())
            ok=(component==tag)&backed
            ends=[]
            for sign in (-1,1):
                # Opposite sides of midline, disjoint support neighborhoods.
                group=np.flatnonzero(ok&((p[:,0]-mid)*sign>PATCH)&((q[:,0]-mid)*sign>PATCH))
                if not len(group):break
                center=np.median(p[group],axis=0)
                pos=group[np.argmin(np.linalg.norm(p[group]-center,axis=1))]
                ends.append(p[pos].round(1).tolist())
            if len(ends)==2:
                candidates.append(dict(left_W_mm=ends[0],right_W_mm=ends[1],cameras=[a,b]))
    if not candidates:return None,span
    # Distinct paths may be superposed folds. Never choose by height alone.
    chosen=candidates[0]
    for alt in candidates[1:]:
        if any(np.linalg.norm(np.subtract(chosen[k],alt[k]))>PATCH for k in ('left_W_mm','right_W_mm')):
            return None,None
    return chosen,None


def _blue_cells(views,jaw):
    """Local blue height on a fixed wearer XY grid, separately per camera."""
    cells={}
    for cam,(_,blue) in views.items():
        pts=blue[np.linalg.norm(blue-jaw,axis=1)<LOCAL]
        if len(pts)<6:continue
        xy=np.floor(pts[:,:2]/10).astype(int)
        for cell in np.unique(xy,axis=0):
            z=pts[(xy==cell).all(axis=1),2]
            if len(z)>=6:cells[(cam,*cell)]=float(np.median(z))
    return cells


def _blue_rise(before,now):
    # Occlusion and a change of responding camera must not produce a rise.
    changes={}
    for key in before.keys() & now.keys():
        changes.setdefault(key[0],[]).append(now[key]-before[key])
    medians=[float(np.median(ds)) for ds in changes.values()]
    if len(medians)>=2 and min(medians)*max(medians)>=0:return _r(np.median(medians))


class Observer:
    def __init__(self):
        self.last=None
        self.jaws=None
        self.blue={}
        self.paired_lift=None
        self.neutral=False

    def observe(self,packet,obs,limbs):
        if packet.get('stage') not in STAGES:return
        step=packet['step']
        if self.last and self.last['at']==step:return self.last
        action=_array((obs or {}).get('previous_action'),(2,9))
        self.neutral=bool(action is not None and not action.any())
        if self.last and self.last['at']>step:self.paired_lift=None
        prior=self.last if self.last and self.last['at']<step else None
        row=dict(at=step,previous_at=prior['at'] if prior else None,guide=GUIDE,
                 R0={},R1={},linked_pair=None,upper_span=None,rise_both=None,blue_rise_both=None)
        w=(packet.get('actual') or {}).get('wearer') or {}
        frame=_frame(w) if w.get('source')=='reset' else None
        if not frame:
            row['unresolved']='Missing reset wearer or calibrated arm axes.'
            self.last,self.jaws,self.blue=row,None,{}
            return row
        wrists,_,_,jaws=frame
        views=_views(obs,_projector(w,limbs,frame))
        shift=center_shift(packet)
        right=[] if shift or direct_center(packet) else None
        seated=seat_mode(packet)=='open'
        row['linked_pair'],row['upper_span']=_linked(views,frame,right,shift,seated,left_limit(packet) if left_regrip(packet) else None)
        if right is not None:
            row.update(right_candidates=right,guide=GUIDE+' right_candidates are local two-view '
                       'yellow patches with blue neighbors. No evidence of left continuity, '
                       'same layer, loading, clearance or permission. Recheck the actual panel.')
        if left_regrip(packet):
            row['guide']+=' right_candidates labels the R1 tool, not a hand. Use the live backed site toward the left hand, respecting the other tool and arm sweep.'
        elif seated:
            row['guide']+=(' Open R1: aim at a live backed patch near wrist midline +19 mm. Follow '
                           'the diagonal in XY. Confirm depth and both pads from above. No pressing, '
                           'blind descent or closure based on projection alone.')
        elif shift:
            row['guide']+=' R1 seeks a visible backed patch near wrist midline +35 mm. No fallback to the broad linked_pair median.'
        progress=packet.get('forearm_progress') or {}
        blue={}
        for j,jaw in enumerate(jaws):
            # Width comparison describes position, not attachment to a limb.
            idx=int(jaw[0]<wrists[:,0].mean())
            side=SIDES[idx]
            blue[j]=_blue_cells(views,jaw)
            r=row[f'R{j}']=dict(_position(jaw,idx,frame),side=side,
                yellow=_near_yellow(views,j,jaw,idx,frame),
                rise_mm=None,blue_rise_mm=None,blue_change_mm=None)
            if prior and self.jaws is not None:
                r['rise_mm']=_r(jaw[2]-self.jaws[j,2])
                r['blue_rise_mm']=_blue_rise(self.blue[j],blue[j])
                if (progress.get('at')==step and progress.get('previous_at')==prior['at']
                    and prior[f'R{j}'].get('side')==side):
                    value=((progress.get(side) or {}).get('delta_mm') or {}).get('blue_front_mm')
                    if value is not None and math.isfinite(value):r['blue_change_mm']=_r(value)
        for field,target in (('rise_mm','rise_both'),('blue_rise_mm','blue_rise_both')):
            pair=[row[key][field] for key in ('R0','R1')]
            if None not in pair:row[target]=all(x>0 for x in pair)
        self.last,self.jaws,self.blue=row,jaws.copy(),blue
        return row
