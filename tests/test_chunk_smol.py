"""Synthetic CPU checks for the pinned SmolVLA environment. No optimizer or simulator."""

from importlib.util import find_spec
import io
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

if find_spec("lerobot") is None:
    raise unittest.SkipTest("Run in the pinned SmolVLA environment")

import torch

from participant.score_first import chunk_smol as chunk


def arrays():
    valid = np.arange(10)[None] < np.array([1, 4, 10])[:, None]
    actions = np.zeros((3, 10, 18), np.float32)
    actions[0, 0, 0] = -.42
    actions[~valid] = 99.
    return dict(images=np.zeros((3, *chunk.IMAGE_SHAPE), np.uint8),
                states=np.zeros((3, 32), np.float32), valid=valid, actions=actions,
                weights=np.array([.01, .01, .98], np.float32),
                steps=np.array([1, 10, 6]), run_index=np.array([0, 1, 2]))


def dataset(a):
    stream = io.BytesIO()
    np.savez(stream, **a)
    stream.seek(0)
    return chunk.Dataset(stream)


class FakeTokenizer:
    def __call__(self, prompt, **options):
        if prompt != chunk.PROMPT + "\n":
            raise AssertionError("The wrist instruction must be the same at every call")
        if "return_tensors" not in options:
            return {"input_ids": [1, 2]}
        return dict(input_ids=torch.tensor([[1, 2, 0]]), attention_mask=torch.tensor([[1, 1, 0]]))


def policy():
    processor = SimpleNamespace(tokenizer=FakeTokenizer())
    model = Mock()
    model.vlm_with_expert.processor = processor
    return SimpleNamespace(model=model, config=SimpleNamespace(tokenizer_max_length=3),
                           prepare_images=lambda batch: ([], []), prepare_state=lambda batch: None,
                           prepare_action=lambda batch: batch[chunk.smol_model.ACTION], reset=Mock(),
                           predict_action_chunk=Mock())


class DataChecks(unittest.TestCase):
    def test_padded_values_do_not_affect_scaling_or_inputs(self):
        a = arrays()
        a["actions"][~a["valid"]] = np.nan
        a["images"][1, 2, 0, 0, 0] = 255
        a["states"][:, 0] = [1., 2., 3.]
        d = dataset(a)
        norm = d.normalizer()
        self.assertAlmostEqual(norm["action_scale"][0], .42)
        self.assertAlmostEqual(norm["action_scale"][1], .02)
        self.assertEqual(norm["action_scale"][8::9], [1., 1.])
        self.assertAlmostEqual(norm["state_center"][0], 2.)
        self.assertAlmostEqual(norm["state_spread"][0], .98)
        self.assertAlmostEqual(norm["state_spread"][1], .01)
        inputs = chunk.smol_model.TaskInputs(policy(), norm, "cpu", chunk.PROMPT)
        batch = d.batch(inputs, np.arange(3))
        np.testing.assert_array_equal(batch["actions_id_pad"].numpy(), ~a["valid"])
        self.assertTrue((batch[chunk.smol_model.ACTION][~a["valid"]] == 0).all())
        self.assertEqual(batch[chunk.smol_model.ACTION][0, 0, 0], -1.)
        self.assertEqual(batch[chunk.smol_model.CAMERA_KEYS[2]][1, 0, 0, 0], 1.)
        self.assertEqual(batch[chunk.smol_model.OBS_STATE][1, 0], 0.)
        self.assertFalse({"weights", "steps", "run_index"} & batch.keys())

    def test_bad_inputs_rejected(self):
        for key in ("states", "actions", "images", "weights", "valid", "steps", "run_index"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                a = arrays()
                if key == "states":
                    a[key][0, 0] = np.inf
                elif key == "actions":
                    a[key][0, 0, 0] = 1.1
                elif key == "images":
                    a[key] = a[key][:, :2]
                elif key == "valid":
                    a[key][1] = False
                elif key == "weights":
                    a[key][2] = 0.
                else:
                    a[key][0] = -1
                dataset(a)

    def test_reproducible_weighted_sampling_with_replacement(self):
        d = dataset(arrays())
        order = d.sample(128, 8)
        self.assertEqual(order.shape, (128, 8))
        self.assertGreater(np.mean(order == 2), .95)
        np.testing.assert_array_equal(order, d.sample(128, 8))
        self.assertAlmostEqual(chunk.learning_rate(32, 1600), 1e-4)
        self.assertAlmostEqual(chunk.learning_rate(1600, 1600), 1e-5)

    def test_each_chunk_weighted_once_with_valid_times_and_physical_channels(self):
        d = dataset(arrays())
        model = policy()
        inputs = chunk.smol_model.TaskInputs(model, d.normalizer(), "cpu", chunk.PROMPT)
        batch = d.batch(inputs, np.arange(3))
        errors = torch.full((3, 10, 32), 9999.)
        for i, valid in enumerate(d.valid):
            errors[i, valid, :18] = float(i + 1)
        model.model.return_value = errors
        self.assertEqual(chunk.flow_loss(model, batch).item(), 2.)


class PredictorChecks(unittest.TestCase):
    def setUp(self):
        self.net = policy()
        self.net.predict_action_chunk.side_effect = lambda _, noise: noise[:, :, :18]
        wrapper = Mock()
        wrapper.eval.return_value = self.net
        bundle = dict(prompt=chunk.PROMPT, horizon=10, cameras=chunk.CAMERAS, state_dim=32,
                      action_dim=18, checkpoint_sha256="a", norm_sha256="b")
        norm = dataset(arrays()).normalizer()
        with (patch.object(chunk, "digest", side_effect=["a", "b"]),
              patch.object(Path, "read_bytes", side_effect=[json.dumps(bundle), json.dumps(norm)]),
              patch.object(chunk.smol_model, "load_network", return_value=wrapper)):
            self.predictor = chunk.Predictor(Path("isolated"), device="cpu")
        self.images = np.zeros(chunk.IMAGE_SHAPE, np.uint8)
        self.state = np.zeros(32, np.float32)

    def test_reset_reproduces_all_ten_physical_actions(self):
        first = self.predictor.predict(self.images, self.state)
        self.assertEqual(first.shape, (10, 18))
        self.assertEqual(first.dtype, np.float32)
        self.assertTrue(first.flags.c_contiguous)
        self.assertTrue((np.abs(first) <= 1).all())
        self.assertTrue(np.isin(first[:, 8::9], [-1, 0, 1]).all())
        self.assertFalse(np.array_equal(first, self.predictor.predict(self.images, self.state)))
        self.predictor.reset()
        np.testing.assert_array_equal(first, self.predictor.predict(self.images, self.state))
        self.assertEqual(self.net.reset.call_count, 2)

    def test_nonfinite_predictions_and_malformed_inputs_rejected(self):
        with self.assertRaises(ValueError):
            self.predictor.predict(self.images[:2], self.state)
        with self.assertRaises(ValueError):
            self.predictor.predict(self.images, self.state * np.nan)
        self.net.predict_action_chunk.side_effect = lambda _, noise: torch.full((1, 10, 18), torch.inf)
        with self.assertRaises(ValueError):
            self.predictor.predict(self.images, self.state)


if __name__ == "__main__":
    unittest.main()
