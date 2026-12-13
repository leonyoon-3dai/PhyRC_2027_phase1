import importlib.util
from zipfile import ZipFile
import numpy as np
from participant.score_first import transfer, package, policy


def test_standalone(tmp_path):
    archive = tmp_path/'direct.zip'
    first = package.package(archive)
    assert first == package.package(tmp_path/'other.zip')
    with ZipFile(archive) as z:
        assert sorted(z.namelist()) == ['hands.py', 'pickup.py', 'policy.py']
        z.extractall(tmp_path)
    spec = importlib.util.spec_from_file_location('candidate', tmp_path/'policy.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    p = module.load_policy(None, None, None)
    assert p.hands is None and p.vla is None


def test_route_translation():
    start = np.array([[.5, -.26, .8], [.5, .26, .8]])
    hands = np.array([[-1., .0, 1.1], [-1., .38, 1.11]])
    stages = transfer.plan(start, np.eye(3), hands)
    assert stages[-1][0] == 'lower'
    assert stages[1][1][:, 0].max() < start[:, 0].min()
    for name, goals, *_ in stages[1:3]:
        assert name in ('clear', 'carry')
        base = goals[:, 0]-policy.REACH
        np.testing.assert_allclose(base-hands[:, 0].mean(), .48)
    # A closer pickup may already have less space. Never retreat by
    # advancing the grippers into the table.
    closer = start - [1., 0., 0.]
    short = transfer.plan(closer, np.eye(3), hands)
    np.testing.assert_allclose(short[1][1][:, :2], closer[:, :2])
    shift = np.array([.5, -.2, 0.])
    translated = transfer.plan(start+shift, np.eye(3), hands+shift)
    for x, y in zip(stages, translated):
        np.testing.assert_allclose(x[1]+shift, y[1])
    assert not transfer.plan(start, np.eye(3), hands[::-1])


def test_turn_keeps_jaws_apart():
    # The jaws are ahead of each turning axis. Translating the bases in
    # opposite directions should cancel the inward sweep over a 50 ms tick.
    arm = np.array([.60, -.08742])
    for cmd in (-.10, 0., .10):
        theta = cmd * .143
        c, s = np.cos(theta), np.sin(theta)
        sweep = np.array([[c, -s], [s, c]]) @ arm - arm
        correction = transfer.turn_compensation(arm, cmd)*.05
        assert np.linalg.norm(sweep + correction) < .0001


def test_short_handoff_and_reset():
    class Fake:
        def __init__(self):
            self.calls = 0

        def reset(self):
            self.calls = 0

        def __call__(self, obs):
            self.calls += 1
            return -np.ones((2, 9))

    vla = Fake()
    controller = transfer.Transfer(policy, lambda obs: None, vla)
    controller.route = [('guide', None, None, None, None, None)]
    for i in range(3):
        a = controller({})
        assert a.shape == (2, 9) and a.dtype == np.float32
        assert np.all(a[:, 8] == 0) and np.max(abs(a)) < .081
    assert vla.calls == 3
    controller.reset()
    assert not vla.calls and controller.route is None and not controller.pickup.held.any()


def test_asymmetric_paths_control_grasp_width(tmp_path):
    start = np.array([[.5, -.26, .8], [.5, .26, .8]])
    hands = np.array([[-1., .0, 1.1], [-1., .38, 1.11]])
    routes = [transfer.plan(start, np.eye(3), hands, e)
              for e in ("both", "lead-r1", "early-r1")]
    baseline, late, early = routes
    for i in range(6):
        np.testing.assert_allclose(late[i][1], baseline[i][1])
        offset = [0, 0, 0, 0, -.035, -.06][i]
        np.testing.assert_allclose(early[i][1], late[i][1]+[0, offset, 0])
    width = np.linalg.norm(late[5][1][1]-late[5][1][0])
    for i in range(6, 9):
        goals = late[i][1]
        np.testing.assert_allclose(goals, early[i][1])
        assert goals[1, 0] < goals[0, 0]
        np.testing.assert_allclose(np.linalg.norm(goals[1]-goals[0]), width)
    # The route moves with the observed hands and bases.
    rotation = np.array([[0., -1., 0.], [1., 0., 0.], [0., 0., 1.]])
    moved = transfer.plan(start @ rotation.T, rotation, hands @ rotation.T, "lead-r1")
    for original, rotated in zip(late, moved):
        np.testing.assert_allclose(original[1] @ rotation.T, rotated[1], atol=1e-7)
    archive = tmp_path / 'early.zip'
    package.package(archive, entry='early-r1')
    with ZipFile(archive) as z:
        z.extractall(tmp_path)
    spec = importlib.util.spec_from_file_location('early', tmp_path / 'policy.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    p = module.load_policy(None, None, None)
    p.reset()
    assert p.entry == 'early-r1'
