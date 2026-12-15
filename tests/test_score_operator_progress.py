"""Synthetic CPU-only public evidence and dispatches. No actor or simulator."""
from copy import deepcopy
import hashlib
import json

import numpy as np
import pytest

from participant.score_first import direct, operator_host, operator_identity, operator_progress as progress
from participant.score_first import v9_service as service


def observation():
    obs = {k: np.zeros(shape, dtype=dtype) for k, (dtype, shape) in service.RGBD_FIELDS.items()}
    obs["gripper_close_command"][:] = True
    obs["fingertip_origin_distance"][:] = .04
    obs["base_pose_world"][:, 3] = obs["grasp_pose_base"][:, 3] = 1
    obs["grasp_pose_base"][:, 0] = [-.2, .2]
    return obs


def views():
    return dict(cloth=[0, 1, 2], right_elbow=[2], left_elbow=[1],
                right_hand=[2], left_hand=[1], R0=[1], R1=[2])


def report(**changes):
    return dict(right_views=[0, 2], left_views=[0, 1], center_views=[1, 2],
                left_elbow="past", right_elbow="past", left_exit="inside", right_exit="inside",
                left_upper="short", right_upper="short", center="free", neckline="visible",
                front="correct", release="none") | changes


def choice(stage, dressing=None, grip=(0, 0), **changes):
    decision = dict(stage=stage, lead="left", first_hand="retained", second_hand="retained",
                    observation="Cuff visible.", intent="Expose the fold.", check="Check the rim.",
                    segments=[dict(steps=1, action=[[0]*8+[g] for g in grip])]) | changes
    if dressing is not None:
        decision["dressing"] = dressing
    return direct.validate_live(decision)


def drive(d, stage="review", *, obs=None, cameras=None, grip=(0, 0), **changes):
    step = 1 if d.last is None else d.last["step"]+1
    d.command(choice(stage, report(**changes), grip), obs or observation(), step, cameras or views())


def prepared(first):
    d = progress.Dressing()
    for _ in range(2):
        drive(d, "elbow")
    assert "sleeve" in d.allowed() and "shoulder" not in d.allowed()
    unilateral = {first+"_exit": "through"}
    drive(d, "sleeve", **unilateral)
    assert "shoulder" not in d.allowed()
    drive(d, "sleeve", **unilateral)
    assert "shoulder" in d.allowed() and "regrasp" not in d.allowed()
    both = dict(left_exit="through", right_exit="through", left_upper="covered", right_upper="shoulder")
    drive(d, "shoulder", **both)
    assert "regrasp" not in d.allowed()
    drive(d, "sleeve", **both)
    assert "regrasp" in d.allowed() and not d.releases(views())
    for _ in range(2):
        drive(d, "regrasp", **both)
    assert d.releases(views()) == ["R0", "R1"]
    return d, both


def test_schema_legacy_and_strict_camera_citations():
    assert "operator_progress.py" in operator_identity.source_hashes()
    early = operator_host.schema_for({"elbow_allowed": False})
    assert "dressing" not in early["properties"]
    assert set(early["properties"]["stage"]["enum"]) == set(direct.EARLY)-{"elbow"}
    allowed = operator_host.schema_for({"elbow_allowed": True})
    assert allowed == operator_host.SCHEMA
    assert not set(direct.LATE).intersection(allowed["properties"]["stage"]["enum"])
    old = choice("elbow")
    new = choice("elbow", report())
    np.testing.assert_array_equal(direct.decode(old, 2999, 3000), direct.decode(new, 2999, 3000))
    for stage in direct.LATE:
        with pytest.raises(ValueError, match="dressing"):
            choice(stage)
        assert direct.decode(choice(stage, report()), 0).shape == (1, 2, 9)
    for bad in (report(extra=True), report(left_exit="retained"), report(right_upper=True),
                report(center_views=[True]), report(left_views=[1, 1]), report(right_views=[5]),
                report(right_views="2"), {}, dict(report(), release="both")):
        with pytest.raises(ValueError):
            choice("review", bad)
    live = operator_host.schema_for({"dressing": progress.Dressing().packet(views())})
    assert "dressing" in live["required"]
    assert live["properties"]["dressing"]["properties"]["release"]["enum"] == ["none"]


