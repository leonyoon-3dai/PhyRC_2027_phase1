"""Look for two yellow surfaces before lowering the second jaw."""
import numpy as np
from scipy.spatial import cKDTree


def supported(layer):
    # Require independent views with multiple spatially matched points.
    first, second = [layer[layer[:, 3] == i, :3] for i in (0, 1)]
    return (min(len(first), len(second)) >= 3 and
            np.sum(cKDTree(first).query(second, distance_upper_bound=.012)[0] < .012) >= 3 and
            np.sum(cKDTree(second).query(first, distance_upper_bound=.012)[0] < .012) >= 3)


def layers(obs, geo, axes, center):
    """Return bounds relative to the observed table, in a 60 mm strip inside R0."""
    parts = []
    for cam in (1, 2, 3, 4):
        yellow = geo.colors(obs, cam)[1]
        p = geo.cloud(obs, cam, yellow) @ axes - center
        parts.append(np.column_stack((p, np.full(len(p), cam % 2))))
    p = np.vstack(parts)
    p = p[(abs(p[:, 0]) < .085) & (abs(p[:, 2]-.03) < .05)]
    bands = []
    for y in (.060, .080, .100):
        strip = p[abs(p[:, 1]-y) < .010]
        if len(strip) < 10:
            return None
        by_height = strip[strip[:, 2].argsort()]
        k = np.diff(by_height[:, 2]).argmax()+1
        lo, hi = by_height[:k], by_height[k:]
        if min(len(lo), len(hi)) < 5:
            return None
        if hi[0, 2]-lo[-1, 2] < .012 or not (supported(lo) and supported(hi)):
            return None
        bands.append([lo[-1, 2], hi[0, 2], np.median(lo[:, 2]), np.median(hi[:, 2])])
    return np.array(bands)


def high_pinching_height(bounds):
    """Test a shallow pinch only if the upper layer is clearly above the jaw centre."""
    if bounds is None or not np.isfinite(bounds).all():
        return None
    lower, upper = max(bounds[:, 0]), min(bounds[:, 1])
    if -.003 <= lower <= .008 and upper >= .029 and upper-lower >= .020:
        return .024
    return None


class Upper:
    """Plan the second pickup from two views. Never infer layer count from height."""

    def __init__(self, geo):
        self.geo = geo
        self.reset()

    def reset(self):
        self.target = None
        self.consecutive = 0

    def inspect(self, obs, axes, center, step):
        pair = layers(obs, self.geo, axes, center)
        height = high_pinching_height(pair)
        if height is None:
            self.consecutive = 0
            self.target = None
            return
        self.consecutive += 1
        if self.consecutive >= 2:
            self.target = height
            gap = np.min(pair[:, 1])-np.max(pair[:, 0])
            print(f"Pickup step={step} high_center_m={self.target} observed_gap_m={gap:.4f}", flush=True)
