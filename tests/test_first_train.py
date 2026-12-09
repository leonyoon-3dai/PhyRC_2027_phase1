"""Synthetic episodes exercise the complete trainer without private captures or Isaac."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import h5py
import numpy as np

try:
    import torch
except ImportError:
    raise unittest.SkipTest('PyTorch is required for BC training tests')

from participant.first_submission import cache, policy, train


def episode(root, name, split, n, marker):
    path = root / name / 'raw' / 'policy.hdf5'
    path.parent.mkdir(parents=True)
    with h5py.File(path, 'w') as f:
        f.attrs.update(schema='phyrc-policy-dataset-v1', complete=True)
        demo = f.create_group('data/demo_0')
        demo.attrs.update(complete=True, num_samples=n)
        demo['dones'] = (np.arange(n) == n - 1).astype(np.uint8)
        actions = np.zeros((n, 18), dtype=np.float32)
        actions[:, 3] = marker / 100
        actions[:, 8] = 0.5  # Still hold, per contract.
        actions[-1, 17] = -0.6  # Open.
        demo['actions'] = actions
        obs = demo.create_group('obs')
        # next_obs, audit and previous_action are deliberately unavailable.
        for key, shape in policy.STATE_SHAPES.items():
            dtype = np.bool_ if key == 'gripper_close_command' else np.float32
            obs[key] = np.full((n, np.prod(shape)), marker, dtype=dtype)
        for index, key in enumerate(policy.RGB_KEYS):
            obs[key] = np.full((n, 64, 64, 3), marker + index, dtype=np.uint8)
    return dict(id=name, source_group=name, split=split, transitions=n,
                path=str(path.relative_to(root)), policy_sha256=cache.sha256(path))


class FirstTrainingTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.rows = [episode(self.root, 'a', 'train', 3, 10),
                     episode(self.root, 'b', 'train', 4, 20),
                     episode(self.root, 'c', 'val', 5, 90)]
        self.index = self.root / 'index.json'
        self.index.write_text(json.dumps({'episodes': self.rows}))

    def test_held_out_selection_and_loadable_checkpoint(self):
        out = self.root / 'run'
        with torch.random.fork_rng(devices=[]):
            train.main(['--root', str(self.root), '--out', str(out), '--device', 'cpu',
                        '--epochs', '2', '--batch-size', '3'])
        report = json.loads((out / 'metrics.json').read_text())
        self.assertEqual(report['model_sha256'], cache.sha256(out / 'model.pt'))
        self.assertEqual(report['policy_sha256'], cache.sha256(Path(policy.__file__)))
        self.assertEqual(report['index_sha256'], cache.sha256(self.index))
        self.assertIn(cache.sha256(out / 'metrics.json'), (out / 'SHA256SUMS').read_text())
        self.assertEqual(report['train_transitions'], 7)
        self.assertEqual(report['best_val']['transitions'], 5)
        self.assertEqual(report['best_val']['gripper_events'], 1)
        self.assertAlmostEqual(report['best_val']['zero_active_motion_mae'], 0.9)
        best = min(report['history'], key=lambda entry: entry['val']['weighted_mse'])
        self.assertEqual(report['best_epoch'], best['epoch'])
        model = policy.BCModel()
        model.load_state_dict(torch.load(out / 'model.pt', map_location='cpu', weights_only=True))
        self.assertAlmostEqual(model.state_mean[0].item(), (3 * 10 + 4 * 20) / 7, places=5)
        self.assertTrue((model.state_std > 0).all())
        splits, _ = cache.read_index(self.root)
        val = train.Split(splits['val'], self.root / '.bc-cache', report['policy_sha256'], 'cpu')
        restored = train.evaluate(model, val, 3, torch.tensor(report['active_weights']))
        self.assertEqual(restored, report['best_val'])

    def test_cache_reuse_and_episode_tail_mask(self):
        splits, _ = cache.read_index(self.root)
        args = (splits['train'], self.root / 'cache', 'current-policy', 'cpu')
        data = train.Split(*args)
        with patch.object(cache, '_extract', side_effect=AssertionError('unexpected raw read')):
            self.assertTrue(torch.equal(data.rgb, train.Split(*args).rgb))
        self.assertEqual(data.rgb[0, :, 0, 0, 0].tolist(), [10, 11, 12, 13, 14])
        self.assertEqual(data.decisions.tolist(), [0, 2, 3, 5])
        self.assertTrue((data.actions[:, 8] == 0).all())
        self.assertEqual(data.actions[2, 17], -1)
        target, valid = data.targets(torch.tensor([1, 2, 3, 6]))
        self.assertEqual(valid.sum(1).tolist(), [2, 1, 4, 1])
        self.assertTrue((target[1, :, 3] == 0.1).all())
        deployed, mask = data.targets(data.decisions, policy.EXECUTE_STEPS)
        self.assertTrue(torch.equal(deployed[mask], data.actions))
        prediction = target.clone()
        prediction[~valid] = 1
        self.assertEqual(train.weighted_mse(prediction, target, torch.ones(18), valid[..., None]), 0)
        with (self.root / self.rows[0]['path']).open('ab') as stream:
            stream.write(b'changed')
        with self.assertRaisesRegex(ValueError, 'checksum'):
            train.Split(*args)

    def test_aliases_and_invalid_splits_rejected(self):
        for key in ('source_group', 'id', 'path', 'policy_sha256'):
            with self.subTest(key=key):
                same = dict(self.rows[2], **{key: self.rows[0][key]})
                self.index.write_text(json.dumps({'episodes': [self.rows[0], same]}))
                with self.assertRaisesRegex(ValueError, 'crosses splits|duplicate'):
                    cache.read_index(self.root)
        self.index.write_text(json.dumps({'episodes': self.rows[:2]}))
        with self.assertRaisesRegex(ValueError, 'train and val'):
            cache.read_index(self.root)

    def test_rare_commands_and_hold_baseline(self):
        target = torch.zeros((100, 18))
        target[:5, 0] = -0.5
        target[0, 8] = 1
        weights = train.activity_weights(target)
        self.assertGreater(weights[8], weights[0])
        self.assertGreater(weights[0], 1)
        metrics = train.action_metrics(torch.zeros_like(target), target, weights)
        self.assertEqual(metrics['weighted_mse'], metrics['zero_weighted_mse'])
        self.assertEqual(metrics['gripper_event_recall'], 0)
        self.assertEqual(metrics['idle_motion_mae'], 0)
        self.assertEqual(train.action_metrics(target, target, weights)['gripper_event_recall'], 1)


if __name__ == '__main__':
    unittest.main()