def test_unknown_or_single_view_breaks_pair_and_no_early_credit():
    d = progress.Dressing()
    with pytest.raises(ValueError, match="Unavailable"):
        drive(d, "sleeve")
    for _ in range(2):
        drive(d, left_elbow="unknown", left_exit="through", right_exit="through")
    assert set(d.confirmed) == {"right_elbow", "front"}
    drive(d)
    drive(d, left_views=[1])
    drive(d, cameras=views() | dict(left_elbow=[]))
    drive(d)
    assert "sleeve" not in d.allowed()
    drive(d)
    assert "sleeve" in d.allowed()
    for _ in range(3):
        drive(d, "sleeve", cameras=views() | dict(right_hand=[]), right_exit="through")
    assert "shoulder" not in d.allowed()
    drive(d, "sleeve", left_exit="through")
    with pytest.raises(ValueError, match="repeated"):
        d.command(choice("review", report(left_exit="through")), observation(), d.last["step"], views())
    assert "left_exit" not in d.confirmed


@pytest.mark.parametrize("first,release", [("left", 0), ("right", 1)])
def test_two_distinct_exits_to_crown_and_neck(first, release):
    d, both = prepared(first)
    snapshot = d.packet(views())
    before = json.dumps(snapshot)
    assert set(d.confirmed) >= {"left_exit", "right_exit", "left_upper", "right_upper", "right_shoulder"}
    assert "head" not in d.allowed()
    obs = observation()
    grip = [-1 if i == release else 0 for i in range(2)]
    drive(d, "regrasp", obs=obs, grip=grip, release=f"R{release}", **both)
    assert set(d.allowed()) == {"review", "recover", "regrasp"}
    obs["gripper_close_command"][release] = False
    obs["fingertip_origin_distance"][release] = .065
    assert d.observe(obs, 10)
    assert d.transfer["opened"] == 10
    obs["gripper_close_command"][release] = True
    assert d.observe(obs, 11) and d.transfer["closed"] is None
    obs["fingertip_origin_distance"][release] = .041
    assert d.observe(obs, 12) and d.transfer["closed"] == 12
    assert d.releases(views()) == [f"R{release}"]
    supported = both | dict(center="secured")
    for _ in range(2):
        drive(d, "review", cameras=views() | {"R0": []}, **supported)
    assert "head" not in d.allowed()
    drive(d, "regrasp", **supported)
    assert "head" not in d.allowed()
    drive(d, "regrasp", **supported)
    assert "head" in d.allowed()
    drive(d, "head", neckline="over_crown", **supported)
    assert "neck" not in d.allowed()
    drive(d, "head", neckline="over_crown", **supported)
    assert "neck" in d.allowed()
    for _ in range(2):
        drive(d, "neck", neckline="at_neck", **supported)
    assert "neck" in d.confirmed
    assert json.dumps(snapshot) == before  # Stored packet is immutable across decisions.
    drive(d, "recover", **(supported | dict(left_exit="inside")))
    assert "right_exit" in d.confirmed and "left_exit" not in d.confirmed
    assert not set(d.allowed()).intersection({"regrasp", "head", "neck"})


@pytest.mark.parametrize("declared,grip,stage", [
    ("R0", (0, 0), "regrasp"), ("none", (-1, 0), "regrasp"), ("R1", (-1, 0), "regrasp"),
    ("R0", (-1, -1), "regrasp"), ("R1", (0, -1), "review"), ("R1", (0, -1), "shoulder"),
])
def test_only_explicit_matching_release_permitted(declared, grip, stage):
    d, both = prepared("left")
    with pytest.raises(ValueError, match="one-sided"):
        drive(d, stage, release=declared, grip=grip, **both)


def test_supporting_jaw_cannot_switch_during_transfer_and_no_fictitious_reclose():
    d, both = prepared("right")
    assert d.releases(views() | {"R0": []}) == ["R0"]
    drive(d, "regrasp", release="R1", grip=(0, -1), **both)
    assert d.observe(observation(), 10)
    assert d.transfer["opened"] is None and d.transfer["closed"] is None
    with pytest.raises(ValueError, match="one-sided"):
        drive(d, "regrasp", release="R0", grip=(-1, 0), **both)
    assert "head" not in d.allowed()


def active(monkeypatch):
    t = service.Samples().support
    obs = observation()
    monkeypatch.setattr(progress, "visible", lambda *_: views())
    monkeypatch.setattr(t.depth, "update", lambda *_: dict(sustained=True))
    t.axis = np.array([1., 0., 0.])
    t.observe(obs, 0)
    t.command(choice("retain", first_hand="testing", second_hand="outside"), t.report())
    obs["grasp_pose_base"][1, 0] -= .007
    t.observe(obs, 1)
    t.command(choice("retain", second_hand="testing"), t.report())
    obs["grasp_pose_base"][0, 0] += .007
    t.observe(obs, 2)
    t.command(choice("retain"), t.report())
    for k in range(3, 13):
        t.observe(obs, k)
    t.command(choice("elbow"), t.report())
    t.observe(obs, 13)
    assert t.report()["elbow_started"] == 12
    return t, obs


