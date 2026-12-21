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
    monkeypatch.setattr(w, 'preflight', lambda base, lane: (base, 'image', ({}, {}, 'sha')))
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
