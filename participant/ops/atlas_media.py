"""Export the complete, contiguous five-camera episode into its original timebase."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess


ROOT = Path(__file__).resolve().parents[2]
PUBLIC = ROOT / 'output/atlas-live/runs'
LAYOUT = ('[0:v]split=3[o][r][s];'
          '[o]crop=256:276:128:0,pad=256:552:0:138:color=0x121821[base];'
          '[s]crop=120:20:0:0[step];[base][step]overlay=4:416[left];'
          '[r]crop=512:552:0:276[right];[left][right]hstack[out]')


def export(run):
    if not re.fullmatch(r'atlas-demo[0-9]+-a[0-9]+', run):
        raise ValueError('Invalid Atlas run')
    trace = ROOT / 'output/operator-traces' / run
    capture = ROOT / 'output/collections' / run
    frames = trace / 'segment-frames'
    validation = json.loads((capture / 'validation.json').read_bytes())
    last = validation['validated_transitions']
    if not validation['quality_passed'] or not last:
        raise ValueError('Full-episode export requires a validated capture')
    if any(not (frames / f'{step:06d}.jpg').is_file() for step in range(last+1)):
        raise ValueError('Incomplete five-camera frame sequence')
    PUBLIC.mkdir(parents=True, exist_ok=True)
    args = ['ffmpeg', '-nostdin', '-y', '-hide_banner', '-loglevel', 'error']
    video = PUBLIC / (run + '.mp4')
    if not video.exists():
        tmp = video.with_suffix('.part.mp4')
        subprocess.run([*args, '-framerate', '20', '-i', str(frames / '%06d.jpg'), '-frames:v', str(last+1),
                        '-filter_complex_threads', '1', '-filter_complex', LAYOUT, '-map', '[out]',
                        '-an', '-c:v', 'libx264', '-threads', '2', '-preset', 'veryfast', '-crf', '16',
                        '-pix_fmt', 'yuv420p', '-movflags', '+faststart', str(tmp)], check=True)
        tmp.replace(video)
    gif = PUBLIC / (run + '.gif')
    if not gif.exists():
        tmp = gif.with_suffix('.part.gif')
        # Per-frame palettes keep cloth colors legible as camera viewpoints change.
        filt = 'fps=5:round=up,split[a][b];[a]palettegen=stats_mode=single[p];[b][p]paletteuse=new=1:dither=bayer'
        subprocess.run([*args, '-threads', '2', '-i', str(video), '-filter_complex_threads', '1',
                        '-filter_complex', filt, '-loop', '0', str(tmp)], check=True)
        tmp.replace(gif)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run_id')
    args = parser.parse_args()
    os.nice(10)
    export(args.run_id)


if __name__ == '__main__':
    main()
