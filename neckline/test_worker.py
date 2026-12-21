"""Offline checks. No Docker, credentials, Isaac or recorded human data."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import runpy
import shutil
from threading import Event

import numpy as np
import pytest

from neckline import worker as w
from participant.score_first import wrist_sim, v9_port
from participant.table_pickup_pilot import eval_isaac as pilot


def fixture():
    actions = np.zeros((w.STORED, 2, 9), np.float32)
    actions[:w.APPROACH, :, 0] = .5
    actions[w.APPROACH:, :, 1] = .25
    poses = np.zeros((w.STORED + 1, 2, 7), np.float32)
    poses[:, :, 3] = 1.
    return dict(actions=actions, reference_steps=np.array([0, 15, 31]),
                base_pose_world=poses, grasp_pose_base=poses.copy(),
                gripper_close_command=np.ones((w.STORED + 1, 2, 1), bool))


def test_settle_calibration_and_drift():
    source = fixture()
    arrays = w.with_settle(source)
    assert len(arrays['actions']) == 3692
    assert not arrays['actions'][2895:2925].any()
    assert np.array_equal(arrays['actions'][2925:], source['actions'][2895:])
    assert len(arrays['grasp_pose_base']) == 3693
    replay = w.Replay(arrays, {})
    obs = {k: arrays[k][0].copy() for k in w.POSE_KEYS}
    assert len(replay.dispatch(obs, 0)[0]) == 15
    assert len(replay.dispatch(obs, 15)[0]) == 16
    assert len(replay.dispatch(obs, 2894)[0]) == 1
    obs['grasp_pose_base'][0, 0] += .031
    assert replay.dispatch(obs, 20) == (None, 'grasp_diverged')
    assert replay.dispatch(obs, 3692) == (None, 'grasp_diverged')


def test_continuation_clock_and_credit():
    state = w.transfer_progress(dict(advance_at=60, pull_at=90), w.PREFIX + 100)
    assert state['advance_at'] == 3752 and state['pull_at'] == 3782
    with pytest.raises(ValueError):
        w.transfer_progress(dict(advance_at=5, pull_at=2), w.PREFIX + 20)
    with pytest.raises(ValueError):
        w.transfer_progress(dict(advance_at=None, pull_at=None), w.PREFIX + 401)
    awards = [dict(item='first_sleeve', phase='recheck', points=5),
              dict(item='second_sleeve', phase='continuation', points=5)]
    score = w.released_credit(dict(advance_at=21, awards=awards, continuation_breakdown={'first_sleeve': 0},
                                   continuation_sleeve_points=5, raw_points=15))
    assert score == dict(before_sleeve=5, new_first=0, new_sleeve=5, raw_points=15)


def test_check_only_does_not_start_or_reserve(tmp_path, monkeypatch):
    monkeypatch.setattr(w, 'preflight', lambda base, lane, parent: (base, 'image', (fixture(), {}, 'sha')))
    w.main(['--lane', 'A', '--base', str(tmp_path), '--pair', 'pair1', '--check-only'])
    assert not list(tmp_path.iterdir())


@pytest.mark.skipif(not shutil.which('ffmpeg') or not shutil.which('ffprobe'), reason='needs ffmpeg')
def test_port_recorder_and_blocked_cut(tmp_path):
    # An eight-tick, two-boundary CPU scene. Change one grip intentionally.
    port = tmp_path / 'port'
    port.mkdir()
    arrays = w.with_settle(fixture())
    arrays['reference_steps'] = np.array([0, 8, 18])
    result = tmp_path / 'result'
    stop = Event()

    class Port:
        @staticmethod
        def request(obs, step):
            return v9_port.exchange(port, obs, step)

        @staticmethod
        def sample(obs, step):
            pass

    class Env:
        def reset(self, seed):
            self.tick = 0
            self.obs = {k: np.zeros(shape, dtype) for k, (dtype, shape) in pilot.RGBD_FIELDS.items()}
            for k in w.POSE_KEYS:
                self.obs[k] = arrays[k][0].copy()
            self.obs['rgb'][:, :, :, 0] = (np.arange(5) * 50)[:, None, None]
            return self.obs, {}

        def step(self, action):
            self.tick += 1
            self.obs['previous_action'] = action
            self.obs['simulation_time_s'] = np.float64(self.tick / 20)
            if self.tick == 8:
                self.obs['gripper_close_command'][0, 0] = False
            return self.obs, None, False, False, None

    def host():
        try:
            return w.serve(port, tmp_path, 'A', arrays, {}, stop)
        finally:
            (port / 'failed').touch()

    with ThreadPoolExecutor(max_workers=1) as pool:
        task = pool.submit(host)
        try:
            wrist_sim.run_trial(Env(), dict(mode='replay', limit=w.LIMIT), result, Port, w.wrist_slot, pilot)
        finally:
            stop.set()
        progress, sent, digest, proof = task.result()
    assert progress['reason'] == 'grasp_diverged' and proof is None
    assert w.read(result / 'completion.json')['observation_sha256'] == digest
    assert (tmp_path / 'preview.jpg').is_file()
    with w.h5py.File(result / 'rgbd.hdf5') as trace:
        arrays, recorded = w.wrist_verify._trace(trace, 8, w.LIMIT)
        assert np.array_equal(recorded, sent)
        image = w.montage(arrays['rgb'][0], 'A', 0, 'approach')
        assert image.getpixel((280, 40))[0] == 200  # R1 left
        assert image.getpixel((530, 40))[0] == 150  # R0 right
        w.encode(trace, 8, 'A', None, tmp_path / 'video.mp4')
    assert (tmp_path / 'video.mp4').stat().st_size > 500


def test_official_credit_boundary(tmp_path):
    # Reuse the existing deterministic CP3 measurement fixture. No new scores
    # may be credited for the release, regrasp or first boundary of a pull.
    root = Path(__file__).resolve().parents[1]
    if not (root / w.sleeve_score.SCORER).is_file():
        pytest.skip('sparse checkout omits official scorer')
    fixture = runpy.run_path(str(root / 'tests/test_score_sleeve_score.py'))
    run, _ = fixture['trial'](tmp_path, events={100: ['left.through'], 101: ['right.through']})
    meta = w.read(run / 'launch.json')['meta']
    diag = dict(steps=1300, advance_at=100, replay_steps=80, target=None, status='complete')
    report, samples = w.sleeve_score._episode(run, meta, diag)
    events = w.sleeve_score._replay(samples, report, diag, w.sleeve_score._official(run))
    w.sleeve_score._summarize(diag, report['result'], events)
    assert w.released_credit(diag) == dict(before_sleeve=5, new_first=0, new_sleeve=5, raw_points=10)


@pytest.mark.parametrize('move', [True, False])
def test_recompute_opposite_jaw_tests_from_live_frames(tmp_path, monkeypatch, move):
    data = fixture()
    np.savez(tmp_path/'replay.npz', **data)
    w.write(tmp_path/'ready.json', dict(replay_sha256=w.digest(tmp_path/'replay.npz')))
    folder = tmp_path/'records'/w.ADVANCE/'events'
    folder.mkdir(parents=True)
    for at, n in [(0, 5), (5, 5), (10, 14), (24, 1)]:
        decision = dict(lead='left', first_hand='testing' if at == 0 else 'retained',
                        second_hand={0: 'unknown', 5: 'testing'}.get(at, 'retained'),
                        observation='Test', intent='Hold', check='Both',
                        stage='elbow' if at == 24 else 'retain',
                        segments=[dict(action=data['actions'][w.APPROACH + at].tolist(), steps=n)])
        w.write(folder/f'{at:04d}.json', dict(step=at, absolute_step=at, executed=n,
                                              decision=decision, phase='recheck'))
    expanded, choices, _ = w.load_replay(tmp_path)
    replay = w.Replay(expanded, choices)

    def calibrate(progress, initial, references):
        progress.axis = np.array([1., 0., 0.])
        progress.reference = {}
        progress.depth._measure = lambda obs, step: ('tracking', True, True)

    monkeypatch.setattr(w.wrist_recheck, '_calibrate', calibrate)
    for i in range(25):
        obs = {k: expanded[k][w.WRIST + i].copy() for k in w.POSE_KEYS}
        obs['simulation_time_s'] = (w.WRIST + i) / 20
        obs['grasp_pose_base'][:, 0] = [-.010 + .006 * (move and i >= 10),
                                         .010 - .006 * (move and i >= 5)]
        rows, reason = replay.dispatch(obs, w.WRIST + i)
    if move:
        assert reason is None and replay.progress.started == 24
        assert rows.shape == (1, 2, 9) and set(replay.proof['tests']) == {'left', 'right'}
    else:
        assert rows is None and reason == 'wrist_tests_unconfirmed'


@pytest.mark.parametrize('prefix', [w.PREFIX, 10001])
def test_max_is_bound_to_each_current_frame_and_bounded_options(tmp_path, monkeypatch, prefix):
    from neckline import advisor
    seen = []
    folder = tmp_path / 'B'
    folder.mkdir()
    plan = advisor.first_plan()
    if prefix != w.PREFIX:
        plan.update(parent=dict(pair='n01', lane='A', step=prefix, sha256='f'*64),
                    objective=dict(stage='neck', side='both'))
    objective = plan.get('objective')
    phase = 'neck' if objective else 'release'
    strategy = plan['lanes']['B']
    w.write(tmp_path / 'plan.json', plan)

    def fake_call(path, effort, prompt, schema, pictures, **kwargs):
        path.mkdir()
        assert effort == 'max' and not kwargs['stop'].is_set()
        with w.Image.open(pictures[-1]) as picture:
            seen.append(picture.getpixel((280, 40))[0])
        reply = dict(action='proceed', note='Synthetic.')
        w.write(path / 'response.json', reply)
        w.write(path / 'receipt.json', dict(model='gpt-6.3-astra', effort=effort,
                usage={'input_tokens': 1}, status='verified'))
        return reply

    monkeypatch.setattr(advisor.astra, 'ask', fake_call)

    class Control:
        def tick(self, obs):
            tick = obs['tick']
            features = dict(tick=tick, objective=objective)
            choice = gate.decide(phase, features, ['proceed', 'stop'])
            return None, dict(features, decision=dict(phase=phase, choice=choice))

    operator, stop = advisor.Operator(folder, 'B', strategy), Event()
    gate = w.MaxGate(operator, folder, 'B', stop, prefix=prefix)
    trace = {key: {} for key in pilot.RGBD_FIELDS}
    with (folder / 'events.jsonl').open('x') as log:
        for i in (15, 45):
            step = prefix + i
            rgb = np.full((5, 256, 256, 3), i, np.uint8)
            obs = {k: np.zeros(shape, dtype) for k, (dtype, shape) in pilot.RGBD_FIELDS.items()}
            obs['rgb'] = rgb
            for key in trace:
                trace[key][step] = obs[key]
            _, state = gate.tick(Control(), dict(rgb=rgb, tick=i), step)
            event = dict(state, step=step, obs_sha256=w.wrist_slot.obs_hash(obs))
            log.write(w.json.dumps(event) + '\n')
    assert seen == [15, 45]
    assert gate.deadline is None and operator.stop is stop
    with pytest.raises(ValueError, match='Stale'):
        gate.decide('release', dict(tick=45), ['stop'])
    w.check_decisions(folder, trace, 2, strategy, prefix, objective)
    if objective:
        with pytest.raises(ValueError, match='inconsistent Max'):
            w.check_decisions(folder, trace, 2, strategy, prefix, dict(stage='front', side='both'))
    with pytest.raises(ValueError, match='recorded observation'):
        w.check_decisions(folder, trace, 2, strategy, prefix+1, objective)
    receipt = folder / 'max/02/try-1/receipt.json'
    content = receipt.read_bytes()
    receipt.write_bytes(content + b' ')
    with pytest.raises(ValueError, match='inconsistent Max'):
        w.check_decisions(folder, trace, 2, strategy, prefix, objective)
    receipt.write_bytes(content)
    trace['rgb'][step][0, 0, 0, 0] = 1
    with pytest.raises(ValueError, match='recorded observation'):
        w.check_decisions(folder, trace, 2, strategy, prefix, objective)


@pytest.mark.parametrize('mode', ['invalid', 'timeout', 'cancel'])
def test_no_late_rsi_action(tmp_path, monkeypatch, mode):
    class Operator:
        def decide(self, phase, features, options, image):
            if mode == 'cancel':
                self.stop.set()
            return 'regrasp' if mode == 'invalid' else 'proceed'

    class Control:
        def tick(self, obs):
            return gate.decide('grasp', dict(tick=10), ['proceed', 'stop'])

    gate = w.MaxGate(Operator(), tmp_path, 'A', Event())
    if mode == 'timeout':
        monkeypatch.setattr(w, 'MAX_WAIT', 0)
    with pytest.raises(ValueError if mode == 'invalid' else TimeoutError):
        gate.tick(Control(), dict(rgb=np.zeros((5, 256, 256, 3), np.uint8)), w.PREFIX + 10)
    assert gate.count == 0 and gate.rgb is None and gate.deadline is None


def test_find_only_current_container(monkeypatch):
    script = '/project/participant/neckline-0123456789ab/worker_sim.py'
    launch = dict(command=['./run.sh', 'python', script], image_id='sha256:abc')
    right = 'a' * 64
    other = 'b' * 64

    def output(cmd, **kwargs):
        if cmd[1] == 'ps':
            return f'{other} path/to/old/new.py\n{right} {script}\n'
        assert cmd[1] == 'inspect' and cmd[-1] == right
        return 'sha256:abc ' + w.json.dumps([script])
    monkeypatch.setattr(w.subprocess, 'check_output', output)
    assert w.container_id(launch) == right
    assert w.container_id(dict(launch, image_id='changed')) is None


def test_two_pair_plans_are_isolated(tmp_path):
    data = {'A': dict(angle='shallow', offset=-22, lift=6),
            'B': dict(angle='down', offset=-22, lift=6)}
    p1, p2 = tmp_path / 'first', tmp_path / 'next'
    for n, path in enumerate((p1, p2)):
        path.mkdir()
        w.write(path / 'plan.json', dict(lanes=data, cue='support', hypothesis='study', lesson=str(n)))
    plan = w.load_strategy(p1 / 'A', 'A')
    assert plan['strategy'] == data['A']
    assert w.load_strategy(p1 / 'B', 'B')['plan_sha256'] == plan['plan_sha256']
    assert w.load_strategy(p2 / 'A', 'A')['plan_sha256'] != plan['plan_sha256']
    data['B']['offset'] = 80
    w.write(p2 / 'plan.json', dict(lanes=data, cue='support'))
    with pytest.raises(ValueError):
        w.load_strategy(p2 / 'A', 'A')


def test_deadline_stops_only_own_simulation_and_active_operator(tmp_path, monkeypatch):
    """Real local child process, synthetic waiting model, no Docker or network."""
    import sys
    from neckline import advisor
    port = tmp_path / 'port'
    port.mkdir()
    plan = advisor.first_plan()
    w.write(tmp_path / 'plan.json', plan)
    private = tmp_path / 'A'
    private.mkdir()
    launch = dict(run='synthetic', image_id='test', lane='A', command=[
        sys.executable, '-c', 'import time; time.sleep(25)'],
        rsi=dict(strategy=plan['lanes']['A']), meta=dict(prefix_steps=w.PREFIX))
    ended = Event()

    def busy(port, folder, lane, arrays, choices, stop, *, gate, strategy, objective):
        gate.deadline = w.time.monotonic() - 1.
        if gate.operator.stop.wait(3):
            ended.set()

    monkeypatch.setattr(w, 'serve', busy)
    monkeypatch.setattr(w, 'container_id', lambda _: None)
    with pytest.raises(TimeoutError, match='Max decision timed out'):
        w.simulate(tmp_path, private, port, launch, {}, {})
    assert ended.is_set() and (port / 'failed').exists()
    pid = w.read(private / 'runtime.json')['pid']
    with pytest.raises(ChildProcessError):
        w.os.waitpid(pid, w.os.WNOHANG)


def test_parent_clock_and_manifest(tmp_path, monkeypatch):
    from neckline import advisor
    plan = advisor.first_plan()
    plan.update(parent=dict(pair='n01', lane='B', step=10001, sha256='f'*64),
                objective=dict(stage='opposite', side='left'))
    folder = tmp_path / 'runs' / 'n02' / 'A'
    folder.mkdir(parents=True)
    w.write(folder.parent / 'plan.json', plan)
    rsi = w.load_strategy(folder, 'A')
    assert rsi['parent'] == plan['parent'] and rsi['objective'] == plan['objective']
    root = tmp_path / 'A'
    monkeypatch.setattr(w, 'capture', lambda *_: 'test')
    entry, _, _, launch = w.reserve(root, folder, 'A', 'image', 'f'*64, rsi)
    meta = w.read(entry / 'setup.json')
    assert launch['rsi'] == rsi and launch['meta'] == meta
    assert (meta['prefix_steps'], meta['limit']) == (10001, 11201)
    progress = w.transfer_progress(dict(advance_at=0, pull_at=12), 11201, 10001)
    assert (progress['advance_at'], progress['pull_at']) == (10001, 10013)
    with pytest.raises(ValueError, match='trial clock'):
        w.transfer_progress(dict(advance_at=0, pull_at=12), 11202, 10001)


@pytest.mark.parametrize('drift', ['initial', 'grip', 'last', None])
def test_parent_replay_exact_handoff_without_extra_settle(tmp_path, monkeypatch, drift):
    """Exercise host and CP3 port across a synthetic release and followup."""
    from neckline import continuation
    port = tmp_path / 'port'
    port.mkdir()
    stop = Event()
    data = fixture()
    cut = 9
    data = {k: data[k][:cut+1] for k in w.POSE_KEYS} | {'actions': data['actions'][:cut]}
    data['gripper_close_command'][3:, 0, 0] = False
    objective = dict(stage='opposite', side='right')
    strategy = dict(angle='flat', offset=0, lift=6)
    passed = []

    class Operator:
        def decide(self, phase, features, options, image):
            assert phase == 'opposite' and features['tick'] == 0 and options == ['proceed', 'stop']
            assert image.getpixel((280, 40))[0] == cut
            return 'proceed'

    gate = w.MaxGate(Operator(), tmp_path, 'B', stop, prefix=cut)

    class Followup:
        def __init__(self, **kw):
            assert set(kw) == {'variant', 'strategy', 'objective', 'reference', 'decide'}
            assert kw['objective'] == objective and kw['strategy'] == strategy and kw['variant'] == 'B'
            assert kw['reference']['simulation_time_s'] == 0
            self.decide = kw['decide']

        def tick(self, obs):
            tick = len(passed)
            passed.append(obs['simulation_time_s'])
            info = dict(tick=tick, stage='opposite', advance_at=0, pull_at=0, pull_sets=tick)
            if tick:
                return None, info
            choice = self.decide('opposite', dict(tick=0), ['proceed', 'stop'])
            info['decision'] = dict(phase='opposite', choice=choice)
            return np.ones((2, 9), np.float32), info

    monkeypatch.setattr(continuation, 'Followup', Followup)

    def host():
        try:
            return w.serve(port, tmp_path, 'B', data, {}, stop, gate=gate,
                           strategy=strategy, objective=objective)
        finally:
            (port / 'failed').touch()

    requests = []
    with ThreadPoolExecutor(max_workers=1) as pool:
        task = pool.submit(host)
        step = 0
        try:
            while step <= cut + 1:
                requests.append(step)
                obs = {k: np.zeros(shape, dtype) for k, (dtype, shape) in pilot.RGBD_FIELDS.items()}
                obs.update({k: data[k][min(step, cut)].copy() for k in w.POSE_KEYS})
                obs['rgb'].fill(step)
                obs['simulation_time_s'] = np.float64(step/20)
                if drift == 'initial' and step == 0 or drift == 'last' and step == cut:
                    obs['grasp_pose_base'][0, 0] = .031
                if drift == 'grip' and step == 3:
                    obs['gripper_close_command'][0, 0] = True
                reply = v9_port.exchange(port, obs, step)
                if 'stop' in reply:
                    break
                step += len(reply['rows'])
        finally:
            stop.set()
        progress, sent, _, proof = task.result()
    assert np.array_equal(sent[:cut], data['actions'][:step])
    assert proof is None and progress['prefix_steps'] == cut
    if drift:
        assert step == {'initial': 0, 'grip': 3, 'last': 9}[drift]
        assert reply['stop'] == 'rejected' and not passed and gate.count == 0
        assert progress['reason'] == 'grasp_diverged' and progress['advance_at'] is None
    else:
        assert requests == [0, 3, 8, 9, 10] and reply['stop'] == 'complete'
        assert passed == [cut/20, (cut+1)/20] and gate.count == 1
        assert progress['advance_at'] == progress['pull_at'] == cut
        assert sent.shape == (cut+1, 2, 9) and sent[-1].all()


def test_verified_handoff_never_credits_a_replayed_sleeve(tmp_path, monkeypatch):
    """Run the real offline scorer and trace verifier across two synthetic generations."""
    from neckline import advisor, lineage
    repo = Path(__file__).resolve().parents[1]
    if not (repo / w.sleeve_score.SCORER).is_file():
        pytest.skip('sparse checkout omits official scorer')
    trial = runpy.run_path(str(repo / 'tests/test_score_sleeve_score.py'))['trial']
    monkeypatch.setattr(w.check_zip, 'check_source', lambda _: None)
    monkeypatch.setattr(w, 'encode', lambda *args, **kw: args[4].touch())
    parent = None
    events = {3700: ['left.through']}
    for lane in ('A', 'B'):
        root = tmp_path / lane
        plan = advisor.first_plan()
        if parent:
            plan.update(parent=parent, objective=dict(stage='opposite', side='right'))
            events[3705] = ['right.through']
        folder = tmp_path / 'runs' / ('n02' if parent else 'n01') / lane
        folder.mkdir(parents=True)
        w.write(folder.parent / 'plan.json', plan)
        rsi = w.load_strategy(folder, lane)
        prefix = parent['step'] if parent else w.PREFIX
        limit = prefix + w.FOCUS if parent else w.LIMIT
        step = 3710
        run, episode = trial(root, duration=step-100, events=events)
        launch = w.read(run / 'launch.json')
        launch.update(rsi=rsi, lane=lane, files={}, sources={},
                      replay_sha256=parent['sha256'] if parent else 'f'*64)
        launch['meta'].update(prefix_steps=prefix, limit=limit)
        report = w.read(episode / 'result.json')
        report['metadata']['prefix_steps'] = prefix
        w.write(episode / 'result.json', report)
        for path in (folder, run):
            w.write(path / 'launch.json', launch)
        (folder / 'events.jsonl').touch()
        with w.h5py.File(run / 'result/rgbd.hdf5', 'w') as trace:
            trace.attrs.update(branch=True, complete=True, capacity=limit, n_obs=step+1,
                               n_actions=step, policy_hz=20)
            for key, (dtype, shape) in pilot.RGBD_FIELDS.items():
                trace.create_dataset(key, shape=(step+1, *shape), dtype=dtype, chunks=True)
            trace['simulation_time_s'][:] = np.arange(step+1)/20
            actions = np.zeros((step, 2, 9), np.float32)
            actions[3699, 0, 0] = .5
            trace['actions'] = actions
            trace['previous_action'][1:] = actions
            obs_hash = w.wrist_slot.obs_hash({k: trace[k][step] for k in pilot.RGBD_FIELDS})
        end = run / 'result/completion.json'
        w.write(end, dict(w.read(end), observation_sha256=obs_hash))
        progress = dict(step=step, advance_at=prefix, pull_at=prefix+1)
        w.verify(root, folder, root, run, launch, (progress, actions, obs_hash, None))
        result = w.read(folder / 'result.json')
        diag = w.read(folder / 'diagnostic.json')
        assert result['verified'] and result['retained'] and result['added_points'] == 5
        assert result['cp3_success'] is False and diag['cp3_success'] is False
        assert result['added_items'] == (['second_sleeve'] if parent else ['first_sleeve'])
        assert diag['replay_steps'] == prefix
        assert diag['advance_at'] == (prefix if parent else prefix+1)
        assert result['before_sleeve'] == (5 if parent else 0)
        parent = result['prefix']
        assert parent['step'] == max(events)
        assert np.array_equal(lineage.load_prefix(tmp_path, parent)['actions'], actions[:max(events)])
