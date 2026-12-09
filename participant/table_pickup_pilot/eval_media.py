"""Render recorded public cameras into a labeled five-view video and overview contact sheet."""

import argparse
from pathlib import Path
import subprocess

from PIL import Image, ImageDraw, ImageFont


def font(size):
    path = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    return ImageFont.truetype(path, size)


def tile(path, label, step):
    with Image.open(path) as strip:
        if strip.size != (1280, 256):
            raise ValueError(f"Invalid five-camera strip {path}")
        cams = [strip.crop((i * 256, 0, (i + 1) * 256, 256)) for i in range(5)]
    im = Image.new("RGB", (1024, 594), "#0d1522")
    draw = ImageDraw.Draw(im)
    draw.text(
        (10, 7),
        f"{label}   |   seed 42   |   {step / 20:05.1f} s   |   action {step}/1460",
        font=font(21),
        fill="white",
    )
    positions = [
        (0, 55, 512, "Overview"),
        (768, 338, 256, "R0 wrist"),
        (512, 338, 256, "R1 wrist"),
        (768, 55, 256, "R0 head"),
        (512, 55, 256, "R1 head"),
    ]
    for cam, (x, y, size, title) in zip(cams, positions):
        draw.text((x + 6, y - 20), title, font=font(16), fill="#c0d2e0")
        im.paste(cam.resize((size, size), Image.Resampling.BILINEAR), (x, y))
    return im


def render(frames, media, label, poster_time=73.0):
    media.mkdir(exist_ok=True, parents=True)
    output = media / f"{label}-five-cameras.mp4"
    if output.exists():
        raise FileExistsError(output)
    samples = sorted(frames.glob("*.jpg"))
    if [int(p.stem) for p in samples] != list(range(0, 1461, 4)):
        raise ValueError("Expected 366 frames at 5 Hz over 73 simulated seconds")
    sheet = Image.new("RGB", (1024, 590), "#0d1522")
    draw = ImageDraw.Draw(sheet)
    draw.text((12, 7), f"{label}  |  overview  |  seed 42", font=font(20), fill="white")
    marks = (0, 200, 400, 600, 800, 1000, 1200, 1460)
    poster_step = max(0, min(1460, round(poster_time * 5) * 4))
    command = [
        "ffmpeg",
        "-nostdin",
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        "1024x594",
        "-r",
        "20",
        "-i",
        "-",
        "-an",
        "-vcodec",
        "libx264",
        "-crf",
        "19",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(output),
    ]
    with subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:
        for path in samples:
            step = int(path.stem)
            frame = tile(path, label, step)
            encoder.stdin.write(frame.tobytes())
            if step == poster_step:
                frame.save(media / f"{label}-five-cameras.jpg", quality=95)
            if step in marks:
                i = marks.index(step)
                x, y = (i % 4) * 256, 34 + (i // 4) * 278
                with Image.open(path) as strip:
                    sheet.paste(strip.crop((0, 0, 256, 256)), (x, y))
                draw.text((x + 6, y + 257), f"{step / 20:g} s", font=font(16), fill="#e1ecf6")
        encoder.stdin.close()
        if encoder.wait() != 0:
            raise RuntimeError("ffmpeg video encoding failed")
    sheet.save(media / f"{label}-overview.jpg", quality=92)
    print(output, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("condition", choices=["B", "C", "D"])
    p.add_argument("--frames", type=Path, required=True)
    p.add_argument("--media", type=Path, required=True)
    p.add_argument("--poster-time", type=float, default=73.0)
    a = p.parse_args()
    render(a.frames, a.media, a.condition, a.poster_time)
