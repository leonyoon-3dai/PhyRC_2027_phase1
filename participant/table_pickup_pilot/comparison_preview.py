"""Build a synchronized GitHub animation from actual B/C/D public camera frames."""

import argparse
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--b", type=Path, required=True)
    parser.add_argument("--c", type=Path, required=True)
    parser.add_argument("--d", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    regular = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    face = ImageFont.truetype(regular, 22)
    small = ImageFont.truetype(regular, 17)
    samples = [*range(0, 1441, 40), 1460]
    with tempfile.TemporaryDirectory() as tmp:
        for i, k in enumerate(samples):
            image = Image.new("RGB", (804, 792), "#10292e")
            draw = ImageDraw.Draw(image)
            draw.text((12, 7), f"Seed 42   |   simulation {k/20:04.1f} / 73.0 s", font=face, fill="white")
            for j, title in enumerate(("Overview", "R0 head", "R1 head")):
                draw.text((102 + j*231, 43), title, font=small, fill="#cbe1df")
            for row, (folder, label, name) in enumerate(((args.b,"B","CNN"), (args.c,"C","pi0.5"), (args.d,"D","SmolVLA"))):
                y = 67 + row*240
                draw.text((18, y+82), label, font=face, fill="white")
                draw.text((6, y+110), name, font=small, fill="#d7e3d8")
                with Image.open(folder / f"{k:04d}.jpg") as raw:
                    if raw.size != (1280, 256):
                        raise ValueError(f"Unexpected camera capture dimensions at step {k}")
                    for col, camera in enumerate((0, 3, 4)):
                        panel = raw.crop((256*camera, 0, 256*(camera+1), 256))
                        image.paste(panel.resize((228, 228), Image.Resampling.LANCZOS), (102 + col*231, y))
            image.save(Path(tmp) / f"{i:03d}.png")
        subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
                        "-framerate", "4", "-i", str(Path(tmp) / "%03d.png"), "-filter_complex",
                        "split[a][b];[a]palettegen=max_colors=160[p];[b][p]paletteuse=dither=bayer:bayer_scale=4",
                        "-loop", "0", str(args.out)], check=True)


if __name__ == "__main__":
    main()
