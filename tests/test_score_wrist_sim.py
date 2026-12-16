"""CPU-only public port round trips. No simulator, model calls or recorded runs."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import sys
from threading import Event
import time
from types import SimpleNamespace

import h5py
import numpy as np
import pytest

from participant.initial_experiment.training_capture import ACTOR_CONFIG
from participant.score_first import direct, operator_progress, v9_port, v9_service
from participant.score_first import wrist_recheck, wrist_sim, wrist_slot, wrist_stream
from participant.table_pickup_pilot import eval_isaac as pilot


PARENT = "dev18207_012345abcdef"


class FakeEnv:
    """Each public x command moves the corresponding synthetic jaw by x * 10 mm."""
    def __init__(self, *, frozen=False):
        self._source_commit = wrist_slot.CP3
        self._source_dirty = self._closed = self._done = False
        self._hashes = dict(wrist_slot._SOURCE)
        self.profile = "actor_rgbd"
        self._start_time = 1.5
        self.world = SimpleNamespace(current_time=self._start_time)
        self.cloths, self.rigs = object(), object()
        self.M = SimpleNamespace(STATE_DIR="unused", save_state_slot=self.save,
                                 _STATE_GEOMETRY_REVISION=wrist_slot.GEOMETRY_REVISION)
        self.actions = []
        self.frozen = frozen

    def save(self, key, cloths, rigs):
        assert cloths is self.cloths and rigs is self.rigs
        (Path(self.M.STATE_DIR) / f"slot_{key}.npz").write_bytes(b"opaque synthetic slot")
        return True

    def reset(self, *, seed):
        assert seed == 18207
        self._step_id = 0
        obs = {k: np.zeros(s, d) for k, (d, s) in pilot.RGBD_FIELDS.items()}
        obs["base_pose_world"][:, 3] = obs["grasp_pose_base"][:, 3] = 1
        obs["grasp_pose_base"][:, 0] = [-.2, .2]
        obs["gripper_close_command"][:] = True
        obs["simulation_time_s"][...] = self._start_time
        self._last_observation = obs
        return obs, {"ignored": object()}

    def step(self, row):
        assert row.dtype == np.float32 and row.shape == (2, 9)
        self.actions.append(row.copy())
        self._step_id += 1
        self.world.current_time = self._start_time + self._step_id/20
        pose = self._last_observation["grasp_pose_base"].copy()
        if not self.frozen:
            pose[:, 0] += .01 * row[:, 0]
        latch = self._last_observation["gripper_close_command"].copy()
        latch[row[:, 8] < -.5] = False
        latch[row[:, 8] > .5] = True
        self._last_observation = dict(self._last_observation, previous_action=row.copy(),
                                      gripper_close_command=latch,
                                      fingertip_origin_distance=np.where(latch, 0., .095).astype(np.float32),
                                      simulation_time_s=np.asarray(self.world.current_time),
                                      grasp_pose_base=pose)
        return self._last_observation, 0., False, False, {}

    def close(self):
        self._closed = True


class FakeActor(wrist_stream.operator_host.OperatorDecisions):
    """Exercise real phase setup and dispatch validation, with synthetic replies only."""
    def decide(self, obs, step):
        assert step == self._next
        if not step:
            assert v9_service.obs_hash(obs) == v9_service.obs_hash(self.initial)
        assert set(obs) == set(self.bare_reference) == set(v9_port.PUBLIC)
        advance = self.private.name == "advance"
        row = np.zeros((2, 9), dtype=np.float32)
        choice = dict(stage="elbow" if advance else "retain", lead="left",
                      first_hand="retained", second_hand="retained",
                      observation="Synthetic.", intent="Probe.", check="Verify.")
        durations = [20]*4
        if not advance:
            if step in (0, 1):
                choice["first_hand" if step == 0 else "second_hand"] = "testing"
                row[1-step, 0] = -.7 if step == 0 else .7
                durations = [1]
            elif step == 2:
                durations = [10]
        else:
            if "free_sleeve" in self.retention:
                # Opening is followed by unconfirmed inspection. The tiny
                # synthetic views cannot provide any hand or sleeve evidence.
                choice.update(stage="review" if step else "regrasp",
                              first_hand="unknown", second_hand="unknown")
                if not step:
                    row[:, 8] = -1
                durations = [20]
            else:
                assert self.retention["elbow_allowed"]
            if step or "dressing" in self.retention:
                choice["dressing"] = {k: v[0] for k, v in direct.DRESSING.items()}
                choice["dressing"].update({k: [] for k in direct.VIEWS})
        choice["segments"] = [dict(steps=n, action=row.tolist()) for n in durations]
        rows = direct.decode(choice, step, self.horizon)
        window, index = divmod(self.turn, wrist_stream.operator_host.WINDOW)
        self.turn += 1
        self._next += len(rows)
        return dict(**ACTOR_CONFIG, requested_service_tier="standard", cli_usage_model=ACTOR_CONFIG["model"], step=step, decision=choice,
                    usage=dict(input_tokens=self.turn*10, output_tokens=self.turn), window=window, index=index,
                    binary_sha256=next(iter(v9_service.astra63.CLI)), prompt_sha256="0"*64, events_sha256="1"*64,
                    ticks=len(rows), horizon_cut=sum(durations)-len(rows),
                    commanded_sha256=hashlib.sha256(rows.tobytes()).hexdigest())


@pytest.fixture
def harness(monkeypatch, tmp_path):
    # Keep the real five-camera HDF5 writer and NPZ protocol without producing
    # gigabytes of empty images for the 1,800-action synthetic episode.
    for key, channels in (("rgb", 3), ("depth", 1), ("depth_valid", 1)):
        monkeypatch.setitem(pilot.RGBD_FIELDS, key, (pilot.RGBD_FIELDS[key][0], (5, 4, 4, channels)))
    monkeypatch.setattr(wrist_stream.operator_host, "OperatorDecisions", FakeActor)
    monkeypatch.setattr(operator_progress.hands, "estimate_limbs", lambda _: None)
    monkeypatch.setattr(operator_progress.hands, "estimate_hands", lambda _: np.array([[.2, 0, 0], [-.2, 0, 0]]))
    monkeypatch.setattr(operator_progress, "visible", lambda *_: dict.fromkeys(
        ("cloth", "left_elbow", "right_elbow", "left_hand", "right_hand", "R0", "R1"), []))
    # Only the visual measurement is synthetic. Real Retention and the 20 Hz
    # progress tracker check both jaw motions and all ten subsequent intervals.
    monkeypatch.setattr(wrist_recheck.live.ForearmLive, "_measure", lambda *_: ("tracking", True, True))
    port = tmp_path / "mailbox"
    port.mkdir()
    monkeypatch.setattr(v9_port, "directory", lambda: port)
    monkeypatch.setattr(v9_port, "time", SimpleNamespace(monotonic=lambda: time.monotonic()*30,
                                                        sleep=lambda _: time.sleep(.002)))

    def run(*, capture=False, accepted=True, frozen=False, capacity=40, variant="alternate"):
        env = FakeEnv(frozen=frozen)
        initial = FakeEnv().reset(seed=18207)[0]
        prefix = np.zeros((3, 2, 9), np.float32)
        prefix[:, 1, 4] = [.1, -.2, .3]
        before = dict(initial, grasp_pose_base=initial["grasp_pose_base"].copy())
        if not accepted:
            before["grasp_pose_base"][0, 0] += .03
        inputs = dict(initial=initial, refs=[], before=before, reference=lambda _: initial, prefix=prefix)
        meta = dict(mode="capture" if capture else "advance", parent=PARENT, lead="left",
                    variant=variant, limit=capacity if capture else wrist_stream.TEST+wrist_stream.horizon(variant))

        if variant in wrist_stream.FOCUS:
            meta.update(focus_steps=1200, limit=2832)

        def calibrate(progress, anchor, references):
            assert not capture and anchor is initial
            progress.reference = anchor
            progress.axis = np.array([1., 0., 0.])

        def optics(progress, obs, jaws):
            return dict(closed=obs["gripper_close_command"].reshape(2).tolist(),
                        jaw_order_left_to_right=["R0", "R1"],
                        cloth={jaw: dict(views=[0, 1]) for jaw in ("R0", "R1")},
                        wrists={side: dict(multi_view=True) for side in ("left", "right")})

        monkeypatch.setattr(wrist_recheck, "_calibrate", calibrate)
        monkeypatch.setattr(wrist_recheck, "_snapshot", optics)
        done = Event()
        stop = SimpleNamespace(wait=lambda _: done.wait(.002), is_set=done.is_set)

        def serve():
            try:
                wrist_stream.serve(port, tmp_path/"private", stop, tmp_path, inputs, meta)
            except Exception:
                (port/"failed").touch()
                raise

        result = tmp_path / "result"
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(serve)
            try:
                wrist_sim.run_trial(env, meta, result, v9_port, wrist_slot, pilot)
            finally:
                done.set()
                future.result(timeout=5)
        assert not list(port.glob("sample-*.npz"))
        completion = json.loads((result/"completion.json").read_bytes())
        assert completion["steps"] == len(env.actions)
        assert completion["observation_sha256"] == v9_service.obs_hash(env._last_observation)
        events = [json.loads(p.read_bytes()) for p in sorted((tmp_path/"events").glob("*.json"))]
        with h5py.File(result/"rgbd.hdf5") as f:
            n = len(env.actions)
            assert f.attrs["complete"] and f.attrs["branch"]
            assert len(f["actions"]) == n and all(len(f[k]) == n+1 for k in pilot.RGBD_FIELDS)
            np.testing.assert_array_equal(f["actions"][:], np.asarray(env.actions).reshape(-1, 2, 9))
            np.testing.assert_array_equal(f["previous_action"][1:], f["actions"][:])
            np.testing.assert_allclose(np.diff(f["simulation_time_s"][:]), .05, atol=1e-7)
        return completion, events, env
    return run


@pytest.mark.parametrize("capacity", [15, 40])
def test_capture_real_port_cadence_and_fresh_slot(harness, tmp_path, capacity):
    completion, events, env = harness(capture=True, capacity=capacity)
    assert completion["status"] == "save"
    assert [e["absolute_step"] for e in events] == [0, 3, 4, 5, 15]
    assert [e["executed"] for e in events[:-1]] == [3, 1, 1, 10]
    np.testing.assert_allclose(np.asarray(env.actions)[:3, 1, 4], [.1, -.2, .3])
    assert wrist_recheck.supported_start(events[-1]["support_20hz"])
    receipt = wrist_slot.verify_slot(tmp_path/"slot/slot_wrist.npz", parent=PARENT)
    assert receipt["step"] == 15 and receipt["observation_sha256"] == completion["observation_sha256"]
    with h5py.File(tmp_path/"result/rgbd.hdf5") as f:
        for previous, current in zip(events, events[1:]):
            digest = hashlib.sha256()
            for k in range(previous["absolute_step"]+1, current["absolute_step"]):
                digest.update(bytes.fromhex(v9_service.obs_hash({key: f[key][k] for key in pilot.RGBD_FIELDS})))
            assert digest.hexdigest() == current["sample_sha256"]


def test_refused_restore_makes_no_dispatch(harness, tmp_path):
    completion, _, env = harness(accepted=False)
    assert completion["status"] == "rejected" and not env.actions
    diagnostic = json.loads((tmp_path/"restore-check.json").read_bytes())
    assert not diagnostic["accepted"] and diagnostic["jaw_delta_mm"][0] == pytest.approx(30)
    assert not (tmp_path/"private").exists()


def test_no_measured_motion_exhausts_recheck(harness):
    completion, events, _ = harness(frozen=True)
    assert completion["status"] == "rejected" and completion["steps"] == 400
    assert {e["phase"] for e in events[:-1]} == {"recheck"}


def test_full_ninety_seconds_after_recheck(harness, tmp_path):
    completion, events, _ = harness()
    assert json.loads((tmp_path/"restore-check.json").read_bytes())["accepted"]
    assert completion["status"] == "complete" and completion["steps"] == 12 + 1800
    assert [e["phase"] for e in events[:3]] == ["recheck"]*3
    assert not events[0]["support_20hz"]["tests"]
    advance = events[3:-1]
    assert wrist_recheck.supported_start(advance[0]["support_20hz"])
    assert [e["step"] for e in advance] == list(range(0, 1800, 80))
    assert all(e["absolute_step"] == e["step"]+12 and e["phase"] == "advance" for e in advance)
    assert sum(e["executed"] for e in advance) == 1800 and advance[-1]["executed"] == 40
    assert events[-1]["stop"] == "complete"
    assert not (tmp_path/"slot").exists()


@pytest.mark.parametrize("value", [True, "0", None, float("nan"), float("inf"), 1 + 1e-9, -1.1])
def test_refuse_malformed_rows_before_float32_conversion(value):
    rows = np.zeros((2, 2, 9)).tolist()
    rows[1][0][5] = value
    with pytest.raises(ValueError):
        wrist_sim.validate(dict(step=3, rows=rows), 3, 10, "capture")


@pytest.mark.parametrize("reply", [
    None, {}, dict(step=True, stop="save"), dict(step=1., stop="save"), dict(step=0, stop="save"),
    dict(step=1, rows=[]), dict(step=1, rows=[[[0]*9]]), dict(step=1, rows=[[[0]*9]*2]*81),
    dict(step=1, stop="save", rows=[[[0]*9]*2]), dict(step=1, stop="complete"),
    dict(step=1, stop="save", folder="untrusted"),
])
def test_malformed_replies(reply):
    with pytest.raises(ValueError):
        wrist_sim.validate(reply, 1, 3000, "capture")


@pytest.mark.parametrize("step,mode,reply", [
    (0, "capture", {"stop": "save"}), (1799, "advance", {"stop": "complete"}),
    (12, "advance", {"stop": "save"}), (2999, "capture", {"rows": [[[0]*9]*2]*2}),
])
def test_forbidden_boundary(step, mode, reply):
    with pytest.raises(ValueError):
        wrist_sim.validate(dict(step=step, **reply), step, 3000, mode)


def test_invalid_host_reply_leaves_no_commit(tmp_path):
    env = FakeEnv()
    port = SimpleNamespace(request=lambda obs, k: dict(step=k, stop="save"))
    with pytest.raises(ValueError):
        wrist_sim.run_trial(env, dict(mode="capture", limit=3, parent=PARENT), tmp_path/"result",
                            port, wrist_slot, pilot)
    assert not env.actions and not (tmp_path/"slot").exists()
    assert not (tmp_path/"result/completion.json").exists()
    with h5py.File(tmp_path/"result/rgbd.hdf5") as f:
        assert not f.attrs["complete"]


def test_public_prefix_stops_at_jaw_divergence_or_grip_loss():
    obs = FakeEnv().reset(seed=18207)[0]
    prefix = np.zeros((42, 2, 9), np.float32)
    assert len(wrist_stream.source_step(20, prefix, obs, obs)) == 20
    assert len(wrist_stream.source_step(40, prefix, obs, obs)) == 2
    assert wrist_stream.source_step(42, prefix, obs, obs) is None
    shifted = obs["grasp_pose_base"].copy()
    shifted[1, 0] += .031
    for current in [dict(obs, grasp_pose_base=shifted),
                    dict(obs, gripper_close_command=np.array([[True], [False]]))]:
        assert wrist_stream.source_step(20, prefix, current, obs) is None


@pytest.mark.parametrize("case", ["capture", "advance", "focus", "receipt", "slot", "parent"])
def test_runner_loader_and_port_layout(monkeypatch, tmp_path, case):
    """Exercise the runner's standalone imports and setup before a fake constructor."""
    branches = tmp_path/"wrist-branches"
    entry = tmp_path/"participant"/"exercise"
    (entry/"bundle").mkdir(parents=True)
    token = "a"*32
    (entry/"port.txt").write_text(token)
    for name, module in [("pilot.py", pilot), ("wrist_slot.py", wrist_slot), ("bundle/v9_port.py", v9_port)]:
        (entry/name).write_bytes(Path(module.__file__).read_bytes())
        # Exercise the loader's search path even when run after unrelated tests.
        monkeypatch.setitem(sys.modules, Path(name).stem, None)
        del sys.modules[Path(name).stem]
    monkeypatch.setattr(sys, "path", sys.path.copy())
    monkeypatch.setattr(wrist_sim, "__file__", str(entry/"wrist_sim.py"))
    monkeypatch.setattr(wrist_sim, "Path", lambda p: branches if p == "/output/wrist-branches" else Path(p))
    for key, value in dict(PHYRC_SOURCE_COMMIT=wrist_slot.CP3, PHYRC_SOURCE_DIRTY="0",
                           HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1").items():
        monkeypatch.setenv(key, value)
    meta = dict(mode="capture", parent=PARENT, limit=3000)
    path = None
    if case != "capture":
        source = FakeEnv()
        source.reset(seed=18207)
        obs = source.step(np.zeros((2, 9), np.float32))[0]
        path = wrist_slot.save_slot(source, branches/"saved"/"slot", parent=PARENT, step=1,
                                    observation_sha256=wrist_slot.obs_hash(obs))
        meta.update(mode="advance", capture="saved", limit=2200,
                    receipt_sha256=pilot.sha256(path.with_name("receipt.json")))
        if case == "focus":
            meta.update(variant="exit-right", resume="prior", prefix_steps=32, focus_steps=1200, limit=2832)
        if case == "receipt":
            meta["receipt_sha256"] = "f"*64
        elif case == "slot":
            path.write_bytes(b"changed")
        elif case == "parent":
            meta["parent"] = "dev18207_ffffff000000"
    (entry/"setup.json").write_text(json.dumps(meta))
    calls = []
    env = FakeEnv()

    def constructor(**options):
        calls.append(options)
        return env

    scorer = object()

    def for_policy(current, output):
        assert current is env and output == branches/entry.name/"result/episodes"
        return scorer

    def execute(current, config, result, port, slot, recorder, *, session):
        assert session is (scorer if case == "focus" else None)
        assert current is env and config == meta and result == branches/entry.name/"result"
        assert sys.modules["v9_port"].directory() == Path("/output")/("v9port-"+token)
        assert port.sample is sys.modules["v9_port"].sample
        assert slot.CP3 == wrist_slot.CP3 and recorder.RGBD_FIELDS == pilot.RGBD_FIELDS

    monkeypatch.setitem(sys.modules, "Policy.evaluation_live",
                        SimpleNamespace(EvaluationSession=SimpleNamespace(for_policy=for_policy)))
    monkeypatch.setitem(sys.modules, "Policy.environment", SimpleNamespace(DressingEnv=constructor))
    monkeypatch.setitem(sys.modules, "Env_Config.Randomization",
                        SimpleNamespace(spawn_randomization_enabled=lambda: True))
    monkeypatch.setitem(sys.modules, "policy_cli", SimpleNamespace(install_failure_handler=lambda: None))
    monkeypatch.setattr(wrist_sim, "run_trial", execute)
    if case in {"capture", "advance", "focus"}:
        wrist_sim.main()
        assert calls == [dict(profile="actor_rgbd", initial_slot=path, max_episode_steps=meta["limit"]+1)]
        assert env._closed
    else:
        with pytest.raises(ValueError):
            wrist_sim.main()
        assert not calls


@pytest.mark.parametrize("case", ["rejected", "zero", "measurement_error", "interrupted"])
def test_restored_diagnostic_is_simulator_local(harness, tmp_path, case):
    env = FakeEnv()
    meta = dict(mode="advance", parent=PARENT, capture="synthetic", resume="prior",
                variant="exit-left", focus_steps=1200, prefix_steps=32, limit=2832)
    result = tmp_path/"result"
    calls = []

    class Session:
        active = False

        def start(self, context):
            assert not env.actions
            calls.append(context)
            self.active = True

        def finish(self, **kw):
            assert self.active
            self.active = False
            calls.append(kw)
            return dict(valid=case != "zero")

    session = Session()

    def request(obs, step):
        assert session.active and not any("score" in k for k in obs)
        if case == "interrupted":
            raise RuntimeError("interrupted")
        if case == "measurement_error":
            session.active = False
        if step or case == "zero":
            return dict(step=step, stop="rejected")
        return dict(step=step, rows=np.zeros((1, 2, 9)).tolist())

    def run():
        wrist_sim.run_trial(env, meta, result, SimpleNamespace(request=request),
                            wrist_slot, pilot, session=session)

    if case in ("interrupted", "measurement_error"):
        with pytest.raises(RuntimeError, match="interrupted|measurement failed"):
            run()
        assert not (result/"completion.json").exists()
        if case == "interrupted":
            assert calls[-1] == dict(valid=False, take_final=False, reason="development_sleeve_aborted")
        else:
            assert len(calls) == 1
    else:
        run()
        assert calls[-1] == dict(reason="development_sleeve_rejected")
        assert "score" not in (result/"completion.json").read_text()
    assert not session.active
    assert calls[0] == dict(parent=PARENT, capture="synthetic", resume="prior", variant="exit-left",
                            prefix_steps=32, purpose="restored_sleeve_diagnostic", run=tmp_path.name,
                            source_commit=wrist_slot.CP3, leaderboard_eligible=False)
