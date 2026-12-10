"""LeRobot SmolVLA task mapping shared by offline training and deployed inference."""

import json
from pathlib import Path

import draccus
import numpy as np
import torch
from lerobot.configs.types import FeatureType, PolicyFeature
from lerobot.policies.smolvla.configuration_smolvla import SmolVLAConfig
from lerobot.policies.smolvla.modeling_smolvla import SmolVLAPolicy
from lerobot.utils.constants import (
    ACTION,
    OBS_LANGUAGE_ATTENTION_MASK,
    OBS_LANGUAGE_TOKENS,
    OBS_STATE,
)
from safetensors.torch import load_model

PROMPT = "Approach the shirt on the table, grasp its edge and lift it."
HORIZON, EXECUTE = 10, 2
CAMERA_KEYS = tuple(f"observation.images.camera{i}" for i in (1, 2, 3))
BASE_SHA256 = "7cd549ac2351fb069c0ddb3c34ad2d09cfc92b56a15dccdfc2e41467aaca01eb"
MODEL_REVISION = "5e8d12a6e2975b0e5e5fce7c8caf47c371d257b6"
PROCESSOR_REVISION = "4cde9d208e19519c36917aa170fffc7e381aa0ad"
LEROBOT_REVISION = "8fff0fde7c79f23a93d845d1a50e985de01f8b8a"
DATA_SHA256 = "13309eabcdf5f8ef5e6d7eaff867464809467bf8fcf53e0948218d6443896ff5"


def load_network(config_path, processor, weights, device):
    cfg = json.loads(Path(config_path).read_bytes())
    assert cfg.pop("type") == "smolvla"
    cfg.update(
        chunk_size=HORIZON,
        n_action_steps=EXECUTE,
        resize_imgs_with_padding=[256, 256],
        device=str(device),
        load_vlm_weights=False,
        vlm_model_name=str(Path(processor).resolve()),
    )
    # The released policy already contains every VLM tensor; configuration and tokenizer load locally.
    c = draccus.decode(SmolVLAConfig, cfg)
    c.input_features = {OBS_STATE: PolicyFeature(FeatureType.STATE, (32,))}
    c.input_features.update(
        {k: PolicyFeature(FeatureType.VISUAL, (3, 224, 224)) for k in CAMERA_KEYS}
    )
    c.output_features = {ACTION: PolicyFeature(FeatureType.ACTION, (18,))}
    policy = SmolVLAPolicy(c)
    load_model(policy, str(weights), strict=True, device="cpu")
    policy = policy.to(device)
    return policy


class TaskInputs:
    def __init__(self, policy, norm, device, prompt=PROMPT):
        self.device = torch.device(device)
        self.center = torch.as_tensor(
            norm["state_center"], dtype=torch.float32, device=device
        )
        self.spread = torch.as_tensor(
            norm["state_spread"], dtype=torch.float32, device=device
        )
        self.scale = torch.as_tensor(
            norm["action_scale"], dtype=torch.float32, device=device
        )
        tokenizer = policy.model.vlm_with_expert.processor.tokenizer
        tokenizer.padding_side = "right"
        length = len(tokenizer(prompt + "\n", truncation=False)["input_ids"])
        tokens = tokenizer(
            prompt + "\n",
            max_length=max(length, policy.config.tokenizer_max_length),
            padding="max_length",
            truncation=False,
            return_tensors="pt",
        )
        self.tokens = tokens["input_ids"].to(device)
        self.mask = tokens["attention_mask"].bool().to(device)

    def batch(self, images, states, actions=None, valid=None):
        images = (
            torch.as_tensor(images, device=self.device)
            .permute(0, 1, 4, 2, 3)
            .float()
            .div_(255.0)
        )
        n = len(states)
        out = {k: images[:, i] for i, k in enumerate(CAMERA_KEYS)}
        states = torch.as_tensor(states, device=self.device)
        out.update(
            {
                OBS_STATE: (states - self.center) / self.spread,
                OBS_LANGUAGE_TOKENS: self.tokens.expand(n, -1),
                OBS_LANGUAGE_ATTENTION_MASK: self.mask.expand(n, -1),
            }
        )
        if actions is not None:
            out[ACTION] = torch.as_tensor(actions, device=self.device) / self.scale
            out["actions_id_pad"] = ~torch.as_tensor(valid, device=self.device)
        return out

    @torch.inference_mode()
    def predict(self, policy, batch, noise):
        with torch.autocast(self.device.type, dtype=torch.bfloat16):
            chunk = policy.predict_action_chunk(batch, noise=noise.to(self.device))
        return physical((chunk.float() * self.scale).cpu().numpy())[:, :EXECUTE]


def physical(actions):
    values = np.asarray(actions, dtype=np.float32).clip(-1.0, 1.0)
    grip = values[..., 8::9]
    grip[:] = np.where(abs(grip) > 0.5, np.sign(grip), 0.0)
    return values


def noise(count, rng):
    # Every episode uses the same seeded sequence. Draw per-call so batched validation
    # matches deployed reset() and sequential two-action decisions exactly.
    return torch.stack([torch.randn(HORIZON, 32, generator=rng) for _ in range(count)])
