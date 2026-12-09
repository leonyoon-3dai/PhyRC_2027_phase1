"""Draw the report's training and evaluation resource figures from the recorded runs."""

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import BoundaryNorm, ListedColormap
from matplotlib.patches import Patch
from matplotlib.ticker import MaxNLocator
import numpy as np


INK = "#18353c"
TEAL = "#007c70"
OCHRE = "#ab5718"
BLUE = "#446aa0"
PAPER = "#fafaf7"


def style():
    plt.rcParams.update({
        "font.family": "DejaVu Sans", "font.size": 10, "axes.labelcolor": INK,
        "axes.titlecolor": INK, "text.color": INK, "xtick.color": INK, "ytick.color": INK,
        "axes.spines.top": False, "axes.spines.right": False, "axes.edgecolor": "#aeb9b3",
        "axes.facecolor": PAPER, "figure.facecolor": PAPER,
        "grid.color": "#ced8d1", "grid.alpha": 0.65, "axes.axisbelow": True,
    })


def panel(ax, x_label, y_label):
    ax.grid(axis="y", linewidth=0.7)
    ax.set_xlabel(x_label)
    ax.set_ylabel(y_label)
    ax.xaxis.set_major_locator(MaxNLocator(5, integer=True))
    ax.yaxis.set_major_locator(MaxNLocator(5))
    ax.margins(x=0.04, y=0.16)


def plot_training(run, media):
    cnn = json.loads((run / "cnn/metrics.json").read_text())
    fig, axes = plt.subplots(2, 3, figsize=(13, 6.6), layout="constrained")
    epochs = [s["epoch"] for s in cnn["history"]]
    cnn_val = [s["val"]["weighted_mse"] for s in cnn["history"]]
    axes[0, 0].set_title("B    CNN behavior cloning", fontsize=15, loc="left", weight="bold")
    axes[0, 0].plot(epochs, [s["train_loss"] for s in cnn["history"]], color=TEAL, lw=2.2)
    panel(axes[0, 0], "Training epoch", "Weighted action loss")
    validation = [
        (axes[1, 0], epochs, cnn_val, cnn["best_epoch"], cnn["best_val"]["zero_weighted_mse"], TEAL, "Epoch"),
    ]
    for col, folder, title, color in ((1, "vla", "C    π0.5", OCHRE), (2, "smol", "D    SmolVLA", BLUE)):
        data = json.loads((run / folder / "train/metrics.json").read_text())
        ax = axes[0,col]
        ax.set_title(title, fontsize=15, loc="left", weight="bold")
        steps = [r["step"] for r in data["history"]]
        losses = [r["loss"] for r in data["history"]]
        ax.plot(steps, losses, alpha=0.35, lw=1, color=color, label="Batch")
        if len(steps) >= 10:
            ax.plot(steps[9:], np.convolve(losses, np.ones(10)/10, mode="valid"),
                    color=color, lw=1.8, label="10-update mean")
            ax.legend(frameon=False)
        panel(ax, "Optimizer update", "Flow-matching loss")
        cv = data["validations"]
        validation.append((axes[1,col], [d["step"] for d in cv], [d["weighted_mse"] for d in cv],
                           data["best_step"], cv[0]["zero_weighted_mse"], color, "Update"))
    for ax, x, y, selected, zero, color, name in validation:
        best_y = y[x.index(selected)]
        ax.axhline(zero, color="#757677", linestyle="--", lw=1.1, label="Neutral commands")
        ax.plot(x, y, color=color, lw=2, marker="o" if len(x) < 8 else None)
        ax.scatter([selected], [best_y], s=65, c=color, edgecolors="white", zorder=3,
                   label=f"Selected {name.lower()} {selected}")
        panel(ax, name, "Held-out weighted MSE")
        ax.legend(frameon=False, fontsize=9)
    fig.savefig(media / "training-curves.png", dpi=135)
    plt.close(fig)


