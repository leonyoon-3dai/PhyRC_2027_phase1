"""Second grasp on a short span, using only a resolved pair of rims."""
from zipfile import ZipFile

import numpy as np
import pytest

from participant.score_first import diagonal, guide, middle, package, policy, transfer
from test_score_guide import FakeGeo
from test_score_lift import scene
from test_score_pickup import blank


def lips(gap=.032, exposure=.005, x=0., top=.57, z=.005, robots=2):
    return np.array([[x+dx+layer*exposure,y,top+z+layer*gap,c]
                     for c in range(robots) for layer in (0,1)
                     for y in np.arange(-.25,.251,.004)
                     for dx in np.arange(0.,.018,.003)])


@pytest.mark.parametrize("gap,exposure,x,edge,fallback,which", [
    (.032,.005,0.,-.1,False,None),
    (.032,.005,0.,-.1,True,"upper"),
    (.011,.005,0.,-.1,True,None),
    (.041,.008,0.,.07,False,None),
    (.054,.008,0.,.04,False,None),
    (.054,.008,0.,.07,False,"overhang"),
    (.034,.042,0.,-.1,False,"lower"),
    (.038,.044,-.085,-.09,False,None),
    (.034,.042,0.,-.1,True,"lower"),
    (.046,.045,0.,None,True,None),
])
def test_visibility_before_selecting_a_lip(gap,exposure,x,edge,fallback,which):
    obs = lips(gap,exposure,x)
    found = middle.contact(middle.bands(obs,0.),.57,edge,fallback)
    if which:
        assert found[0] == which
        assert found[1][2] >= .57
    else:
        assert found is None
    assert middle.bands(lips(robots=1),0.) is None


@pytest.mark.parametrize("shift", [.16,.20,.24])
def test_hover_and_reach_without_strafing_into_other_base(shift):
    base = np.array([-.577,.020])
    other = np.array([-.573,.543])
    arm = np.array([.594,-.085])
    goal = np.array([0.,shift-.014,.60])
    yaw = middle.heading(base+arm,base,0.,goal,other)
    assert .30 < yaw < .50
    angle = 0.
    for k in range(64):
        tip = base+middle.rot2(angle)@arm
        action = np.zeros(9)
        if middle.align(policy, action, tip, base, angle, goal[:2], yaw, other):
            break
        base += middle.rot2(angle)@action[:2]*.616/20
        angle += action[2]*2.86/20
        assert other[1]-base[1] > .475
    assert k < 45 and np.max(abs(tip-goal[:2])) < .006
    assert middle.heading(base+arm,base,0.,[0.,2.,.58],other) is None


def run_scene(monkeypatch, expected, slow=False):
    obs = blank()
    actor = policy.Pickup(lambda *_: True, middle=middle.Middle(policy))
    actor.axes = np.eye(3)
    actor.held[1] = True
    actor.goals = np.array([[0.,-.25,.57],[0.,.25,.57]])
    actor.enter("refine")
    base, jaw, target = obs['base_pose_world'],obs['grasp_pose_base'],obs['controller_target']
    base[:,:2] = [[-.577,-.22],[-.594,.315]]
    jaw[0,:3], jaw[1,:3] = [.594,-.085,.775],[.594,-.085,.675]
    angle = np.zeros(2)
    offset = .1782205-.295358*np.sin(policy.PITCH)
    target[:,0] = jaw[:,2]-offset
    target[:,1] = .60-.1709-.295358*np.cos(policy.PITCH)
    target[:,3] = policy.PITCH
    obs["fingertip_origin_distance"][:] = .063
    monkeypatch.setattr(middle,'table_edge',lambda *args: -.09)
    monkeypatch.setattr(policy,'follows',lambda *args: True)
    def cloud(frame,geo,axes,ref):
        x = frame["base_pose_world"][1,0]+.594
        if expected == "overhang":
            return lips(.052,.009,x=x,z=-.024 if x < -.15 else .005)
        if expected == "lower":
            return lips(.038,.044 if x < -.030 else .007,x=x)
        if expected == "none":
            return lips(robots=1)
        return lips(x=0. if slow else x)
    monkeypatch.setattr(middle,'hem_cloud',cloud)
    labels = []
    for tick in range(430):
        if not labels or actor.phase != labels[-1]:
            labels.append(actor.phase)
        action = actor(obs)
        assert action.dtype == np.float32 and np.isfinite(action).all()
        assert abs(action).max() <= 1. and not action[1,8]
        if actor.phase == "support" or actor.middle is None:
            break
        for i in (0,1):
            base[i,:2] += middle.rot2(angle[i])@action[i,:2]*.616/20
            angle[i] += .143*action[i,2]
            base[i,3], base[i,6] = np.cos(angle[i]/2), np.sin(angle[i]/2)
        assert base[1,1]-base[0,1] > .46
        target[:,:5] += action[:,3:8]*[.077,.0605,.275,.275,.275]
        jaw[:,2] += .38*(offset+target[:,0]-jaw[:,2])
    if expected == "none":
        assert actor.middle is None and actor.phase == "refine"
        assert "middle_close" not in labels
        assert actor.held.tolist() == [False,True]
    else:
        assert actor.middle.side == expected and actor.phase == "support"
        assert actor.held.all() and actor.confirm.min() >= 7
        assert ("middle_slide" in labels) == (expected == 'overhang')
        assert labels.index("middle_close") < labels.index("middle_sample")
        if slow:
            assert actor.middle.stage == 1
    return tick


