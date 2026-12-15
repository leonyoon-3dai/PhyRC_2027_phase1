"""Compact ACT for three public RGB cameras and 32 depth/robot features."""
from pathlib import Path

import numpy as np
import torch
from torch import nn


SCHEMA = "wrist-act-v1"
IMAGE = (3, 224, 224, 3)
STATE, HORIZON, ACTION = 32, 10, 18
WIDTH, LATENT = 128, 24


def _encoder():
    layer = nn.TransformerEncoderLayer(WIDTH, 4, 384, .05, activation="gelu",
                                       batch_first=True, norm_first=True)
    return nn.TransformerEncoder(layer, 2, norm=nn.LayerNorm(WIDTH), enable_nested_tensor=False)


class ACT(nn.Module):
    """Encode expert style during training. Decode ten learned queries in parallel."""

    def __init__(self):
        super().__init__()
        for name, size in (("state", STATE), ("action", ACTION)):
            self.register_buffer(name+"_mean", torch.zeros(size))
            self.register_buffer(name+"_scale", torch.ones(size))

        # One spatial backbone for all views, 224 -> 7. Preserve the camera
        # identity and spatial coordinates of every patch, without pooling.
        layers = []
        channels = 3
        for out in (24, 32, 48, 80, WIDTH):
            kernel = 5 if channels == 3 else 3
            layers.extend([nn.Conv2d(channels, out, kernel, stride=2, padding=kernel//2, bias=False),
                           nn.GroupNorm(8, out), nn.SiLU()])
            channels = out
        self.backbone = nn.Sequential(*layers)
        self.camera = nn.Parameter(.02*torch.randn(1, 3, 1, WIDTH))
        self.spatial = nn.Parameter(.02*torch.randn(1, 1, 49, WIDTH))

        # q(z | state, demonstrated actions), with a separate CLS token.
        self.cls = nn.Parameter(.02*torch.randn(1, 1, WIDTH))
        self.posterior_pos = nn.Parameter(.02*torch.randn(1, HORIZON+2, WIDTH))
        self.posterior_state = nn.Linear(STATE, WIDTH)
        self.posterior_action = nn.Linear(ACTION, WIDTH)
        self.posterior = _encoder()
        self.gaussian = nn.Linear(WIDTH, 2*LATENT)

        self.state_token = nn.Linear(STATE, WIDTH)
        self.style_token = nn.Linear(LATENT, WIDTH)
        self.encoder = _encoder()
        self.queries = nn.Parameter(.02*torch.randn(1, HORIZON, WIDTH))
        layer = nn.TransformerDecoderLayer(WIDTH, 4, 384, .05, activation="gelu",
                                            batch_first=True, norm_first=True)
        self.decoder = nn.TransformerDecoder(layer, 2, norm=nn.LayerNorm(WIDTH))
        self.action_head = nn.Linear(WIDTH, ACTION)

    def encode_style(self, state, actions, valid):
        target = ((actions-self.action_mean)/self.action_scale).masked_fill(~valid[..., None], 0.)
        tokens = torch.cat((self.cls.expand(len(state), -1, -1),
                            self.posterior_state(state)[:, None], self.posterior_action(target)), dim=1)
        padding = torch.nn.functional.pad(~valid, (2, 0), value=False)
        pooled = self.posterior(tokens+self.posterior_pos, src_key_padding_mask=padding)[:, 0]
        mean, logvar = self.gaussian(pooled).chunk(2, dim=-1)
        logvar = logvar.clamp(-8., 6.)
        kl = .5*(mean.square()+logvar.exp()-1-logvar).sum(-1).mean()
        return mean + torch.randn_like(mean)*torch.exp(.5*logvar), kl

    def forward(self, images, states, actions=None, valid=None):
        batch = len(states)
        state = (states-self.state_mean)/self.state_scale
        if actions is None:
            # Prior mean at inference, with no demonstration or future frames.
            style = state.new_zeros((batch, LATENT))
            kl = state.new_zeros(())
        else:
            style, kl = self.encode_style(state, actions, valid)
        rgb = images.reshape(-1, *IMAGE[1:]).permute(0, 3, 1, 2).float()/127.5-1.
        features = self.backbone(rgb).flatten(2).transpose(1, 2).reshape(batch, 3, 49, WIDTH)
        patches = (features+self.camera+self.spatial).flatten(1, 2)
        inputs = torch.cat((self.state_token(state)[:, None], self.style_token(style)[:, None],
                            patches), dim=1)
        decoded = self.decoder(self.queries.expand(batch, -1, -1), self.encoder(inputs))
        return self.action_head(decoded)*self.action_scale+self.action_mean, kl


class Predictor:
    """One stateless command chunk per call. Scheduling belongs to the caller."""

    def __init__(self, folder, device="cuda"):
        self.device = torch.device(device)
        weights = torch.load(Path(folder)/"model.pt", map_location="cpu", weights_only=True)
        if weights["schema"] != SCHEMA:
            raise ValueError("Unexpected ACT checkpoint")
        model = ACT()
        model.load_state_dict(weights["state_dict"], strict=True)
        if (not all(torch.isfinite(x).all() for x in model.state_dict().values())
                or (model.state_scale <= 0).any() or (model.action_scale <= 0).any()):
            raise ValueError("Invalid ACT weights or normalization")
        self.model = model.eval().to(self.device)

    def reset(self):
        self.model.eval()

    @torch.inference_mode()
    def predict(self, images, state):
        images = np.asarray(images)
        state = np.asarray(state, dtype=np.float32)
        if (images.shape != IMAGE or images.dtype != np.uint8
                or state.shape != (STATE,) or not np.isfinite(state).all()):
            raise ValueError("Expected three 224x224 RGB views and 32 finite state features")
        rgb = torch.from_numpy(np.ascontiguousarray(images)).unsqueeze(0).to(self.device)
        x = torch.from_numpy(np.ascontiguousarray(state)).unsqueeze(0).to(self.device)
        actions = self.model(rgb, x)[0][0].cpu().numpy()
        if not np.isfinite(actions).all():
            raise ValueError("Nonfinite ACT prediction")
        return np.clip(actions, -1., 1.).astype(np.float32, copy=False)


# TRAINING_ONLY
import argparse
import hashlib
import json
import math
import os
from time import perf_counter


def _read(path):
    with np.load(path, allow_pickle=False) as archive:
        data = {key: archive[key] for key in (
            "states", "actions", "valid", "run_index", "steps", "weights", "images")}
    n = len(data["states"])
    for key, shape, dtype in (
            ("images", IMAGE, np.uint8), ("states", (STATE,), np.float32),
            ("actions", (HORIZON, ACTION), np.float32), ("valid", (HORIZON,), np.bool_),
            ("weights", (), np.float32), ("run_index", (), np.integer), ("steps", (), np.integer)):
        a = data[key]
        if not n or a.shape != (n, *shape) or not np.issubdtype(a.dtype, dtype):
            raise ValueError(f"Invalid ACT dataset field {key}")
        if a.dtype.kind == "f" and not np.isfinite(a).all():
            raise ValueError(f"Nonfinite ACT dataset field {key}")
    if (not data["valid"].any(axis=1).all() or np.any(data["weights"] <= 0)
            or np.abs(data["actions"][data["valid"]]).max() > 1):
        raise ValueError("Expected positive weights and bounded valid actions in each chunk")
    return data


def _normalize(model, data):
    for key, values, floor in (("state", data["states"], .01),
                               ("action", data["actions"][data["valid"]], .025)):
        mean = values.mean(axis=0, dtype=np.float64)
        scale = values.std(axis=0, dtype=np.float64).clip(min=floor)
        getattr(model, key+"_mean").copy_(torch.from_numpy(mean))
        getattr(model, key+"_scale").copy_(torch.from_numpy(scale))


def _batch(data, indices, device):
    return tuple(torch.from_numpy(data[key][indices]).to(device)
                 for key in ("images", "states", "actions", "valid"))


def _errors(model, pred, target, valid):
    delta = (pred-target).abs().masked_fill(~valid[..., None], 0.)
    denom = valid.sum()*ACTION
    return (delta/model.action_scale).sum()/denom, delta.sum()/denom


def _digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def train(data_path, out, steps=1800, batch_size=16, device="cuda", seed=2027):
    """Optimize only on supplied training rows. No generalization estimate is made."""
    start = perf_counter()
    if steps < 1 or batch_size < 1:
        raise ValueError("Expected positive step and batch counts")
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    if (out/"model.pt").exists() or (out/"report.json").exists():
        raise FileExistsError("ACT output already exists")
    os.environ["CUBLAS_WORKSPACE_CONFIG"] = ":4096:8"
    torch.manual_seed(seed)
    torch.use_deterministic_algorithms(True)
    rng = np.random.default_rng(seed)
    device = torch.device(device)
    if device.type == "cuda":
        torch.backends.cudnn.benchmark = False
        torch.backends.cuda.enable_flash_sdp(False)
        torch.backends.cuda.enable_mem_efficient_sdp(False)
        if hasattr(torch.backends.cuda, "enable_cudnn_sdp"):
            torch.backends.cuda.enable_cudnn_sdp(False)
    data_sha = _digest(data_path)
    data = _read(data_path)
    n = len(data["states"])
    probs = data["weights"].astype(np.float64)
    probs /= probs.sum()
    model = ACT()
    _normalize(model, data)
    model.to(device).train()
    optimizer = torch.optim.AdamW(model.parameters(), lr=3e-4, weight_decay=1e-4)
    warmup = min(60, max(1, steps//10))
    history = []
    started = perf_counter()
    totals = np.zeros(5)
    count = 0
    for step in range(1, steps+1):
        progress = max(0., (step-warmup)/max(1, steps-warmup))
        lr = 3e-4*min(step/warmup, 1.)*(.55+.45*math.cos(math.pi*progress))
        optimizer.param_groups[0]["lr"] = lr
        indices = rng.choice(n, size=batch_size, replace=True, p=probs)
        images, states, actions, valid = _batch(data, indices, device)
        optimizer.zero_grad(set_to_none=True)
        prediction, kl = model(images, states, actions, valid)
        recon, mae = _errors(model, prediction, actions, valid)
        loss = recon + .01*kl
        loss.backward()
        norm = nn.utils.clip_grad_norm_(model.parameters(), 1., error_if_nonfinite=True)
        metrics = torch.stack((loss, recon, kl, mae, norm)).detach().cpu().numpy()
        if not np.isfinite(metrics).all():
            raise FloatingPointError(f"Nonfinite ACT metric at step {step}")
        optimizer.step()
        totals += metrics
        count += 1
        if step == 1 or step % 100 == 0 or step == steps:
            row = dict(zip(("loss", "scaled_l1", "kl", "action_mae", "grad_norm"), (totals/count).tolist()))
            row.update(step=step, window=count, lr=lr, elapsed_s=perf_counter()-started)
            history.append(row)
            print(json.dumps(row, allow_nan=False), flush=True)
            totals.fill(0.)
            count = 0
    if device.type == "cuda":
        torch.cuda.synchronize(device)
    trained = perf_counter()
    model.eval()
    # Measure deployed prior-mean inference on a fixed training subset.
    subset = np.linspace(0, n-1, min(n, 128), dtype=int)
    error, elements = 0., 0
    with torch.inference_mode():
        for i in range(0, len(subset), batch_size):
            images, states, actions, valid = _batch(data, subset[i:i+batch_size], device)
            predicted = model(images, states)[0]
            if not torch.isfinite(predicted).all():
                raise FloatingPointError("Nonfinite prior-mean ACT prediction")
            error += float((predicted.clamp(-1., 1.)-actions).abs()[valid].sum())
            elements += int(valid.sum())*ACTION
    evaluated = perf_counter()
    state_dict = model.cpu().state_dict()
    if not all(torch.isfinite(value).all() for value in state_dict.values()):
        raise FloatingPointError("Nonfinite ACT checkpoint")
    with (out/"model.pt").open("xb") as stream:
        torch.save(dict(schema=SCHEMA, state_dict=state_dict), stream)
    report = dict(schema=SCHEMA, device=str(device), seed=seed, torch=str(torch.__version__),
                  steps=steps, batch_size=batch_size, train_rows=n, horizon=HORIZON,
                  run_count=int(np.unique(data["run_index"]).size), valid_actions=int(data["valid"].sum()),
                  parameters=sum(p.numel() for p in model.parameters()), sampler="weighted_with_replacement",
                  kl_weight=.01, train_history=history, train_prior_rows=len(subset),
                  train_prior_action_mae=error/elements, data_sha256=data_sha,
                  model_sha256=_digest(out/"model.pt"), setup_s=started-start,
                  training_s=trained-started, prior_eval_s=evaluated-trained, total_s=perf_counter()-start)
    with (out/"report.json").open("x") as stream:
        json.dump(report, stream, allow_nan=False, indent=2)
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description="Train a compact conditional ACT wrist policy")
    cli.add_argument("--data", required=True, type=Path)
    cli.add_argument("--out", required=True, type=Path)
    cli.add_argument("--steps", default=1800, type=int)
    cli.add_argument("--batch-size", default=16, type=int)
    cli.add_argument("--device", default="cuda")
    cli.add_argument("--seed", default=2027, type=int)
    args = cli.parse_args()
    result = train(args.data, args.out, args.steps, args.batch_size, args.device, args.seed)
    print(json.dumps({k: v for k, v in result.items() if k != "train_history"}, allow_nan=False))