def plot_resources(run, media):
    fig, axes = plt.subplots(2, 3, figsize=(13, 6.5), layout="constrained")
    for col, (model, name, color) in enumerate((("B","CNN",TEAL), ("C","π0.5",OCHRE), ("D","SmolVLA",BLUE))):
        with (run / "evaluations" / model / "resources.csv").open() as f:
            rows = list(csv.DictReader(f))
        times = [datetime.fromisoformat(r["utc"]).timestamp() for r in rows]
        minutes = (np.array(times) - times[0]) / 60
        top, bottom = axes[:, col]
        top.set_title(f"{model}    {name}", fontsize=15, loc="left", weight="bold")
        top.plot(minutes, [float(r["gpu_pct"]) for r in rows], color=color, lw=1.25, label="GPU device")
        top.plot(minutes, [float(r["host_cpu_pct"]) for r in rows], color=INK, lw=1.1, label="Host CPU")
        panel(top, "Wall minutes since launch", "Utilization (%)")
        top.set_ylim(-3, 105)
        top.legend(frameon=False, fontsize=9)
        bottom.plot(minutes, [float(r["gpu_vram_mib"])/1024 for r in rows],
                    color=color, lw=1.6, label="Device VRAM")
        bottom.plot(minutes, [float(r["host_ram_used_gib"]) for r in rows],
                    color=INK, lw=1.3, label="Host RAM")
        panel(bottom, "Wall minutes since launch", "Used memory (GiB)")
        bottom.set_ylim(bottom=0)
        bottom.legend(frameon=False, fontsize=9)
    fig.savefig(media / "evaluation-resources.png", dpi=135)
    plt.close(fig)


def plot_grippers(run, media):
    with np.load(run / "heldout/B.npz") as b:
        reference = b["target"].copy()
    samples = [reference]
    for source, label in (("heldout/A.npz","prediction"), ("heldout/B.npz","prediction"),
                          ("vla/train/best-heldout.npz","predicted"), ("smol/train/best-heldout.npz","predicted")):
        with np.load(run / source) as result:
            target = result["target"]
            if target.shape != reference.shape or not np.array_equal(target[:, 8::9], reference[:, 8::9]):
                raise ValueError("Held-out gripper labels are not aligned")
            samples.append(result[label])
    matrices = [np.stack([s[:, 8+9*robot] for s in samples]) for robot in (0,1)]
    colors = ["#087c84", "#e4e7e3", "#bd521f"]
    cmap = ListedColormap(colors)
    fig, axes = plt.subplots(2, 1, figsize=(10, 4.5), layout="constrained", sharex=True)
    seconds = reference.shape[0] / 20
    for robot, (ax, matrix) in enumerate(zip(axes, matrices)):
        ax.imshow(matrix, aspect="auto", interpolation="nearest", origin="upper",
                  cmap=cmap, norm=BoundaryNorm([-2, -.5, .5, 2], cmap.N),
                  extent=(0,seconds,4.5,-0.5))
        ax.set_yticks([0,1,2,3,4], ["Operator", "A", "B", "C", "D"])
        ax.set_title(f"R{robot} gripper", fontsize=13, weight="bold", loc="left")
    axes[-1].set_xlabel("Simulation seconds in the held-out human demonstration")
    axes[0].legend(handles=[Patch(color=c,label=t) for c,t in zip(colors,("Open","Keep","Close"))],
                   loc="lower right", bbox_to_anchor=(1,1.0), ncols=3, frameon=False)
    fig.savefig(media / "heldout-grippers.png", dpi=145)
    plt.close(fig)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("run", type=Path)
    p.add_argument("media", type=Path)
    args = p.parse_args()
    args.media.mkdir(parents=True, exist_ok=True)
    style()
    plot_training(args.run, args.media)
    plot_resources(args.run, args.media)
    plot_grippers(args.run, args.media)


if __name__ == "__main__":
    main()
