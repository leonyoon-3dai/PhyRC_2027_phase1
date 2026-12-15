"""CPU-only compact ACT tests with synthetic rows, no external weights."""
import contextlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

try:
    import torch
except ImportError as exc:
    raise unittest.SkipTest("PyTorch required for ACT") from exc

from participant.score_first import chunk_act as act


def synthetic():
    rng = np.random.default_rng(7)
    n = 3
    rows = dict(images=rng.integers(0, 256, (n, *act.IMAGE), np.uint8),
                states=rng.normal(size=(n, 32)).astype(np.float32),
                actions=rng.uniform(-.1, .1, (n, 10, 18)).astype(np.float32),
                valid=np.arange(10)[None, :] < np.array([1, 6, 10])[:, None],
                weights=np.asarray([1., 2., 3.], np.float32),
                steps=np.asarray([4, 19, 55]), run_index=np.asarray([0, 0, 1]))
    rows["actions"][:, :, -1] = 1.
    return rows


class ChunkACTTest(unittest.TestCase):
    def setUp(self):
        self.rows = synthetic()
        self.scratch = TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.folder = Path(self.scratch.name)
        self.data = self.folder/"data.npz"
        np.savez(self.data, **self.rows)

    def test_padding_cannot_change_posterior_loss_or_statistics(self):
        m = act.ACT().eval()
        act._normalize(m, self.rows)
        images, states, actions, valid = act._batch(self.rows, [0, 1], "cpu")
        edited = actions.clone()
        edited[~valid] = 99.
        with torch.no_grad():
            torch.manual_seed(5)
            prediction, kl = m(images, states, actions, valid)
            torch.manual_seed(5)
            changed, kl2 = m(images, states, edited, valid)
            self.assertEqual(prediction.shape, (2, 10, 18))
            self.assertGreater(float(kl), 0.)
            torch.testing.assert_close(prediction, changed, atol=0, rtol=0)
            torch.testing.assert_close(kl, kl2, atol=0, rtol=0)
            torch.testing.assert_close(act._errors(m, prediction, actions, valid),
                                       act._errors(m, changed, edited, valid))
            old = m.action_mean.clone()
            self.rows["actions"][~self.rows["valid"]] = -99.
            act._normalize(m, self.rows)
            torch.testing.assert_close(m.action_mean, old)
            self.assertGreater(m.action_scale.min().item(), 0.)

    def test_cpu_steps_safe_checkpoint_and_inference_only_source(self):
        out = self.folder/"model"
        with contextlib.redirect_stdout(io.StringIO()):
            report = act.train(self.data, out, steps=2, batch_size=2, device="cpu", seed=32)
            repeated = act.train(self.data, self.folder/"again", steps=2, batch_size=2, device="cpu", seed=32)
        self.assertEqual(report["model_sha256"], repeated["model_sha256"])
        self.assertEqual(report["valid_actions"], 17)
        self.assertEqual(report["train_prior_rows"], 3)
        self.assertEqual(report, json.loads((out/"report.json").read_text()))
        self.assertTrue(np.isfinite(report["train_prior_action_mae"]))
        self.assertGreater(report["training_s"], 0)
        safe = torch.load(out/"model.pt", weights_only=True, map_location="cpu")
        self.assertEqual(safe["schema"], act.SCHEMA)
        source = Path(act.__file__).read_text().split("# TRAINING_ONLY")[0]
        package = {}
        exec(compile(source, "inference.py", "exec"), package)
        self.assertNotIn("train", package)
        predictor = package["Predictor"](out, device="cpu")
        image, state = self.rows["images"][0], self.rows["states"][0]
        first = predictor.predict(image, state)
        self.assertEqual(first.shape, (10, 18))
        self.assertEqual(first.dtype, np.float32)
        self.assertLessEqual(abs(first).max(), 1.)
        predictor.reset()
        np.testing.assert_array_equal(first, predictor.predict(image, state))
        self.assertFalse(np.array_equal(first, predictor.predict(image, -state)))
        self.assertFalse(np.array_equal(first, predictor.predict(255-image, state)))
        with self.assertRaises(ValueError):
            predictor.predict(image, np.full(32, np.nan))
        with self.assertRaises(ValueError):
            predictor.predict(image[:1], state)
        with self.assertRaises(FileExistsError):
            act.train(self.data, out, steps=1, batch_size=1, device="cpu")

    def test_bad_rows_rejected(self):
        for field, value in (("valid", False), ("weights", 0.), ("actions", 1.1), ("states", np.nan)):
            with self.subTest(field=field):
                changed = self.rows[field].copy()
                changed[0] = value
                np.savez(self.data, **{**self.rows, field: changed})
                with self.assertRaises(ValueError):
                    act._read(self.data)

    def test_corrupt_weights_rejected(self):
        model = act.ACT()
        model.state_scale[0] = 0
        torch.save(dict(schema=act.SCHEMA, state_dict=model.state_dict()), self.folder/"model.pt")
        with self.assertRaises(ValueError):
            act.Predictor(self.folder, device="cpu")


if __name__ == "__main__":
    unittest.main()
