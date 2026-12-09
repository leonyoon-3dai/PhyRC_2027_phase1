"""Train a public-observation behavior cloning policy on staged CP3 episodes.

Run python -m participant.first_submission.train --root STAGED --out RUN --device cuda
after staging and capture QC. Validation uses recorded observations at the same
replanning interval as the policy. It does not measure closed-loop dressing.
"""

import argparse
import json
import math
import platform
from pathlib import Path
import time

import torch

from . import policy
from .cache import cached_episode, read_index, sha256
from .policy import BCModel, CAMERAS, EXECUTE_STEPS, HORIZON, IMAGE_SIZE, STATE_DIM, decode_actions


class Split:
    """Keep compact uint8 images resident on device across epochs, never raw RGB-D."""

    def __init__(self, episodes, cache_dir, policy_sha256, device, episode_reader=cached_episode):
        n = sum(ep.transitions for ep in episodes)
        self.rgb = torch.empty((n, len(CAMERAS), 3, IMAGE_SIZE, IMAGE_SIZE),
                               dtype=torch.uint8, device=device)
        self.state = torch.empty((n, STATE_DIM), dtype=torch.float32, device=device)
        self.actions = torch.empty((n, 18), dtype=torch.float32, device=device)
        self.end = torch.empty(n, dtype=torch.long, device=device)
        decisions = []
        start = 0
        for i, ep in enumerate(episodes):
            print(f'Loading episode {i + 1}/{len(episodes)} ({ep.transitions} transitions)', flush=True)
            stop = start + ep.transitions
            for target, source in zip((self.rgb, self.state, self.actions),
                                      episode_reader(ep, cache_dir, policy_sha256)):
                target[start:stop].copy_(torch.from_numpy(source))
            self.end[start:stop] = stop
            decisions.append(torch.arange(start, stop, EXECUTE_STEPS, device=device))
            start = stop
        # A gripper value inside [-0.5, 0.5] means hold. Preserve the full
        # resolution of motion labels, including 1% speed Studio commands.
        grip = self.actions[:, 8::9]
        grip.copy_(torch.where(grip.abs() > 0.5, grip.sign(), 0.0))
        self.decisions = torch.cat(decisions)
        self.offsets = torch.arange(HORIZON, device=device)

    def targets(self, rows, horizon=HORIZON):
        # Include the final transition and mask the offsets beyond it.
        # Clamp before indexing so no target is ever borrowed from a later reset.
        indices = rows[:, None] + self.offsets[:horizon]
        stop = self.end[rows, None]
        return self.actions[indices.minimum(stop - 1)], indices < stop


def activity_weights(actions):
    """Temper the effect of idle channels, with extra emphasis on rare gripper events."""
    rate = (actions != 0).float().mean(0).clamp_min(1 / len(actions))
    imbalance = (1 - rate) / rate
    weight = imbalance.sqrt().clamp(1, 8)
    weight[8::9] = imbalance[8::9].clamp(1, 64)
    return weight


def weighted_mse(prediction, target, weights, valid=1.0):
    importance = torch.where(target != 0, weights, 1.0) * valid
    return ((prediction - target).square() * importance).sum() / importance.sum()


def _mean_or_none(values):
    return values.float().mean().item() if values.numel() else None


def action_metrics(prediction, target, weights):
    """Compare deployed commands and a stationary hold policy on identical targets."""
    error = (prediction - target).abs()
    motion = target.reshape(-1, 2, 9)[..., :8]
    motion_error = error.reshape(-1, 2, 9)[..., :8]
    active = motion != 0
    grip = target[:, 8::9]
    command = prediction[:, 8::9]
    event = grip.abs() > 0.5
    return {
        'transitions': len(target),
        'weighted_mse': weighted_mse(prediction, target, weights).item(),
        'zero_weighted_mse': weighted_mse(torch.zeros_like(target), target, weights).item(),
        'mae': error.mean().item(),
        'zero_mae': target.abs().mean().item(),
        'active_motion_mae': _mean_or_none(motion_error[active]),
        'zero_active_motion_mae': _mean_or_none(motion[active].abs()),
        'idle_motion_mae': _mean_or_none(motion_error[~active]),
        'gripper_events': event.sum().item(),
        'gripper_event_recall': _mean_or_none((command == grip.sign())[event]),
        'false_gripper_commands': ((~event) & (command != 0)).sum().item(),
    }


@torch.inference_mode()
def evaluate(model, data, batch_size, weights):
    model.eval()
    predictions = []
    for rows in data.decisions.split(batch_size):
        prediction = model(data.rgb[rows], data.state[rows])
        predictions.append(prediction[:, :EXECUTE_STEPS])
    output = torch.cat(predictions)
    if not torch.isfinite(output).all():
        raise FloatingPointError('non-finite validation output')
    target, valid = data.targets(data.decisions, EXECUTE_STEPS)
    return action_metrics(decode_actions(output[valid]), target[valid], weights)