@pytest.mark.parametrize("side", ["lower","upper","overhang","none"])
def test_approach_close_verify_or_return(monkeypatch,side):
    assert run_scene(monkeypatch,side) < 330


def test_stop_pulling_when_centre_stays_put(monkeypatch):
    assert run_scene(monkeypatch,"upper",True) < 230


@pytest.mark.parametrize("side", ["lower","upper","overhang",None])
@pytest.mark.parametrize("span", [.19,.218,.263,.352,.46])
def test_no_stretch_on_short_grasp(span,side):
    g,ctl = scene()
    for i in range(1,len(middle.POSES)+1):
        pair, roll, twist, n = middle.present(i,g.limbs,ctl.front,True,span,side)
        assert np.linalg.norm(pair[1]-pair[0]) <= span+1e-8
        assert np.min(pair@ctl.front)-np.max(g.limbs[:,0]@ctl.front) >= .1
        assert (pair[1]-pair[0]) @ np.cross(ctl.front,guide.UP) >= .1899
        if i == 1 and span > .2:
            assert (pair[1,2] < pair[0,2]) == (side == "upper")
        assert np.max(abs(np.array([roll+twist,twist-roll]))) < 1.4


def test_narrow_lips_keep_original_clearance_checks(monkeypatch):
    g,ctl = scene()
    front = ctl.front
    axis = np.cross(front,guide.UP)
    origin = g.limbs[0,0]+.19*front
    jaws = origin+np.outer([-.096,.096],axis)
    x = np.arange(-.096,.097,.002)
    pts = origin+np.outer(x,axis)
    aperture = np.outer(abs(x)<.061, -.041*front+.037*guide.UP)
    obs = {i:np.vstack([pts-aperture, pts+aperture]) for i in (1,2,3,4)}
    monkeypatch.setattr(guide,"clear_probe",lambda *args:True)
    assert guide.scoop_slot(obs,FakeGeo,jaws,front,g.limbs[:,0]) is None
    result = guide.scoop_slot(obs,FakeGeo,jaws,front,g.limbs[:,0],short=True)
    assert guide.viable(result)
    monkeypatch.setattr(guide,"clear_probe",lambda *args:False)
    assert not guide.scoop_slot(obs,FakeGeo,jaws,front,g.limbs[:,0],short=True)


def test_bundle_and_priority(tmp_path):
    archive = tmp_path/"middle.zip"
    package.package(archive,entry="v9-middle")
    with ZipFile(archive) as z:
        assert z.read("entry.txt")==b"v9-middle"
        assert {"diagonal.py","middle.py","wrist.py","guide.py"} <= set(z.namelist())
        assert not {"v9_port.py","top_grip.py"} & set(z.namelist())
    g,ctl = scene()
    g.middle, g.scoop, g.middle_side = middle, diagonal, "upper"
    g.span_limit = .241
    g.reshape(ctl,1200)
    assert ctl.label == "middle_1" and ctl.end[1,2]<ctl.end[0,2]
    assert np.linalg.norm(ctl.end[1]-ctl.end[0]) <= .24101


def test_individually_exposed_slices_may_not_share_a_clear_path():
    points = lips(.042,.038)
    points[points[:,1] > -.01,0] += .027
    b = middle.bands(points,0.)
    assert b is not None and b["exposure"] < .02
    assert middle.contact(b,.57,-.1) is None


def test_recheck_holds_corner_then_resumes(monkeypatch):
    obs = blank()
    actor = policy.Pickup(lambda *_: True, middle=middle.Middle(policy))
    actor.axes = np.eye(3)
    actor.held[1] = True
    actor.goals = np.array([[0.,-.25,.57],[0.,.25,.57]])
    actor.middle.resume = "middle_draw"
    actor.enter("middle_recheck")
    obs["fingertip_origin_distance"][:] = .062
    monkeypatch.setattr(policy,"follows",lambda o,i: False)
    for k in range(16):
        assert not actor(obs).any()
    assert actor.phase == "middle_recheck" and actor.held[1]
    monkeypatch.setattr(policy,"follows",lambda o,i: True)
    for k in range(3):
        assert not actor(obs).any()
    assert actor.phase == "middle_draw"


