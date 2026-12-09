"""Compare a fixed blue-color visibility proxy in recorded public cameras at 5 Hz."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

CAMS = ("overview", "r0_wrist", "r1_wrist", "r0_head", "r1_head")
STEPS = list(range(0, 1461, 4))


def blue_patch(view):
    red, green, blue = view.astype(np.int16).transpose(2, 0, 1)
    mask = (blue >= 100) & (blue - red >= 45) & (blue - green >= 30)
    pixels = int(mask.sum())
    if pixels < 64:
        return 0, None
    # Erode a 4 × 4 square without a scipy/OpenCV dependency.
    solid = np.logical_and.reduce(
        [mask[dy : dy + 253, dx : dx + 253] for dy in range(4) for dx in range(4)]
    )
    if not solid.any():
        return 0, None
    y, x = np.where(mask)
    return pixels, [int(x.min()), int(y.min()), int(x.max()), int(y.max())]


def scan(folder):
    files = sorted(folder.glob("*.jpg"))
    if [int(p.stem) for p in files] != STEPS:
        raise ValueError(f"Missing or extra public evidence frames under {folder}")
    scans = []
    for path in files:
        with Image.open(path) as image:
            frame = np.asarray(image.convert("RGB"))
        if frame.shape != (256, 1280, 3):
            raise ValueError(f"Unexpected public strip at {path}")
        scans.append({cam: blue_patch(frame[:, i * 256 : (i + 1) * 256]) for i, cam in enumerate(CAMS)})
    return scans


def describe(samples, run_id):
    stats = {}
    for cam in CAMS:
        seen = [i for i, s in enumerate(samples) if s[cam][0]]
        peak = max(seen, key=lambda i: samples[i][cam][0]) if seen else None
        spans = []
        for i in seen:
            if spans and spans[-1][1] + 1 == i:
                spans[-1][1] = i
            else:
                spans.append([i, i])
        stats[cam] = dict(
            frames_with_candidate=len(seen),
            first_s=seen[0] / 5 if seen else None,
            last_s=seen[-1] / 5 if seen else None,
            ranges_s=[[a / 5, b / 5] for a, b in spans],
            peak_frame=STEPS[peak] if seen else None,
            peak_s=peak / 5 if seen else None,
            peak_pixels=samples[peak][cam][0] if seen else 0,
            peak_pixel_bounds=samples[peak][cam][1] if seen else None,
        )
    return dict(
        run_id=run_id,
        n_frames=len(samples),
        views=stats,
        any_head=sum(bool(s["r0_head"][0] or s["r1_head"][0]) for s in samples),
        any_wrist=sum(bool(s["r0_wrist"][0] or s["r1_wrist"][0]) for s in samples),
    )


def comparison(folders, scans, stats, media, fontfile):
    # Same simulation time and public camera down each column.
    columns = []
    for stat in stats.values():
        for cameras in (("r0_head", "r1_head"), ("r0_wrist", "r1_wrist")):
            cam = max(cameras, key=lambda k: stat["views"][k]["peak_pixels"])
            step = stat["views"][cam]["peak_frame"]
            if step is not None and (step, cam) not in columns:
                columns.append((step, cam))
    if not columns:
        columns.append((0, "r1_head"))
    if (1460, columns[-1][1]) not in columns:
        columns.append((1460, columns[-1][1]))
    canvas = Image.new("RGB", (176 + 268 * len(columns), 167 + 264 * len(folders)), "#f7f9f6")
    pen = ImageDraw.Draw(canvas)

    def write(x, y, s, size):
        pen.text((x, y), s, font=ImageFont.truetype(str(fontfile), size), fill="#14352d", anchor="lt")

    write(12, 10, "공개 카메라에서 본 파란 옷감 후보", 27)
    write(12, 52, "같은 시각의 RGB 영상 · 빨간 테두리 안의 작은 영역은 2배 확대 표시", 16)
    for j, (step, cam) in enumerate(columns):
        write(
            176 + 268 * j,
            91,
            f"{step / 20:g}초 · {cam[:2].upper()} " + ("헤드" if cam.endswith("head") else "손목"),
            19,
        )
    for i, (label, folder) in enumerate(folders.items()):
        y = 121 + 264 * i
        names = {"B": "B · CNN", "C": "C · π0.5", "D": "D · SmolVLA"}
        write(12, y + 68, names[label], 22)
        write(12, y + 105, f"헤드 {stats[label]['any_head']}/366", 16)
        write(12, y + 129, f"손목 {stats[label]['any_wrist']}/366", 16)
        for j, (step, cam) in enumerate(columns):
            k = CAMS.index(cam)
            with Image.open(folder / f"{step:04d}.jpg") as image:
                view = image.crop((k * 256, 0, (k + 1) * 256, 256))
            _, box = scans[label][step // 4][cam]
            if box:
                # Keep the qualifying pixels unobscured and magnify small patches at native-frame edges.
                left, top, right, bottom = box
                border = (max(0, left - 2), max(0, top - 2), min(255, right + 2), min(255, bottom + 2))
                if right - left < 56 and bottom - top < 40:
                    x = min(200, max(0, (left + right) // 2 - 28))
                    y0 = min(216, max(0, (top + bottom) // 2 - 20))
                    inset = view.crop((x, y0, x + 56, y0 + 40)).resize((112, 80), Image.Resampling.NEAREST)
                    inset_x = 3 if left >= 128 else 141
                    inset_y = 173 if top < 128 else 3
                    view.paste(inset, (inset_x, inset_y))
                    ImageDraw.Draw(view).rectangle(
                        (inset_x, inset_y, inset_x + 111, inset_y + 79), outline="white", width=2
                    )
                ImageDraw.Draw(view).rectangle(border, outline="#ef3a34", width=2)
            canvas.paste(view, (176 + 268 * j, y))
    write(
        12, canvas.height - 27, "프레임 수는 두 로봇 중 한 대 이상에서 색상 기준을 충족한 횟수입니다.", 14
    )
    canvas.save(media / "approach-comparison.jpg", quality=92)


def shirt_views(folder, media, fontfile):
    """Show the early D head and wrist observations with their original frame hashes."""
    layout = ((60, "r0_head", "R0 헤드"), (224, "r0_head", "R0 헤드"), (224, "r0_wrist", "R0 손목"))
    canvas = Image.new("RGB", (1024, 462), "#f7f9f6")
    pen = ImageDraw.Draw(canvas)

    def write(x, y, text, size):
        pen.text((x, y), text, font=ImageFont.truetype(str(fontfile), size), fill="#14352d", anchor="lt")

    write(12, 13, "D · R0 카메라에서 보인 테이블 위 셔츠", 29)
    write(12, 61, "오른쪽 두 영상은 같은 시각에 기록한 헤드와 손목 시야입니다.", 17)
    refs = []
    for index, (step, cam, cam_label) in enumerate(layout):
        f = folder / f"{step:04d}.jpg"
        k = CAMS.index(cam)
        with Image.open(f) as source:
            rgb = source.crop((k * 256, 0, (k + 1) * 256, 256))
        n, _ = blue_patch(np.asarray(rgb.convert("RGB")))
        if n == 0:
            raise ValueError(f"Unexpected public view for selected example: {f.name} {cam}")
        x = 12 + index * 336
        write(x, 97, f"{step / 20:.1f}초 · {cam_label}", 19)
        canvas.paste(rgb.resize((328, 328), Image.Resampling.BILINEAR), (x, 124))
        refs.append(
            dict(
                step=step,
                sim_seconds=step / 20,
                camera=cam,
                source_frame=f.name,
                source_strip_sha256=hashlib.sha256(f.read_bytes()).hexdigest(),
                blue_pixels=n,
            )
        )
    canvas.save(media / "D-shirt-views.jpg", quality=94)
    return refs


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("cases", nargs="+", choices=["B", "C", "D"])
    p.add_argument("--eval-root", type=Path, required=True)
    p.add_argument("--media", type=Path, required=True)
    p.add_argument(
        "--font", type=Path, required=True, help="A TTF with Korean glyphs such as Noto Sans KR."
    )
    args = p.parse_args()
    folders, scans, stats = {}, {}, {}
    for label in args.cases:
        launch = json.loads((args.eval_root / label / "launch.json").read_bytes())
        result = Path(launch["official_output"])
        folders[label] = result / "frames"
        scans[label] = scan(folders[label])
        stats[label] = describe(scans[label], result.name)
    report = dict(
        scope="Descriptive color proxy on public JPEG frames for the tested seed. A missing patch can reflect visibility or color. Color alone does not establish recognition, distance, attachment or success.",
        definition="Five cameras sampled at 5 Hz, boundaries 0 and 73 s included. Per 256x256 image: B>=100, B-R>=45, B-G>=30, >=64 qualifying pixels, including a solid 4x4 square.",
        conditions=stats,
    )
    args.media.mkdir(exist_ok=True, parents=True)
    if "D" in folders:
        report["D_shirt_views"] = shirt_views(folders["D"], args.media, args.font)
    (args.media / "approach-readout.json").write_text(json.dumps(report, indent=2) + "\n")
    comparison(folders, scans, stats, args.media, args.font)


if __name__ == "__main__":
    main()