def test_active_report_survives_ambiguity_but_retests_a_lost_hand(monkeypatch):
    t, obs = active(monkeypatch)
    with pytest.raises(ValueError, match="Missing active"):
        t.command(choice("elbow"), t.report())
    t.command(choice("review", report(), second_hand="unknown"), t.report())
    assert "dressing" in t.report() and not t.dressing.confirmed
    t.observe(obs, 14)
    t.command(choice("recover", report(), second_hand="slipped"), t.report())
    assert "dressing" not in t.report() and set(t.tests) == {"left"}
    assert not t.report()["elbow_allowed"]


@pytest.mark.parametrize("unexpected", [None, "wrong", "both", "undeclared"])
def test_intervening_grip_changes(monkeypatch, unexpected):
    t, obs = active(monkeypatch)
    t.dressing, both = prepared("right")
    if unexpected != "undeclared":
        t.command(choice("regrasp", report(**both, release="R0"), grip=(-1, 0)), t.report())
    obs["gripper_close_command"][:, 0] = [unexpected == "wrong", unexpected not in ("both", "wrong")]
    obs["fingertip_origin_distance"][0] = .08
    t.observe(obs, 14)
    if unexpected:
        assert "dressing" not in t.report() and not t.tests and not t.report()["elbow_allowed"]
        return
    assert t.report()["dressing"]["transfer"]["opened"] == 14 and len(t.tests) == 2
    t.command(choice("regrasp", report(**both), grip=(1, 0)), t.report())
    obs["gripper_close_command"][:] = True
    obs["fingertip_origin_distance"][0] = .045
    t.observe(obs, 15)
    assert t.report()["dressing"]["transfer"]["closed"] == 15 and len(t.tests) == 2


def test_visible_requires_live_depth_and_side_specific_support(monkeypatch):
    obs = observation()
    obs["rgb"][1, 124:132, 124:132] = [0, 0, 210]
    obs["rgb"][1, 124:132, 132:140] = [210, 200, 195]
    obs["depth"][1] = .3
    p = progress.policy.world(np.array([.06, 0., .0]), obs["grasp_pose_base"][0])
    limbs = np.array([[p+1]*3, [p]*3])
    monkeypatch.setattr(progress.hands, "estimate_limbs", lambda *_: limbs)
    assert all(not v for v in progress.visible(obs, obs).values())
    obs["depth_valid"][1] = True
    detected = progress.visible(obs, obs)
    assert detected["cloth"] == detected["left_elbow"] == detected["left_hand"] == [1]
    assert not detected["right_hand"] and not detected["right_elbow"]


def test_replay_requires_matching_public_evidence():
    obs = observation()
    rec = dict(step=0, observation_sha256=service.obs_hash(obs), decision=choice("review", report()),
               support_20hz={"dressing": {}}, sample_sha256=hashlib.sha256().hexdigest())
    with pytest.raises(ValueError, match="evidence differs"):
        service.Replay([rec], operator=True).request(obs, 0)
    old = deepcopy(rec)
    old["decision"] = choice("elbow")
    assert service.Replay([old], operator=True).request(obs, 0) == old["decision"]


def test_occluded_anchor_requires_two_new_confirmations_before_release():
    d, both = prepared("left")
    drive(d, "review", cameras=views() | {"R1": []}, **both)
    assert d.packet(views())["release_options"] == ["R1"]
    assert "R1_support" in d.packet(views())["review"]
    drive(d, "review", **both)
    assert d.releases(views()) == ["R1"]
    drive(d, "review", **both)
    assert d.releases(views()) == ["R0", "R1"]
    drive(d, "review", neckline="unknown", **both)
    assert not d.releases(views())


