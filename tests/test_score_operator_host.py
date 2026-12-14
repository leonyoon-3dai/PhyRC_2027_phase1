"""Offline dispatch, rotation, provenance and replay for the direct operator."""
from copy import deepcopy
import hashlib
import json

import h5py
import numpy as np
import pytest

from participant.initial_experiment.training_capture import ACTOR_CONFIG
from participant.score_first import direct, operator_host as host, v9_service as service


def sample():
    return {k: np.zeros(shape, dtype=dtype) for k, (dtype, shape) in service.RGBD_FIELDS.items()}


def command():
    return dict(stage="approach", lead="undecided", first_hand="outside", second_hand="outside",
                observation="Jaws low.", intent="Lift.", check="Table clearance.",
                segments=[dict(steps=20, action=[[0, 0, 0, .2, 0, 0, 0, 0, -1],
                                                 [0, 0, 0, .1, 0, 0, 0, 0, -1]])]*4)


def sha(data):
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def fake(monkeypatch):
    class Actor:
        changes = {}
        closed = []
        prompts = []

        def __init__(self, path, model, effort, timeout, binary_path):
            assert (model, effort, timeout) == ("gpt-6.3-astra", "ultra", 360)
            self.calls = 0
            self.events = path
            path.mkdir()

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.closed.append(self.calls)

        def invoke(self, prompt, images, schema):
            assert schema == host.SCHEMA and len(images) == 5
            self.prompts.append(prompt)
            event = dict(type="item.completed", item=dict(type="agent_message", text=json.dumps(command())))
            (self.events/f"{self.calls:06d}.jsonl").write_text(json.dumps(event))
            self.calls += 1
            return dict(**ACTOR_CONFIG, decision=command(), session_id="private-"+self.events.name,
                        response_model=None, cli_usage_model=ACTOR_CONFIG["model"],
                        usage=dict(input_tokens=22*self.calls, output_tokens=3*self.calls),
                        prompt_sha256=sha(prompt.encode()), extra="secret") | self.changes
    monkeypatch.setattr(host.codex_actor, "Actor", Actor)
    monkeypatch.setattr(host.codex_actor, "project_binary", lambda root: root/"fake")
    monkeypatch.setattr(host.astra63, "digest", lambda f: next(iter(host.astra63.CLI)))
    monkeypatch.setattr(host.operator_sensors, "telemetry", lambda *_:
                        dict(jaw_T=[[0]*3]*2, base_T=[[1]*3]*2, base_yaw_T_deg=[0, 0],
                             finger_origin_spacing=[4, 5]))
    return Actor


def test_rotation_and_memory(tmp_path, fake):
    with host.OperatorDecisions(tmp_path/"private") as op:
        op.initial = sample()
        for i in range(9):
            record = op.decide(op.initial, i*80)
            assert "private-" not in json.dumps(record) and "secret" not in json.dumps(record)
            assert (record["window"], record["index"]) == divmod(i, 8)
        assert fake.closed == [8]
        assert "Direct two-robot operator" in fake.prompts[0] and "recent_dispatches" in fake.prompts[8]
        assert "since_previous_command" in fake.prompts[1] and "spacing_change" in fake.prompts[8]
        assert "Direct two-robot operator" not in fake.prompts[7]
        packet = json.loads(fake.prompts[8].split("Public observation\n")[-1])
        assert packet["hand_reports"] == [dict(step=0, lead="undecided", first_hand="outside",
                                              second_hand="outside", observation="Jaws low.")]
    assert fake.closed == [8, 1]


def test_measured_turn_across_heading_wrap():
    a = dict(jaw_T=[[0]*3]*2, base_T=[[1]*3]*2, base_yaw_T_deg=[179, -175], finger_origin_spacing=[4, 5])
    assert host.delta(a, dict(a, base_yaw_T_deg=[-165, 175]))["base_turn_deg"] == [16, -10]


def test_hand_report_required_live_preserves_legacy_replay():
    choice = command()
    legacy = {k: v for k, v in choice.items() if k not in direct.REPORT}
    for old in [legacy, dict(legacy, lead="left", first_hand="testing")]:
        np.testing.assert_array_equal(direct.decode(old, 0), direct.decode(choice, 0))
        with pytest.raises(ValueError, match="Missing two-hand"):
            direct.validate_live(old)
    for field in direct.REPORT:
        for bad in (dict(legacy, **{field: choice[field]}), dict(choice, **{field: "impossible"})):
            with pytest.raises(ValueError):
                direct.validate(bad)


