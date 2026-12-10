"""Rebuild the historical seed-42 first-minute readout. Requires Pillow and ffmpeg."""

import hashlib
import json
from io import BytesIO
from pathlib import Path
import subprocess

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
PILOT = ROOT / "docs/table-pickup-pilot"
OUT = ROOT / "docs/initial-experiment/media"
HZ = 5
LAST = 60 * HZ
MODELS = {"C": "π0.5", "D": "SmolVLA"}

# Coordinates in the published, labeled 1024 x 594 five-view MP4.
# See participant/table_pickup_pilot/eval_media.py for its layout.
PANELS = (
    (3.0, "R0 head", 768, 55),
    (11.2, "R0 wrist", 768, 338),
    (38.2, "R1 wrist", 512, 338),
)


def read_json(path):
    return json.loads(path.read_text())


def sample_indices(camera, expected_samples):
    indices = set()
    for start, stop in camera["ranges_s"]:
        indices.update(range(round(start * HZ), round(stop * HZ) + 1))
    if (len(indices) != camera["frames_with_candidate"] or
            not indices.issubset(range(expected_samples))):
        raise ValueError("Inconsistent source ranges and camera frame count")
    return {index for index in indices if index <= LAST}


def describe(indices):
    return {
        "frames": len(indices),
        "first_sim_s": min(indices) / HZ if indices else None,
        "last_sim_s": max(indices) / HZ if indices else None,
    }


def extract_view(video, sim_s, x, y):
    index = round(sim_s * HZ)
    frame = subprocess.check_output([
        "ffmpeg", "-nostdin", "-v", "error", "-i", str(video),
        "-vf", f"select=eq(n\\,{index}),crop=256:256:{x}:{y}:exact=1",
        "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-",
    ])
    return Image.open(BytesIO(frame)).convert("RGB")


def font(size, bold=False):
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    return ImageFont.truetype(name, size)


def figure(timelines):
    canvas = Image.new("RGB", (930, 806), "#14222e")
    draw = ImageDraw.Draw(canvas)
    draw.text((24, 16), "The first 60 seconds", font=font(30, True), fill="white")
    draw.text((25, 59), "Archived pickup pilot  /  Seed 42  /  Simulation time", font=font(19), fill="#bdd0db")
    for col, (sec, name, _, _) in enumerate(PANELS):
        draw.text((118 + col * 268, 99), f"{sec:g} s   ·   {name}", font=font(18, True), fill="white")

    for row, (label, model) in enumerate(MODELS.items()):
        y = 136 + 266 * row
        draw.text((18, y + 112), model, font=font(19, True), fill="white")
        video = PILOT / "media" / f"{label}-five-cameras.mp4"
        for col, (sec, _, x, cam_y) in enumerate(PANELS):
            canvas.paste(extract_view(video, sec, x, cam_y), (118 + col * 268, y))

    draw.text((18, 679), "SmolVLA · blue garment candidate in either camera", font=font(18, True), fill="white")
    left, width = 118, 790
    for i, (view, color) in enumerate([("head", "#7dd3c7"), ("wrist", "#ffc478")]):
        y = 721 + i * 27
        draw.text((18, y - 7), view.title(), font=font(15), fill="white")
        draw.rectangle((left, y, left + width - 1, y + 10), fill="#435265")
        for sample in sorted(timelines["D"][view]):
            x1 = left + sample * width // (LAST + 1)
            x2 = left + (sample + 1) * width // (LAST + 1) - 1
            draw.rectangle((x1, y, x2, y + 10), fill=color)
    for sec in (0, 15, 30, 45, 60):
        x = left + round(sec / 60 * (width - 1))
        draw.text((x, 774), f"{sec} s", anchor="mt", font=font(14), fill="#d3e3ee")
    canvas.save(OUT / "pilot-first-minute.jpg", quality=90, optimize=True)