@pytest.mark.parametrize("surviving", [0,1])
def test_never_opens_the_only_supported_end(surviving,monkeypatch):
    obs = blank()
    actor = policy.Pickup(lambda *_: True, middle=middle.Middle(policy))
    actor.axes = np.eye(3)
    actor.held[1] = True
    actor.goals = np.array([[0.,-.25,.57],[0.,.25,.57]])
    actor.enter("middle_verify")
    obs["fingertip_origin_distance"][surviving] = .063
    monkeypatch.setattr(policy,"follows",lambda o,i: i == surviving)
    for k in range(10):
        assert not actor(obs)[:,8].any()
    next_action = actor(obs)
    assert next_action[surviving,8] == 0
    assert next_action[1-surviving,8] == -1.


def test_old_timer_cannot_start_a_one_handed_carry(monkeypatch):
    obs = blank()
    ctl = transfer.Transfer(policy,lambda _:np.array([[0.,-.2,1.12],[0.,.2,1.12]]),entry="v9-middle")
    ctl.limb_estimator = lambda _:None
    p = ctl.pickup
    p.axes, p.origin = np.eye(3), np.zeros((2,3))
    p.goals = np.array([[0.,-.25,.57],[0.,.25,.57]])
    p.phase,p.age = "support",36
    p.held[:] = True
    p.confirm[:] = 10
    monkeypatch.setattr(policy,"follows",lambda o,i:i==0)
    assert not ctl(obs).any()
    assert ctl.route is None


def test_blocked_first_wrist_path_reverses_the_probe(monkeypatch):
    g, ctl = scene()
    g.scoop,g.middle = diagonal,middle
    g.lead,g.tip = 0,g.limbs[0,0]
    g.mode,g.age = "probe",3
    g.under = ctl.goal-.05*guide.UP
    g.tracker.observe = lambda *_:dict(left="outside",right="partial")
    monkeypatch.setattr(diagonal,"room",lambda *args:False)
    g.update(ctl,{},1500,ctl.goal)
    assert ctl.label == "lower_clear" and g.mode == "unwind"


def test_active_command_freezes_at_observation_on_lost_first():
    g, ctl = scene()
    g.middle, g.scoop, g.lead = middle, diagonal, 0
    g.mode, ctl.finished, ctl.remaining = "second", False, 70
    jaws = ctl.goal-.018*ctl.front
    ctl.end = ctl.goal-.08*ctl.front
    states = dict(left="outside",right="unknown",first=None)
    g.tracker.observe = lambda *_: states
    for tick in range(1500,1505):
        g.update(ctl,{},tick,jaws)
        np.testing.assert_allclose(ctl.goal,jaws)
        np.testing.assert_allclose(ctl.end,jaws)
        assert ctl.finished and ctl.remaining == 0 and g.mode == "recheck_first"
    states.update(right="seated", first="right")
    for tick in range(1505,1508):
        g.update(ctl,{},tick,jaws)
    assert g.mode == "test_first"


def test_lift_only_once_when_the_lower_edge_is_not_exposed(monkeypatch):
    obs = blank()
    actor = policy.Pickup(lambda *_: True, middle=middle.Middle(policy))
    actor.axes = np.eye(3)
    actor.held[1] = True
    actor.goals = np.array([[0.,-.25,.57],[0.,.25,.57]])
    obs['base_pose_world'][:,:2] = [[-.577,-.22],[-.594,.315]]
    obs['grasp_pose_base'][0,:3] = [.594,-.085,.775]
    obs['grasp_pose_base'][1,:3] = [.594,-.085,.675]
    actor.enter("refine")
    monkeypatch.setattr(middle,'table_edge',lambda *args: -.09)
    monkeypatch.setattr(policy,'follows',lambda *args: True)
    monkeypatch.setattr(middle,'hem_cloud',lambda *args:lips(exposure=.006))
    actor(obs)
    actor.middle.stationary = 0
    for k in range(4):
        actor(obs)
    assert actor.phase == "middle_raise"
    assert actor(obs)[1,3] > 0
    obs['grasp_pose_base'][1,2] = .72
    for k in range(12):
        assert not actor(obs)[:,8].any()
    assert actor.phase == "middle_draw"
    monkeypatch.setattr(middle,'hem_cloud',lambda *args:lips(exposure=.051))
    for k in range(8):
        actor(obs)
    assert actor.phase == "middle_aim" and actor.middle.side == "lower"


