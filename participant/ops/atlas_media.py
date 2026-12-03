"""Export the complete, contiguous five-camera episode into its original timebase."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
import time


ROOT = Path(__file__).resolve().parents[2]
PUBLIC = ROOT / 'output/atlas-live/runs'
LAYOUT = ('[0:v]split=3[o][r][s];'
          '[o]crop=256:276:128:0,pad=256:552:0:138:color=0x121821[base];'
          '[s]crop=120:20:0:0[step];[base][step]overlay=4:416[left];'
          '[r]crop=512:552:0:276[right];[left][right]hstack[out]')
FIRST_WIDE_OVERVIEW_DEMO = 58
WIDE_OVERVIEW_SIZE = (1024, 552)
WIDE_OVERVIEW_LAYOUT = (
    '[0:v]split=4[o][r][l][s];'
    '[o]crop=256:256:128:20,scale=512:512:flags=lanczos,setsar=1,'
    'pad=512:552:0:20:color=0x121821[overview];'
    '[l]crop=256:20:128:0[label];[overview][label]overlay=0:0[titled];'
    '[s]crop=120:20:0:0[step];[titled][step]overlay=4:532[left];'
    '[r]crop=512:552:0:276,setsar=1[right];[left][right]hstack[out]'
)


def encode_frames(frames, first, last, target, *, appendable=False, layout=LAYOUT):
    if any(not (frames / f'{step:06d}.jpg').is_file() for step in range(first, last+1)):
        raise FileNotFoundError('Incomplete five-camera frame sequence')
    # Replay updates append independently encoded ranges. No B-frames keeps DTS and
    # PTS aligned at the join, including when the previous clip has just one frame.
    options = ['-bf', '0'] if appendable else []
    subprocess.run(['nice', '-n', '5', 'ffmpeg', '-nostdin', '-y', '-loglevel', 'error', '-xerror',
                    '-framerate', '20', '-start_number', str(first), '-threads', '2',
                    '-i', str(frames / '%06d.jpg'), '-frames:v', str(last-first+1),
                    '-filter_complex_threads', '1', '-filter_complex', layout, '-map', '[out]',
                    '-an', '-c:v', 'libx264', '-threads', '2', '-preset', 'veryfast', '-crf', '16',
                    *options, '-pix_fmt', 'yuv420p', '-movflags', '+faststart', str(target)],
                   check=True, timeout=90)


def replay_cache_prefix(run, *, balanced=False):
    match = re.fullmatch(r'atlas-demo([0-9]{4,})-a[0-9]{2,}', run)
    if not match:
        raise KeyError(run)
    if balanced:
        return 'balanced-'
    return 'overview-' if int(match[1]) >= FIRST_WIDE_OVERVIEW_DEMO else ''


def replay(output, run, step, *, balanced=False):
    """Serve an immutable, contiguous prefix. The origin serializes cache writers."""
    if step < 0:
        raise KeyError(run)
    prefix = replay_cache_prefix(run, balanced=balanced)
    layout = WIDE_OVERVIEW_LAYOUT if prefix == 'overview-' else LAYOUT
    cache = output / 'atlas-replay'
    cache.mkdir(exist_ok=True)
    directory = cache / run
    # Different compositions have separate immutable clips and concat blocks.
    target = directory / f'{prefix}{step}.mp4'
    if target.is_file():
        return target
    state = json.loads((output / 'atlas-live/state.json').read_bytes())
    # An in-flight request may reach the origin just after its lane rolls over.
    rows = state.get('lanes', []) + state.get('completed', [])[-2:]
    row = next((r for r in rows if r.get('run_id') == run), None)
    if not row:
        raise KeyError(run)
    if step > (row.get('step') or 0):
        raise FileNotFoundError('Waiting for a committed step')
    frames = (output / 'atlas-continuations' / run / 'frames' if row.get('start_mode') == 'checkpoint'
              else output / 'operator-traces' / run / 'segment-frames')
    cutoff = time.time() - 3600
    for old in cache.glob('atlas-demo*-a*'):
        if old != directory and old.stat().st_mtime < cutoff:
            shutil.rmtree(old)
    directory.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=directory) as temp:
        folder = Path(temp)
        parts = []
        # A fixed block always has the same bytes, including when a browser
        # reopens an evicted prefix with a Range request. Encode each full
        # second only once; the last partial second can still grow.
        for first in range(0, step+1, 20):
            last = min(first+19, step)
            block = directory / f'{prefix}block-{first}.mp4'
            part = folder / f'part-{first}.mp4'
            if last == first+19 and block.is_file():
                os.link(block, part)
            else:
                encode_frames(frames, first, last, part, appendable=True, layout=layout)
                if last == first+19:
                    os.link(part, block)
            parts.append(part)
        if len(parts) > 1:
            manifest = folder / 'input.txt'
            manifest.write_text(''.join(f"file '{part.name}'\n" for part in parts))
            joined = folder / 'joined.mp4'
            subprocess.run(['nice', '-n', '5', 'ffmpeg', '-nostdin', '-loglevel', 'error', '-xerror',
                            '-f', 'concat', '-i', str(manifest), '-c', 'copy',
                            '-movflags', '+faststart', str(joined)], check=True, timeout=30)
            joined.replace(target)
        else:
            parts[0].replace(target)
    # Keep recent ranges available to browsers which have opened them; an older
    # range requested later can be rebuilt from its original frames.
    previous = [p for p in directory.glob(f'{prefix}[0-9]*.mp4') if p != target]
    for old in sorted(previous, key=lambda p: int(p.stem.removeprefix(prefix)), reverse=True)[2:]:
        old.unlink()
    return target


def export(run):
    match = re.fullmatch(r'atlas-demo([0-9]+)-a[0-9]+', run)
    if not match:
        raise ValueError('Invalid Atlas run')
    trace = ROOT / 'output/operator-traces' / run
    capture = ROOT / 'output/collections' / run
    frames = trace / 'segment-frames'
    branch = ROOT / 'output/atlas-continuations' / run
    if (branch / 'report.json').is_file():
        frames, capture = branch / 'frames', branch / 'rollout'
    validation = json.loads((capture / 'validation.json').read_bytes())
    last = validation['validated_transitions']
    if not validation['quality_passed'] or not last:
        raise ValueError('Full-episode export requires a validated capture')
    PUBLIC.mkdir(parents=True, exist_ok=True)
    args = ['ffmpeg', '-nostdin', '-y', '-hide_banner', '-loglevel', 'error']
    video = PUBLIC / (run + '.mp4')
    if not video.exists():
        tmp = video.with_suffix('.part.mp4')
        layout = WIDE_OVERVIEW_LAYOUT if int(match[1]) >= FIRST_WIDE_OVERVIEW_DEMO else LAYOUT
        encode_frames(frames, 0, last, tmp, layout=layout)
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
