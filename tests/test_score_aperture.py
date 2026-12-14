"""Synthetic geometry checks, no simulator or input traces needed."""

import unittest
from unittest.mock import patch

import numpy as np

from participant.score_first import aperture as m


def band(y, z, cams=(2, 3)):
    return np.array([(x, y, z, c) for c in cams for x in [-9, -5, 0, 5, 9]], float)


class TestAperture(unittest.TestCase):
    def test_two_lips(self):
        a = band(0, 0)
        b = band(90, 0)
        p, s = m.split(np.vstack([a, b]))
        self.assertEqual(s, "pair")
        np.testing.assert_allclose(m.band_gap(*p, np.deg2rad([0, 30, 90])), [0, 45, 90])

    def test_fold_over_top(self):
        p, s = m.split(np.vstack([band(y, 0) for y in range(0, 91, 9)]))
        self.assertIsNone(p)
        self.assertEqual(s, "inseparable")

    def test_extra_trim(self):
        p, s = m.split(np.vstack([band(y, 0) for y in [0, 50, 100]]))
        self.assertIsNone(p)
        self.assertEqual(s, "third_patch")

    def test_occluded_and_single_robot(self):
        for cams, s in [((4,), "missing_or_disagreeing_views"), ((2, 4), "same_robot")]:
            _p, z = m.split(np.vstack([band(0, 0), band(90, 0, cams)]))
            self.assertEqual(z, s)

    def test_disconnected_ribbons(self):
        p = (band(0, 0), band(90, 0))
        self.assertFalse(m.ribbon_continuity([p, (band(0, 70), band(90, 0))]))

    def test_separated_but_obstructed(self):
        parts = [(band(0, 0), band(90, 0))] * 5

        def project(o, c, w):
            return np.full(len(w), 128), np.full(len(w), 128), np.ones(len(w))

        shape = (5, 256, 256, 1)
        obs = {"depth_valid": np.ones(shape, bool), "depth": np.ones(shape)}
        with patch.object(m, "project", project):
            self.assertEqual(m.probe(obs, np.eye(3), np.zeros(3), parts)["surface"], 45)
            obs["depth"] *= 2
            self.assertEqual(m.probe(obs, np.eye(3), np.zeros(3), parts)["free_both"], 45)
            obs["depth_valid"].fill(False)
            self.assertEqual(m.probe(obs, np.eye(3), np.zeros(3), parts)["unresolved"], 45)

    def test_width(self):
        # A skew slot is much narrower when no lateral tilt is allowed.
        parts = [(band(0, d + 60), band(90, d)) for d in [0, 20, 40]]
        bottleneck, common = m.profile(parts, np.zeros(1))
        np.testing.assert_allclose([bottleneck, common], [[60], [20]])

    def test_unknown_is_not_zero_or_mixed_with_observed(self):
        def sample(status, space):
            return {
                "regions": {
                    "R1": {
                        "status": status,
                        "common": dict.fromkeys(("horizontal", "forearm", "vertical"), space),
                        "ray_probes": {"free_both": 45},
                    }
                }
            }

        result = m.summarize([sample("observed", 10), sample("provisional", 70), {}])
        self.assertEqual(result["R1"]["counts"], {"observed": 1, "provisional": 1, "unknown": 1})
        self.assertEqual(result["R1"]["observed"]["median_common_mm"]["forearm"], 10)
        self.assertEqual(result["R1"]["provisional"]["median_common_mm"]["forearm"], 70)
        self.assertEqual(result["R0"], {"counts": {"unknown": 3}})


def test_reject_incomplete_or_desynchronized_trace(tmp_path):
    import h5py
    import pytest

    trace = tmp_path / "frames.hdf5"
    with h5py.File(trace, "w") as f:
        f["simulation_time_s"] = [2.0, 2.05, 2.2]
        for name in m.KEYS:
            f[name] = [0, 0, 0]
    with pytest.raises(ValueError, match="synchronized"):
        m.inspect(trace, 0, 2)
    with h5py.File(trace, "r+") as f:
        f["simulation_time_s"][2] = 2.1
    with pytest.raises(ValueError, match="synchronized"):
        m.inspect(trace, 0, 3)