def train(args, *, index_reader=read_index, episode_reader=cached_episode):
    if any((args.out / name).exists() for name in ('metrics.json', 'model.pt', 'SHA256SUMS', 'candidate')):
        raise FileExistsError('Use a new --out directory to preserve previous training evidence')
    started = time.monotonic()
    device = torch.device(args.device)
    torch.manual_seed(args.seed)
    if device.type == 'cuda':
        torch.set_float32_matmul_precision('high')
    splits, index_sha256 = index_reader(args.root)
    policy_sha256 = sha256(Path(policy.__file__))
    cache_dir = args.cache_dir or args.root / '.bc-cache'
    print('Loading training split', flush=True)
    data = Split(splits['train'], cache_dir, policy_sha256, device, episode_reader)
    print('Loading validation split', flush=True)
    val = Split(splits['val'], cache_dir, policy_sha256, device, episode_reader)
    model = BCModel().to(device)
    model.state_mean.copy_(data.state.mean(0))
    model.state_std.copy_(data.state.std(0, unbiased=False).clamp_min(0.01))
    weights = activity_weights(data.actions)
    # Replan after two steps. Later targets provide a weaker auxiliary signal.
    discount = (0.85 ** data.offsets.float())[None, :, None]
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=1e-4)
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(
        optimizer, T_max=args.epochs, eta_min=args.lr / 10)
    result = {
        'index_sha256': index_sha256, 'policy_sha256': policy_sha256,
        'device': str(device), 'torch_version': str(torch.__version__),
        'python': platform.python_version(), 'cuda': torch.version.cuda,
        'gpu': torch.cuda.get_device_name(device) if device.type == 'cuda' else None,
        'trainer_sha256': sha256(Path(__file__)), 'cache_sha256': sha256(Path(__file__).with_name('cache.py')),
        'seed': args.seed, 'epochs': args.epochs, 'batch_size': args.batch_size, 'lr': args.lr,
        'train_episodes': len(splits['train']), 'val_episodes': len(splits['val']),
        'train_transitions': len(data.actions), 'val_transitions': len(val.actions),
        'horizon': HORIZON, 'execute_steps': EXECUTE_STEPS, 'active_weights': weights.tolist(),
        'selection': 'minimum validation weighted_mse on decoded actions at recorded observations',
        'history': [],
    }
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    best = math.inf
    for epoch in range(1, args.epochs + 1):
        model.train()
        loss_sum = torch.zeros((), device=device)
        order = torch.randperm(len(data.actions), device=device)
        for rows in order.split(args.batch_size):
            target, valid = data.targets(rows)
            optimizer.zero_grad(set_to_none=True)
            prediction = model(data.rgb[rows], data.state[rows])
            loss = weighted_mse(prediction, target, weights, valid[..., None] * discount)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            loss_sum += loss.detach() * len(rows)
        schedule.step()
        loss_value = loss_sum.item() / len(order)
        if not math.isfinite(loss_value):
            raise FloatingPointError('non-finite training loss')
        metrics = evaluate(model, val, args.batch_size, weights)
        entry = {'epoch': epoch, 'train_loss': loss_value, 'val': metrics}
        result['history'].append(entry)
        if metrics['weighted_mse'] < best:
            best = metrics['weighted_mse']
            tmp = out / 'model.pt.tmp'
            torch.save(model.state_dict(), tmp)
            tmp.replace(out / 'model.pt')
            result.update(best_epoch=epoch, best_val=metrics, model_sha256=sha256(out / 'model.pt'))
        result['elapsed_s'] = time.monotonic() - started
        tmp = out / 'metrics.json.tmp'
        tmp.write_text(json.dumps(result, indent=2, allow_nan=False) + '\n')
        tmp.replace(out / 'metrics.json')
        print(json.dumps(entry, allow_nan=False), flush=True)
    (out / 'SHA256SUMS').write_text(
        f"{result['model_sha256']}  model.pt\n{sha256(out / 'metrics.json')}  metrics.json\n")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--cache-dir', type=Path)
    parser.add_argument('--device', choices=['cpu', 'cuda'], default='cuda')
    parser.add_argument('--epochs', type=int, default=40)
    parser.add_argument('--batch-size', type=int, default=128)
    parser.add_argument('--lr', type=float, default=1e-3)
    parser.add_argument('--seed', type=int, default=42)
    args = parser.parse_args(argv)
    if args.epochs < 1 or args.batch_size < 1 or not math.isfinite(args.lr) or args.lr <= 0:
        parser.error('--epochs, --batch-size and --lr must be positive and finite')
    if args.device == 'cuda' and not torch.cuda.is_available():
        parser.error('CUDA unavailable. Use --device cpu for a local smoke test.')
    train(args)


if __name__ == '__main__':
    main()
