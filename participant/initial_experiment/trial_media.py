"""Render measured five-camera CP3 observations at simulation speed, including partial runs."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw, ImageFont

CAMERAS = (
    (0, 0, 34, "Overview"), (4, 256, 34, "R1 head"), (3, 512, 34, "R0 head"),
    (2, 256, 302, "R1 wrist"), (1, 512, 302, "R0 wrist"),
)
MODELS = {"pi05": "π0.5", "smolvla": "SmolVLA", "astra": "Astra ultra"}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def render(run, out, stop):
    launch = json.loads((run / "launch.json").read_bytes())
    frames = run / "result/frames"
    if not (0 < stop <= launch["steps"] == 1200) or stop % 4:
        raise ValueError("The last frame must be on a 5 Hz boundary at or before 60 seconds")
    model = MODELS[launch["model"]]
    back = "#152430"
    text = "#eef5f7"
    small = ImageFont.truetype("DejaVuSans.ttf", 15)
    large = ImageFont.truetype("DejaVuSans.ttf", 19)
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as tmp:
        media = Path(tmp) / "output.mp4"
        poster = Path(tmp) / "poster.jpg"
        enc = ["ffmpeg", "-nostdin", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
               "-s", "768x568", "-r", "5", "-i", "-", "-an", "-c:v", "libx264",
               "-crf", "22", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(media)]
        checksums = []
        with subprocess.Popen(enc, stdin=subprocess.PIPE) as pipe:
            for step in range(0, stop + 1, 4):
                image_path = frames / f"{step:04d}.jpg"
                checksums.append(digest(image_path))
                canvas = Image.new("RGB", (768, 568), back)
                draw = ImageDraw.Draw(canvas)
                draw.text((8, 5), f"{model}   /   T{launch['stage']}   /   seed {launch['seed']}   /   {step/20:.1f} s",
                          font=large, fill=text)
                with Image.open(image_path) as strip:
                    if strip.size != (1280, 256):
                        raise ValueError(f"Invalid official camera layout: {image_path}")
                    for view, x, y, name in CAMERAS:
                        canvas.paste(strip.crop((view * 256, 0, (view + 1) * 256, 256)), (x, y))
                        draw.rectangle((x, y, x + draw.textlength(name, font=small) + 10, y + 22), fill=back)
                        draw.text((x+5, y+2), name, font=small, fill=text)
                draw.text((12, 324), "Local simulator", font=large, fill=text)
                draw.text((12, 353), "60-second stage budget", font=small, fill=text)
                draw.text((12, 405), "Policy camera input", font=large, fill=text)
                draw.text((12, 435), "Overview and both wrists", font=small, fill=text)
                if step == stop:
                    canvas.save(poster, quality=90, optimize=True)
                pipe.stdin.write(canvas.tobytes())
            pipe.stdin.close()
            if pipe.wait():
                raise RuntimeError("ffmpeg encoding failed")
        meta = dict(run=launch["run"], condition=launch["condition"], model=launch["model"], seed=launch["seed"],
                    task=launch["stage"], source_commit=launch["cp3"], prefix_sha256=launch["prefix_sha256"],
                    simulated_seconds_shown=[0, stop/20], stage_budget_sim_s=60, playback_speed=1,
                    source_frame_hz=5, source_frame_count=len(checksums),
                    ordered_source_frame_digests_sha256=hashlib.sha256("".join(checksums).encode()).hexdigest(),
                    video_sha256=digest(media), poster_sha256=digest(poster),
                    note="Recorded public views; capture interval describes footage, not achievement of the task.")
        metadata = Path(tmp) / "metadata.json"
        metadata.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n")
        for path, ext in [(media, ".mp4"), (poster, ".jpg"), (metadata, ".json")]:
            path.replace(out.with_suffix(ext))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("run", type=Path)
    p.add_argument("--out", type=Path, required=True, help="Output path stem for MP4, JPEG, and JSON")
    p.add_argument("--stop-step", type=int, required=True)
    a = p.parse_args()
    render(a.run, a.out, a.stop_step)
