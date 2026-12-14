"""No model or simulator. Exercise communication at a nonzero policy boundary."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from zipfile import ZipFile
import importlib.util

import h5py
import numpy as np
import pytest

from participant.score_first import package, v9_port, v9_service
from participant.initial_experiment.training_capture import ACTOR_CONFIG


def sample():
    return {k: np.zeros(shape, dtype=dtype) for k, (dtype, shape) in v9_service.RGBD_FIELDS.items()}


def command():
    return dict(right_bias_mm=0, mid_height_mm=55, stand_off_mm=160, width_mm=380, right_lead_mm=30, right_high_mm=70, r0_roll_deg=43,
                r1_roll_deg=-62, duration_ticks=55, method="tilt")


def answer(obs, step):
    return dict(step=step, decision=command(), cli_usage_model=ACTOR_CONFIG["model"], response_model=None,
                binary_sha256=next(iter(v9_service.astra63.CLI)), **ACTOR_CONFIG,
                usage={"input_tokens":12,"output_tokens":6})


@pytest.mark.parametrize("bad", [False, True])
def test_only_public_inputs_and_no_fallback(tmp_path, monkeypatch, bad):
    class Fake:
        def __init__(self, private):
            self.private = private

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            pass

        def decide(self, obs, step):
            assert set(obs) == set(v9_service.RGBD_FIELDS)
            assert step == 1315
            response = answer(obs, step)
            if bad:
                response["cli_usage_model"] = None
            return response
    stop, records = Event(), []
    monkeypatch.setattr(v9_service, "Decisions", Fake)
    obs = dict(sample(), seed=7, evaluation=999, source_path="private")
    v9_port.store(tmp_path/"initial.npz", obs)
    with ThreadPoolExecutor(max_workers=1) as exe:
        f = exe.submit(v9_service.serve, tmp_path, tmp_path/"unused", stop, records)
        try:
            if bad:
                with pytest.raises(RuntimeError, match="validated GPT"):
                    v9_port.exchange(tmp_path, obs, 1315)
                assert not records
                assert not (tmp_path/"1315.json").exists()
                with pytest.raises(ValueError, match="required model"):
                    f.result(timeout=1)
                return
            assert v9_port.exchange(tmp_path, obs, 1315) == command()
            assert records[0]["observation_sha256"] == v9_service.obs_hash(sample())
            with pytest.raises(FileExistsError):
                v9_port.exchange(tmp_path, obs, 1315)
        finally:
            stop.set()
        f.result(timeout=1)


def test_roll_in_actual_wearer_frame():
    front = np.array([1., 0., 0.])
    hands = np.array([[0., -.18, 1.14], [0., .18, 1.14]])
    goal, roll, twist, ticks = v9_port.reshape(command(), hands, front)
    assert ticks == 55
    np.testing.assert_allclose(goal.mean(0), [.16, 0., 1.195])
    np.testing.assert_allclose(goal[1]-goal[0], [-.03, -.38, .07])
    np.testing.assert_allclose(np.rad2deg([roll+twist, -roll+twist]), [43, -62])


def test_accepted_decision_tied_to_original_observation(tmp_path):
    folder = tmp_path/"result"
    folder.mkdir()
    actions = np.zeros((1800, 2, 9), np.float32)
    np.savez(folder/"actions.npz", actions=actions)
    with h5py.File(folder/"rgbd.hdf5", "w") as h:
        h["actions"] = actions
        for name, (dtype, shape) in v9_service.RGBD_FIELDS.items():
            h.create_dataset(name, shape=(1801,*shape), dtype=dtype)
        h.attrs.update(complete=True, policy_hz=20, n_obs=1801, n_actions=1800)
        h["simulation_time_s"][:] = np.arange(1801)*.05
    obs = sample()
    obs["simulation_time_s"] = np.array(1012*.05, dtype=float)
    record = dict(answer(obs, 1012), initial_sha256=v9_service.obs_hash(sample()),
                  observation_sha256=v9_service.obs_hash(obs))
    # A self-consistent pair of action files is insufficient. The zero
    # trace fails to reproduce the decisions in the controller.
    with pytest.raises(ValueError):
        v9_service.verify([record], tmp_path)
    assert record["next_boundary"] == 1800 and len(record["interval_actions_sha256"]) == 64
    record["observation_sha256"] = "0"*64
    with pytest.raises(ValueError, match="disagree"):
        v9_service.verify([record], tmp_path)


def test_port_separate_from_local_policy(tmp_path):
    for entry in ("v9-wrist", "v9-astra"):
        out = tmp_path/entry
        bundle = out.with_suffix(".zip")
        package.package(bundle, entry=entry)
        with ZipFile(bundle) as z:
            assert ("v9_port.py" in z.namelist()) == (entry == "v9-astra")
            assert "v9_service.py" not in z.namelist() and "v9_host.py" not in z.namelist()
            z.extractall(out)
        spec = importlib.util.spec_from_file_location("candidate", out/"policy.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        assert m.load_policy(None, None, None).entry == entry


def test_gripper_decision_pipeline(tmp_path, monkeypatch):
    """Exchange a synthetic decision at an actual control boundary. No external calls."""
    from types import SimpleNamespace
    import json
    from participant.score_first import guide
    class Fake:
        def __init__(self, private):
            pass

        def __enter__(self):
            self.count = 0
            return self

        def __exit__(self, *args):
            pass

        def decide(self, obs, step):
            self.count += 1
            value = answer(obs, step)
            value["usage"] = {k: v*self.count for k,v in value["usage"].items()}
            value["decision"]["right_bias_mm"] = -130
            value["decision"]["mid_height_mm"] = -65
            return value

    entry, output, run = tmp_path/'entry', tmp_path/'output', tmp_path/'run'
    for p in (entry, output, run):
        p.mkdir()
    monkeypatch.setattr(v9_service, "Decisions", Fake)
    monkeypatch.setattr(v9_service, "mkdtemp", lambda **kw: str(tmp_path/'private'))
    hands = np.array([[0., -.18, 1.14], [0., .18, 1.14]])
    g = guide.Guide(hands, None, None)
    ctl = SimpleNamespace(front=np.array([1., 0., 0.]), flip=True,
                          goal=hands.copy(), finished=True, remaining=0)
    obs = sample()
    # Exercise the replay port through an injected call sequence. The
    # history module separately checks complete real CP3 traces.
    def recorded(result, n, factory):
        assert n == 1800
        check = factory()
        for k in (1012, 1192):
            assert check.port.request(obs, k)["method"] == "tilt"
    monkeypatch.setattr(v9_service.history, "reconstruct", recorded)
    with v9_service.actor_service(run, entry, output):
        port = output/('v9port-'+(entry/'port.txt').read_text())
        v9_port.store(port/"initial.npz", obs)
        g.port = SimpleNamespace(reshape=v9_port.reshape,
            request=lambda obs, step: v9_port.exchange(port, obs, step))
        for tick in (1013, 1193):
            g.reshape(ctl, tick, {**obs, 'unexpected':0})
            np.testing.assert_allclose(ctl.end.mean(0), [.16,.13,1.075])
            assert ctl.label.endswith('_tilt')
        (run/'result').mkdir()
        a = np.zeros((1800,2,9), np.float32)
        np.savez(run/'result/actions.npz',actions=a)
        with h5py.File(run/'result/rgbd.hdf5', 'x') as h:
            h['actions'] = a
            for name,(dtype,shape) in v9_service.RGBD_FIELDS.items():
                h.create_dataset(name, shape=(1801,*shape),dtype=dtype)
    m = json.loads((run/'guide-decisions.json').read_bytes())
    assert m['verified'] and [r['step'] for r in m['choices']] == [1012,1192]
    assert [r['next_boundary'] for r in m['choices']] == [1192,1800]


def test_no_dispatch_is_not_a_demonstration(tmp_path, monkeypatch):
    import json
    entry, output, run = tmp_path/'entry', tmp_path/'output', tmp_path/'run'
    for p in (entry, output, run):
        p.mkdir()
    monkeypatch.setattr(v9_service, "mkdtemp", lambda **kw: str(tmp_path/'private'))
    with v9_service.actor_service(run, entry, output):
        pass
    saved = json.loads((run/"guide-decisions.json").read_text())
    assert not saved["verified"] and saved["outcome"] == "no_dispatch"
    with pytest.raises(ValueError, match="No GPT"):
        v9_service.verify([], run)


def test_replay_missing_extra_or_shifted_dispatch(tmp_path, monkeypatch):
    obs = sample()
    item = dict(answer(obs, 1023), observation_sha256=v9_service.obs_hash(obs))
    actor = v9_service.Replay([item])
    with pytest.raises(ValueError, match="wrong policy"):
        actor.request(obs, 1024)
    with pytest.raises(ValueError, match="wrong policy"):
        actor.request(dict(obs, depth=obs["depth"]+.01), 1023)
    assert actor.request(obs, 1023) == command()
    with pytest.raises(ValueError, match="Missing"):
        actor.request(obs, 1023)
    monkeypatch.setattr(v9_service.history, "reconstruct", lambda *args: None)
    with pytest.raises(ValueError, match="did not request"):
        v9_service.Replay([item]).verify(tmp_path)


def test_variant_does_not_apply_outer_grip_on_astra():
    from participant.score_first import policy, transfer, hands
    actor = transfer.Transfer(policy, hands.estimate_hands, entry="v9-astra")
    assert not actor.pickup.outer_grip and actor.port is not None
    baseline = transfer.Transfer(policy, hands.estimate_hands, entry="v9-wrist")
    assert baseline.pickup.outer_grip and baseline.port is None


def test_limited_roll_and_clearance_before_probe():
    from participant.score_first import guide
    from types import SimpleNamespace
    hands = np.array([[0., -.18, 1.14], [0., .18, 1.14]])
    limbs = np.stack([hands+[.035, 0., .02], hands, hands], axis=1)
    g = guide.Guide(hands, limbs, None)
    c = dict(command(), r0_roll_deg=85, r1_roll_deg=-65,
             stand_off_mm=130, right_lead_mm=80, duration_ticks=40)
    ctl = SimpleNamespace(front=np.array([1., 0., 0.]), flip=True,
                          goal=hands[::-1].copy(), finished=True, remaining=0)
    obs = sample()
    obs["controller_target"][:,4] = np.deg2rad([-65., 85.])
    g.port = SimpleNamespace(reshape=v9_port.reshape, request=lambda *_: c)
    g.reshape(ctl, 1040, obs)
    assert ctl.remaining >= 147 and ctl.label == "astra_1_tilt"
    assert ctl.end[:,0].min() >= .130-1e-6
    g.reshape(ctl, 1651, obs)
    assert ctl.label == "spread_2"