@pytest.mark.parametrize("change", [dict(effort="high"), dict(response_model="different"),
                                     dict(cli_usage_model=None), dict(prompt_sha256="0"*64),
                                     dict(decision=command() | dict(intent="Different.")),
                                     dict(usage=dict(input_tokens=0, output_tokens=1))])
def test_no_degraded_call_or_retry(tmp_path, fake, change):
    fake.changes.update(change)
    with host.OperatorDecisions(tmp_path/"private") as op:
        op.initial = sample()
        with pytest.raises(ValueError):
            op.decide(op.initial, 0)
        with pytest.raises(RuntimeError):
            op.decide(op.initial, 0)
    assert fake.closed == [1]


@pytest.mark.parametrize("step", [0, 1])
def test_no_prefix_or_nonpublic_fields(tmp_path, fake, step):
    with host.OperatorDecisions(tmp_path/"private") as op:
        op.initial = sample()
        with pytest.raises(ValueError):
            op.decide(op.initial if step else dict(op.initial, seed=42), step)
    assert not fake.prompts


@pytest.mark.parametrize("steps", [1800, 2400])
def test_full_trace(tmp_path, fake, steps):
    result = tmp_path/"result"
    result.mkdir()
    obs = sample()
    records = []
    actions = np.empty((steps, 2, 9), np.float32)
    with host.OperatorDecisions(tmp_path/"private", horizon=steps) as op:
        op.initial = sample()
        for k in range(0, steps, 80):
            obs["simulation_time_s"] = np.array(.05*k)
            if k:
                obs["previous_action"] = actions[k-1]
            record = op.decide(obs, k)
            records.append(record | dict(initial_sha256=service.obs_hash(op.initial),
                                         observation_sha256=service.obs_hash(obs)))
            actions[k:k+80] = direct.decode(record["decision"], k, steps)
            prompt = fake.prompts[-1]
            packet = json.loads(prompt.split("Public observation\n")[-1])
            assert packet["ticks_left"] == steps-k
            if record["index"] == 0:
                assert f"{steps//20} s ({steps} ticks)" in prompt
    np.savez(result/"actions.npz", actions=actions)
    with h5py.File(result/"rgbd.hdf5", "w") as f:
        f.attrs.update(complete=True, policy_hz=20, n_obs=steps+1, n_actions=steps)
        for name, (dtype, shape) in service.RGBD_FIELDS.items():
            f.create_dataset(name, shape=(steps+1, *shape), dtype=dtype)
        f["actions"] = actions
        f["previous_action"][1:] = actions
        f["simulation_time_s"][:] = np.arange(steps+1)*.05
    service.verify(records, tmp_path, operator=True, horizon=steps)
    assert all(r["commanded_sha256"] == r["interval_actions_sha256"] for r in records)
    if steps == 2400:
        assert fake.closed == [8, 8, 8, 6] and len(records) == 30
        assert records[-1]["ticks"] == 80 and records[-1]["horizon_cut"] == 0
        with pytest.raises(ValueError):
            service.verify(records, tmp_path, operator=True)
        return
    assert fake.closed == [8, 8, 7] and len(records) == 23
    assert records[-1]["ticks"] == 40 and records[-1]["horizon_cut"] == 40
    for change in (dict(step=1), dict(window=1), dict(horizon_cut=1), dict(ticks=79),
                   dict(events_sha256="x"*64), dict(index=1), dict(effort="high")):
        with pytest.raises(ValueError):
            service.verify([records[0] | change, *records[1:]], tmp_path, operator=True)
    changed = deepcopy(records)
    changed[0]["decision"]["segments"][0]["action"][0][0] = .01
    changed[0]["commanded_sha256"] = sha(direct.decode(changed[0]["decision"], 0).tobytes())
    with pytest.raises(ValueError, match="does not cover"):
        service.verify(changed, tmp_path, operator=True)
    with pytest.raises(ValueError):
        service.verify(records[:-1], tmp_path, operator=True)