@pytest.mark.parametrize("plan", ["pocket", *operator_identity.CUFF_PLANS])
def test_context_turnover_retains_active_evidence(tmp_path, monkeypatch, plan):
    from participant.score_first.cuff_search import response_brief
    from participant.initial_experiment.training_capture import ACTOR_CONFIG
    host = operator_host
    d, both = prepared("left")
    prompts = []
    monkeypatch.setattr(host.operator_sensors, "telemetry", lambda *_:
                        dict(jaw_T=[[0]*3]*2, base_T=[[1]*3]*2, base_yaw_T_deg=[0, 0],
                             finger_origin_spacing=[4, 5]))
    monkeypatch.setattr(host, "event_evidence", lambda *_: "e"*64)

    class Actor:
        events = tmp_path

        def invoke(self, prompt, images, schema):
            active = bool(prompts)
            if active:
                assert schema["properties"]["dressing"]["properties"]["release"]["enum"] == ["none", "R0", "R1"]
            else:
                assert "dressing" not in schema["properties"]
            if plan in operator_identity.CUFF_PLANS:
                assert (response_brief(plan) in prompt) == (len(prompts) in (1, host.WINDOW))
            prompts.append(json.loads(prompt.split("Public observation\n")[-1]))
            count = (len(prompts)-1) % host.WINDOW+1
            return dict(**ACTOR_CONFIG, requested_service_tier="priority", decision=choice("review", report(**both)) if active else choice("elbow"),
                        session_id="test",
                        response_model=None, cli_usage_model=ACTOR_CONFIG["model"],
                        usage=dict(input_tokens=22*count, output_tokens=3*count),
                        prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest())

    def open_window(self, _):
        self._actor, self._session, self._usage, self._sha = Actor(), None, {}, "a"*64

    monkeypatch.setattr(host.OperatorDecisions, "_open", open_window)
    op = host.OperatorDecisions(tmp_path/"private", horizon=3000)
    original = op.brief
    op.set_plan(plan)
    assert op.brief == original and "## LEFT FIRST trial" in original
    with op:
        op.initial = observation()
        for i in range(host.WINDOW+1):
            op.retention = dict(elbow_allowed=True)
            if i:
                op.retention["dressing"] = d.packet(views())
            op.decide(op.initial, i)
    assert "recent_dispatches" in prompts[-1]
    assert prompts[-1]["support_20hz"]["dressing"] == d.packet(views())
    assert len(prompts[-1]["recent_dispatches"]) == 6


@pytest.mark.parametrize("plan", ["pocket", *operator_identity.CUFF_PLANS])
def test_replay_reconstructs_public_reports_across_elbow_transition(monkeypatch, plan):
    monkeypatch.setattr(progress.hands, "estimate_hands", lambda _: np.array([[.15, 0., 1.], [-.15, 0., 1.]]))
    monkeypatch.setattr(progress, "visible", lambda *_: views())
    source = service.Samples(plan).support
    limbs = np.asarray([[[x, y, 1.] for y in [0., .08, .3]] for x in [.15, -.15]])
    monkeypatch.setattr(progress.hands, "estimate_limbs", lambda _: limbs)
    monkeypatch.setattr(type(source.depth), "_measure", lambda *_: ("tracking", True, True))
    decisions = {
        0: choice("retain", first_hand="testing", second_hand="outside"),
        1: choice("retain", second_hand="testing"),
        2: choice("retain"), 12: choice("elbow"), 13: choice("elbow", report()),
        14: choice("elbow", report()), 15: choice("sleeve", report()),
    }
    decisions[2]["segments"][0]["steps"] = 10
    entries = []
    sha = hashlib.sha256()

    def frame(k):
        obs = observation()
        if k >= 1:
            obs["grasp_pose_base"][1, 0] -= .007
        if k >= 2:
            obs["grasp_pose_base"][0, 0] += .007
        obs["simulation_time_s"] = np.asarray(k*.05)
        return obs

    for k in range(16):
        obs = frame(k)
        source.observe(obs, k)
        if k not in decisions:
            sha.update(bytes.fromhex(service.obs_hash(obs)))
            continue
        support = source.report()
        if k == 12 and plan in operator_identity.CUFF_PLANS:
            for premature in (choice("elbow", grip=(-1, 0)), choice("elbow", second_hand="unknown"),
                              choice("sleeve", report())):
                with pytest.raises(ValueError):
                    source.command(premature, support)
        source.command(decisions[k], support)
        entries.append(dict(step=k, decision=decisions[k], support_20hz=support,
                            initial_sha256=service.obs_hash(frame(0)),
                            sample_sha256=sha.hexdigest(), observation_sha256=service.obs_hash(obs)))
        sha = hashlib.sha256()
    assert "sleeve" in entries[-1]["support_20hz"]["dressing"]["allowed"]
    def replay(records, strategy):
        controller = service.Replay(json.loads(json.dumps(records)), operator=True,
                                    horizon=3000, plan=strategy).controller()
        for k in range(16):
            np.testing.assert_array_equal(controller(frame(k)), np.zeros((2, 9), np.float32))

    replay(entries, plan)
    if plan in operator_identity.CUFF_PLANS:
        assert all("dressing" not in r["support_20hz"] for r in entries if r["step"] <= 12)
        assert "cuff_search" in entries[-1]["support_20hz"]["dressing"]
        with pytest.raises(ValueError, match="evidence differs"):
            replay(entries, "cuff-align" if plan != "cuff-align" else "cuff-release")
        # No dressing decisions yet. Replay still checks the very first public evidence.
        first = entries[0] | dict(support_20hz={})
        with pytest.raises(ValueError, match="evidence differs"):
            replay([first], plan)
        with pytest.raises(ValueError, match="Missing intervening"):
            replay([dict(decision=choice("approach"))], plan)