def video():
    """Align the first 301 source frames; output 15.05 s at the pilot's 4x speed."""
    panels = []
    for i in range(2):
        panels.append(f"[{i}:v]trim=end_frame={LAST + 1},split=3[r{i}a][r{i}b][r{i}c]")
        for label, (_, _, x, y) in zip("abc", PANELS):
            panels.append(f"[r{i}{label}]crop=256:256:{x}:{y}:exact=1[v{i}{label}]")
        panels.append(f"[v{i}a][v{i}b][v{i}c]hstack=inputs=3[row{i}]")
    panels.append("[row0][row1]vstack,pad=884:598:116:86:color=0x14222e")
    fontfile = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    def label(text, x, y, size):
        return f"drawtext=fontfile={fontfile}:text='{text}':x={x}:y={y}:fontsize={size}:fontcolor=white"
    header = [
        label("Seed 42  /  archived first minute  /  4x", 15, 12, 24),
        label("%{eif\\:floor(n/5)\\:d}.%{eif\\:mod(n\\,5)*2\\:d} s", 745, 12, 24),
        label("R0 head", 122, 56, 18), label("R0 wrist", 378, 56, 18), label("R1 wrist", 634, 56, 18),
        label("π0.5", 12, 200, 20), label("SmolVLA", 12, 462, 20),
    ]
    panels[-1] += "," + ",".join(header) + "[out]"
    inputs = []
    for model in MODELS:
        inputs.extend(["-i", str(PILOT / "media" / f"{model}-five-cameras.mp4")])
    subprocess.run(["ffmpeg", "-y", "-nostdin", "-v", "error", *inputs, "-filter_complex",
                    ";".join(panels), "-map", "[out]", "-an", "-c:v", "libx264", "-crf", "23",
                    "-preset", "fast", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                    str(OUT / "pilot-first-minute.mp4")], check=True)


def main():
    visibility_file = PILOT / "media/approach-readout.json"
    geometry_file = PILOT / "media/table-proximity.json"
    evidence_file = PILOT / "evidence.json"
    visibility = read_json(visibility_file)
    geometry = read_json(geometry_file)["conditions"]
    evidence = read_json(evidence_file)["evaluations"]
    sources = [visibility_file, geometry_file, evidence_file]
    result = {
        "scope": "Retrospective of the original seed-42 pickup trials; time interval [0, 60] simulation seconds. No new rollout or independent task reset.",
        "camera_hz": HZ,
        "sampled_boundaries_including_initial": LAST + 1,
        "color_proxy": visibility["definition"].split("Per 256x256 image: ")[-1],
        "interpretation": "Color is a visibility proxy; occlusion, lighting and other blue surfaces can affect it. Camera counts are not task success rates.",
        "still_panels": [{"sim_s": sec, "camera": view} for sec, view, _, _ in PANELS],
        "models": {},
    }
    timelines = {}
    for label, model in MODELS.items():
        original = visibility["conditions"][label]
        trial = evidence[label]
        if trial["seed"] != 42 or trial["sim_seconds"] < 60 or original["run_id"] != geometry[label]["run"]:
            raise ValueError(f"Mismatched source episodes for {model}")
        camera_samples = {
            name: sample_indices(camera, original["n_frames"])
            for name, camera in original["views"].items()
        }
        unions = {
            view: camera_samples[f"r0_{view}"] | camera_samples[f"r1_{view}"]
            for view in ("head", "wrist")
        }
        timelines[label] = unions
        result["models"][model] = {
            "run_id": original["run_id"],
            "any_head": describe(unions["head"]),
            "any_wrist": describe(unions["wrist"]),
            "head_and_wrist_same_boundary": len(unions["head"] & unions["wrist"]),
            "by_camera": {view: describe(samples) for view, samples in camera_samples.items()},
            "grippers_ever_attached_by_60s": sum(
                1 for robot in trial["robots"]
                if robot["attachment"]["first_s"] is not None and robot["attachment"]["first_s"] <= 60
            ),
        }
        sources.append(PILOT / "media" / f"{label}-five-cameras.mp4")

    # The published full-window minima are also minima of the prefix when attained within it.
    for label, robot in (("C", 0), ("D", 1)):
        grasp = geometry[label]["grasp_center"][robot]
        if not 0 <= grasp["first_minimum_s"] <= 60:
            raise ValueError("Full-window minimum falls outside the prefix")
        result["models"][MODELS[label]]["selected_gripper_closest_to_table_xy"] = {
            "robot": robot,
            "first_sim_s": grasp["first_minimum_s"],
            "xy_distance_to_table_footprint_m": grasp["minimum_m"],
            "signed_height_above_table_m": grasp["height_above_tabletop_m_at_minimum_xy"],
        }

    result["input_sha256"] = {
        str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest() for path in sources
    }
    OUT.mkdir(parents=True, exist_ok=True)
    figure(timelines)
    video()
    (OUT / "pilot-first-minute.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
