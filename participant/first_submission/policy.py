"""Self-contained PhyRC CP3 behavior cloning model and offline inference adapter."""
from collections import deque
from pathlib import Path

import numpy as np
import torch
from torch import nn


CAMERAS = ("overview", "robot_0_wrist", "robot_1_wrist", "robot_0_head", "robot_1_head")
RGB_KEYS = tuple(name + "_rgb" for name in CAMERAS)
# Each public field is flattened in R0, R1 order as in policy.hdf5.
STATE_SHAPES = {
    "joint_position": (2, 13),
    "base_pose_world": (2, 7),
    "grasp_pose_base": (2, 7),
    "fingertip_origin_distance": (2, 1),
    "controller_target": (2, 9),
    "gripper_close_command": (2, 1),
}
STATE_KEYS = tuple(STATE_SHAPES)
STATE_DIM = sum(robots * width for robots, width in STATE_SHAPES.values())
IMAGE_SIZE = 32
HORIZON = 8
EXECUTE_STEPS = 2


def _resize(rgb):
    """Sample the centers of four equal subcells per output pixel and average."""
    if rgb.ndim != 4 or rgb.shape[-1] != 3 or rgb.dtype != np.uint8:
        raise ValueError("Expected uint8 RGB with shape (N,H,W,3)")
    n, h, w, _ = rgb.shape
    if not h or not w:
        raise ValueError("Empty RGB image")
    size = IMAGE_SIZE
    centers = np.arange(2 * size) * 2 + 1
    ys, xs = centers * h // (4 * size), centers * w // (4 * size)
    pixels = rgb[:, ys[:, None], xs, :].reshape(n, size, 2, size, 2, 3)
    total = pixels.sum(axis=(2, 4), dtype=np.uint16)
    return ((total + 2) // 4).astype(np.uint8).transpose(0, 3, 1, 2)


def preprocess_batch(obs):
    """Return N x 5 x 3 x 32 x 32 uint8 images and N x 76 raw float32 state."""
    if "rgb" in obs:
        rgb = np.asarray(obs["rgb"])
        if rgb.ndim != 5 or rgb.shape[1] != len(CAMERAS):
            raise ValueError("Expected five RGB cameras in official order")
        views = [rgb[:, index] for index in range(len(CAMERAS))]
    else:
        views = [np.asarray(obs[key]) for key in RGB_KEYS]
    images = np.stack([_resize(view) for view in views], axis=1)
    n = len(images)
    fields = []
    for key, shape in STATE_SHAPES.items():
        value = np.asarray(obs[key], dtype=np.float32)
        width = shape[0] * shape[1]
        if value.shape not in ((n, *shape), (n, width)):
            raise ValueError(f"Unexpected shape for {key}: {value.shape}")
        fields.append(value.reshape(n, width))
    state = np.concatenate(fields, axis=1)
    if not np.isfinite(state).all():
        raise ValueError("Non-finite robot state")
    return np.ascontiguousarray(images), state


def preprocess(obs):
    """Accept either one packed live observation or one split-camera dataset row."""
    keys = ("rgb",) if "rgb" in obs else RGB_KEYS
    images, state = preprocess_batch({k: np.asarray(obs[k])[None] for k in (*keys, *STATE_KEYS)})
    return images[0], state[0]


class BCModel(nn.Module):
    """Shared camera encoder with spatial pooling and a separate robot-state branch."""

    def __init__(self):
        super().__init__()
        self.register_buffer("state_mean", torch.zeros(STATE_DIM))
        self.register_buffer("state_std", torch.ones(STATE_DIM))
        self.vision = nn.Sequential(
            nn.Conv2d(3, 12, 4, stride=2, padding=1),
            nn.GroupNorm(3, 12), nn.SiLU(),
            nn.Conv2d(12, 24, 3, stride=2, padding=1),
            nn.GroupNorm(4, 24), nn.SiLU(),
            nn.Conv2d(24, 32, 3, stride=2, padding=1),
            nn.GroupNorm(4, 32), nn.SiLU(),
            nn.AvgPool2d(2), nn.Flatten(),
            nn.Linear(32 * 2 * 2, 48), nn.SiLU(),
        )
        self.proprio = nn.Sequential(
            nn.Linear(STATE_DIM, 96), nn.SiLU(), nn.Linear(96, 96), nn.SiLU(),
        )
        self.head = nn.Sequential(
            nn.Linear(len(CAMERAS) * 48 + 96, 256), nn.SiLU(),
            nn.Linear(256, 192), nn.SiLU(), nn.Linear(192, HORIZON * 18), nn.Tanh(),
        )

    def forward(self, rgb, state):
        batch = state.shape[0]
        x = rgb.flatten(0, 1).float() / 127.5 - 1.0
        visual = self.vision(x).reshape(batch, -1)
        normalized = (state - self.state_mean) / self.state_std.clamp_min(1e-4)
        proprio = self.proprio(normalized.clamp(-5, 5))
        return self.head(torch.cat((visual, proprio), dim=1)).reshape(batch, HORIZON, 18)


def decode_actions(actions):
    """Remove small velocity drift and map strict gripper thresholds to open/hold/close."""
    actions = torch.nan_to_num(actions, nan=0.0, posinf=0.0, neginf=0.0).clamp(-1, 1)
    result = torch.where(actions.abs() < 0.02, 0.0, actions)
    grip = actions[..., 8::9]
    result[..., 8::9] = torch.where(grip.abs() > 0.5, grip.sign(), 0.0)
    return result


class _Policy:
    def __init__(self, model):
        self.model = model.eval()
        self.pending = deque()

    def reset(self):
        self.pending.clear()

    @torch.inference_mode()
    def __call__(self, observation):
        if not self.pending:
            images, state = preprocess(observation)
            device = self.model.state_mean.device
            chunk = self.model(torch.from_numpy(images[None]).to(device),
                               torch.from_numpy(state[None]).to(device))
            actions = decode_actions(chunk[0, :EXECUTE_STEPS]).cpu().numpy()
            self.pending.extend(actions.reshape(EXECUTE_STEPS, 2, 9))
        return np.array(self.pending.popleft(), dtype=np.float32, copy=True)


def load_policy(checkpoint, observation_space, action_space):
    """Load the official checkpoint, or find packaged or training weights locally."""
    if tuple(action_space.shape) != (2, 9):
        raise ValueError("Expected the official (2,9) action space")
    if checkpoint is None:
        path = Path(__file__).resolve().with_name("checkpoint.pt")
        if not path.is_file():
            path = path.with_name("model.pt")
    else:
        path = Path(checkpoint)
    weights = torch.load(path, map_location="cpu", weights_only=True)
    with torch.random.fork_rng(devices=[]):
        model = BCModel()
    model.load_state_dict(weights, strict=True)
    if not all(torch.isfinite(tensor).all() for tensor in model.state_dict().values()):
        raise ValueError("Non-finite policy weights")
    return _Policy(model.to("cuda" if torch.cuda.is_available() else "cpu"))