def test_current_view_vetoes_stale_absence_and_stale_support(monkeypatch):
    obs = blank()
    actor = policy.Pickup(lambda *_: True, middle=middle.Middle(policy))
    actor.axes = np.eye(3)
    actor.held[1] = True
    actor.goals = np.array([[0.,-.25,.57],[0.,.25,.57]])
    actor.enter("middle_verify")
    obs['fingertip_origin_distance'][1] = .063
    monkeypatch.setattr(policy,"follows",lambda o,i: i == 1)
    for k in range(9):
        actor(obs)
    monkeypatch.setattr(policy,"follows",lambda o,i: True)
    obs["fingertip_origin_distance"][0] = .060
    actor(obs)
    assert actor.phase == "middle_verify"
    for k in range(9):
        actor(obs)
    obs["fingertip_origin_distance"][0] = .040
    actor(obs)
    assert actor.phase == "middle_verify" and actor.middle.check_height is not None
    a = actor(obs)
    assert a[0,3] > 0 and not a[:,8].any()


def test_keep_the_opening_roll_and_brake_on_lost_geometry(monkeypatch):
    g,ctl = scene()
    g.middle,g.scoop = middle,diagonal
    g.roll,g.twist = np.deg2rad([5.,-50.])
    start = (g.roll,g.twist)
    opening = dict(center=g.limbs[0,0]+.15*ctl.front, angle=np.deg2rad(65))
    g.line_up(ctl,1234,ctl.goal,opening)
    assert ctl.label == "align_first" and start == (g.roll,g.twist)
    original = ctl.end.copy()
    ctl.remaining = 1
    actual = ctl.goal+.015*ctl.front
    monkeypatch.setattr(g,"observe",lambda *args:None)
    g.follow(ctl,{},1236,actual,False)
    np.testing.assert_allclose(ctl.goal,actual)
    np.testing.assert_allclose(ctl.end,actual)
    assert ctl.remaining == 0 and ctl.finished
    monkeypatch.setattr(g,"observe",lambda *args:opening)
    g.ready = 2
    g.follow(ctl,{},1240,actual,False)
    np.testing.assert_allclose(ctl.end,original)
    assert ctl.remaining >= np.linalg.norm(original-actual,axis=1).max()/.004


def test_short_span_approach_clock_keeps_the_old_alignment_metric():
    from participant.score_first.approach import summarize
    rows = [dict(step=900+k, aligned=False, oblique=True, stand_off_mm=gap)
            for k,gap in enumerate([201.,-30.,188.])]
    summary = summarize(rows)
    assert summary["first_within_200mm_s"] is None
    assert summary["first_oblique_within_200mm_s"] == 45.1


@pytest.mark.parametrize("lag,n",[(.031,3),(.0554,1),(.079,1)])
def test_escape_uses_measurements_without_waiting_at_old_target(lag,n):
    g,ctl = scene()
    g.middle,g.scoop,g.lead = middle,diagonal,0
    g.mode = "extract"
    ctl.finished = False
    ctl.remaining = 28
    ctl.end = ctl.goal+.06*ctl.front
    measured = ctl.goal-lag*guide.UP-.116*ctl.front
    ctl.goal = measured+lag*guide.UP
    for k in range(n):
        g.update(ctl,{},1608+k,measured)
        if k < n-1:
            assert g.mode == "extract"
    assert ctl.label == "clear_lag" and g.mode == "recover" and g.rebases == 1
    np.testing.assert_allclose(ctl.goal,measured)
    assert min((ctl.end-measured)@ctl.front) > .05
    assert np.linalg.norm(ctl.end[0]-ctl.end[1]) <= g.span_limit
    assert not g.check_lag(ctl,1636,measured-.09*ctl.front,"entered")


def test_shaft_can_block_a_sweep_with_clear_tips():
    obs = blank()
    obs['base_pose_world'][:,:3] = 0
    jaws = np.array([[.22,.18,1.1],[.22,-.2,1.1]])
    obs['grasp_pose_base'][:,:3] = jaws
    obs['fingertip_position_base'] = jaws[:,None]+np.array([[0.,.04,0.],[0.,-.04,0.]])
    limbs = np.array([[[0.,.05,1.1],[0.,0.,1.1],[0.,-.12,1.08]],
                      [[-.5,.05,1.1],[-.5,0.,1.1],[-.5,-.12,1.08]]])
    target = jaws-[0.,.135,0.]
    assert diagonal.room(obs,policy,jaws,target,limbs)
    assert middle.wrist_clearance(obs,policy,jaws,target,limbs) < .010
    assert middle.wrist_clearance(obs,policy,jaws,jaws,limbs) >= .079
    g,ctl = scene()
    g.middle,g.scoop,g.limbs,ctl.geo = middle,diagonal,limbs,policy
    assert not g.room(ctl,obs,jaws,target,1528)
