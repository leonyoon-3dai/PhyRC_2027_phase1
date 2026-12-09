"""Offline distance from public robot centers to the initial target table's fixed XY footprint."""

import argparse
import hashlib
import json
from pathlib import Path
import sys

import numpy as np


def summary(values):
    near = int(np.argmin(values))
    return dict(
        start_m=float(values[0]),
        minimum_m=float(values[near]),
        first_minimum_s=near / 20,
        final_m=float(values[-1]),
    )


def distances(folder, rotation):
    launch = json.loads((folder / "launch.json").read_bytes())
    receipt = json.loads((folder / "summary.json").read_bytes())
    source = Path(launch["official_output"])
    (report_file,) = source.glob("episodes/*/result.json")
    result = json.loads(report_file.read_bytes())
    if (
        not result["valid"]
        or hashlib.sha256(report_file.read_bytes()).hexdigest() != receipt["source_result_sha256"]
    ):
        raise ValueError("Invalid or mismatched source evaluation")
    if not receipt["matches_A_spawn"] or receipt["seed"] != 42 or receipt["rows"] != 1461:
        raise ValueError("Unexpected initial placement or pilot horizon")
    table = result["metadata"]["garment_spawn"]
    center = np.asarray(table["table_center_world_m"][:2])
    half_size = np.asarray(table["table_size_m"][:2]) / 2
    with np.load(folder / "actions.npz") as trace:
        base = trace["base_pose_world"].astype(float)
        grasp_in_base = trace["grasp_pose_base"][:, :, :3].astype(float)
    if base.shape != (1461, 2, 7) or grasp_in_base.shape != (1461, 2, 3):
        raise ValueError("Incomplete public state trace")
    grasp_world = base[:, :, :3].copy()
    for step in range(len(base)):
        for robot in range(2):
            grasp_world[step, robot] += rotation(base[step, robot, 3:]) @ grasp_in_base[step, robot]
    tabletop_z = float(table["table_center_world_m"][2] + table["table_size_m"][2] / 2)
    traces = {}
    stats = {}
    for kind, positions in [("base_center", base[:, :, :2]), ("grasp_center", grasp_world[:, :, :2])]:
        outside = np.maximum(np.abs(positions - center) - half_size, 0)
        traces[kind] = np.linalg.norm(outside, axis=-1)
        stats[kind] = [summary(traces[kind][:, robot]) for robot in range(2)]
    for robot, row in enumerate(stats["grasp_center"]):
        step = int(np.argmin(traces["grasp_center"][:, robot]))
        z = float(grasp_world[step, robot, 2])
        row.update(z_m_at_minimum_xy=z, height_above_tabletop_m_at_minimum_xy=z - tabletop_z)
        inside = np.flatnonzero(traces["grasp_center"][:, robot] == 0)
        intervals = []
        for block in np.split(inside, np.flatnonzero(np.diff(inside) > 1) + 1):
            if block.size:
                height = grasp_world[block, robot, 2] - tabletop_z
                intervals.append(
                    dict(
                        first_s=int(block[0]) / 20,
                        last_s=int(block[-1]) / 20,
                        samples=int(block.size),
                        minimum_height_above_tabletop_m=float(height.min()),
                        maximum_height_above_tabletop_m=float(height.max()),
                    )
                )
        row["intervals_inside_table_xy"] = intervals
    return traces, dict(
        run=source.name,
        source_result_sha256=receipt["source_result_sha256"],
        source_public_states_sha256=hashlib.sha256((folder / "actions.npz").read_bytes()).hexdigest(),
        spawn_sha256=receipt["spawn_sha256"],
        table_index=table["table_index"],
        tabletop_z_m=tabletop_z,
        table_center_xy_m=center.tolist(),
        table_half_size_xy_m=half_size.tolist(),
        **stats,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", nargs="+", choices=["B", "C", "D"])
    parser.add_argument("--official", type=Path, required=True)
    parser.add_argument("--eval-root", type=Path, required=True)
    parser.add_argument("--media", type=Path, required=True)
    parser.add_argument("--font", type=Path, required=True, help="Korean TTF for the exported figure")
    args = parser.parse_args()
    sys.path.insert(0, str(args.official.resolve() / "src/PhyRC_Sim"))
    from Policy.state import rotation
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager

    font_manager.fontManager.addfont(str(args.font))
    plt.rcParams.update(
        {
            "font.family": font_manager.FontProperties(fname=str(args.font)).get_name(),
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.unicode_minus": False,
        }
    )
    curves, stats = {}, {}
    for case in args.cases:
        curves[case], stats[case] = distances(args.eval_root / case, rotation)
    args.media.mkdir(exist_ok=True, parents=True)
    (args.media / "table-proximity.json").write_text(
        json.dumps(
            dict(
                definition="Euclidean XY distance from robot base center or grasp center to the nearest point of the axis-aligned fixed table footprint at reset. Zero when projected inside. Uses 1,461 public poses after each rollout and the supervisor-side initial table record. It does not measure distance to moving cloth, table collision, or perceived visibility.",
                frequency_hz=20,
                interval_sim_s=[0, 73],
                conditions=stats,
            ),
            indent=2,
        )
        + "\n"
    )
    colors = {"B": "#00796f", "C": "#bb5b19", "D": "#5465ac"}
    fig, axes = plt.subplots(2, 2, figsize=(10, 6.3), sharex=True, sharey=True, constrained_layout=True)
    ts = np.arange(1461) / 20
    for row, (kind, name) in enumerate([("base_center", "차체 중심"), ("grasp_center", "그리퍼 중심")]):
        for robot, ax in enumerate(axes[row]):
            for case in args.cases:
                y = curves[case][kind][:, robot]
                ax.plot(ts, y, label=case, color=colors[case], linewidth=1.8)
                nearest = int(np.argmin(y))
                ax.scatter(ts[nearest], y[nearest], color=colors[case], s=16, zorder=3)
            ax.set(xlim=(0, 73), ylim=(-0.17, None), title=f"R{robot} {name}")
            ax.grid(axis="y", alpha=0.2)
        axes[row, 0].set_ylabel("테이블 영역까지 수평 거리 (m)")
    for ax in axes[-1]:
        ax.set_xlabel("시뮬레이션 시간 (초)")
    axes[0, 1].legend(loc="upper left", frameon=False, ncol=len(args.cases))
    fig.suptitle("셔츠가 처음 놓였던 테이블까지의 수평 거리 · 점은 최초 최솟값", fontsize=15)
    fig.savefig(args.media / "table-proximity.png", dpi=160)
    plt.close(fig)


if __name__ == "__main__":
    main()
