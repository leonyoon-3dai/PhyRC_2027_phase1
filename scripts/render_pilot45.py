"""Restore designated camera panels and render complete Pilot 45 GIF and MP4 files."""
import argparse
import concurrent.futures
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / 'output/pilot45-media'
RECEIPTS = [
    '20261125-demo1-18-private-backup.json',
    '20261126-demo19-23-private-backup.json',
    '20261126-demo24-25-private-backup.json',
    '20261126-demo26-32-private-backup.json',
]
# Keep all 256×256 camera pixels, the five original labels, and the original Step.
LAYOUT = ('[0:v]split=3[o][r][s];'
          '[o]crop=256:276:128:0,pad=256:552:0:138:color=0x121821[base];'
          '[s]crop=120:20:0:0[step];[base][step]overlay=4:416[left];'
          '[r]crop=512:552:0:276[right];[left][right]hstack[out]')
FFMPEG = ['ffmpeg', '-nostdin', '-v', 'error', '-threads', '1', '-filter_complex_threads', '1', '-filter_threads', '1', '-y']


def file_hash(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def sources():
    records = {}
    for name in RECEIPTS:
        receipt = json.loads((ROOT / 'docs/active' / name).read_text())
        for run in receipt['runs']:
            if run['run_id'] == '20261124T035439Z-demo7-sol-max':
                continue  # separately recorded preliminary 14-step wiring run
            n = run.get('demonstration', len(records) + 1)
            item = run['review_frames']
            records[n] = (run['review_frame_count'], receipt, item)
    provenance = ROOT / 'docs/gallery/20261127-demo37-45-videos/provenance.json'
    for record in json.loads(provenance.read_text())['episodes']:
        item = record['mp4']
        records[record['demo']] = (item['frames'], None, item)
    if set(records) != set(range(1, 46)) - {33, 34}:
        raise ValueError('Unexpected Pilot 45 source inventory')
    return records


def probe(path):
    cmd = ['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
           'stream=nb_frames,width,height,duration', '-of', 'json', str(path)]
    return json.loads(subprocess.check_output(cmd))['streams'][0]


def fetch_frames(receipt, item, scratch, count):
    path = subprocess.check_output(['hf', 'download', receipt['repo_id'], item['path'],
                                   '--revision', receipt['revision'], '--repo-type', receipt['repo_type'],
                                   '--quiet'], text=True).strip()
    cached = Path(path)
    if cached.stat().st_size != item['bytes'] or file_hash(cached) != item['sha256']:
        raise ValueError('Archived camera source checksum mismatch')
    expected = {f'{i:06d}.jpg' for i in range(count)}
    with tarfile.open(cached, 'r|gz') as archive:
        for member in archive:
            if not member.isfile() or member.name not in expected:
                raise ValueError(f'Unexpected camera frame {member.name}')
            expected.remove(member.name)
            with archive.extractfile(member) as src, (scratch / member.name).open('xb') as dst:
                shutil.copyfileobj(src, dst)
    if expected:
        raise ValueError(f'{len(expected)} missing camera frames')
    return ['-framerate', '20', '-i', str(scratch / '%06d.jpg')]


def render(demo, source):
    count, receipt, item = source
    OUTPUT.mkdir(parents=True, exist_ok=True)
    output_mp4 = OUTPUT / f'{demo}.mp4'
    output_gif = OUTPUT / f'{demo}.gif'
    complete = OUTPUT / f'{demo}.json'
    if complete.exists() and output_mp4.is_file() and output_gif.is_file():
        meta = json.loads(complete.read_text())
        if all(meta['bytes'][p.suffix[1:]] == p.stat().st_size for p in (output_mp4, output_gif)):
            return
    # Stage privately outside the directory served by the dashboard.
    with tempfile.TemporaryDirectory(dir=OUTPUT.parent, prefix=f'pilot45-{demo}-') as tmp:
        scratch = Path(tmp)
        if receipt:
            inputs = fetch_frames(receipt, item, scratch, count)
        else:
            original = ROOT / item['path']
            if file_hash(original) != item['sha256']:
                raise ValueError(f'Public MP4 checksum mismatch for {demo}')
            inputs = ['-i', str(original)]
        mp4, gif, palette = [scratch / x for x in ('out.mp4', 'out.gif', 'palette.png')]
        subprocess.run(FFMPEG + inputs + ['-filter_complex', LAYOUT, '-map', '[out]',
                       '-c:v', 'libx264', '-preset', 'veryfast', '-threads', '2',
                       '-crf', '14', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', str(mp4)], check=True)
        subprocess.run(FFMPEG + ['-i', str(mp4), '-vf', 'fps=2,palettegen=max_colors=256', '-frames:v', '1',
                                 '-threads', '1', str(palette)], check=True)
        subprocess.run(FFMPEG + ['-i', str(mp4), '-i', str(palette), '-filter_complex',
                       '[0:v][1:v]paletteuse=dither=bayer:bayer_scale=3:diff_mode=rectangle',
                       '-threads', '1', '-loop', '0', str(gif)], check=True)
        for path in (mp4, gif):
            meta = probe(path)
            if (int(meta['nb_frames']), meta['width'], meta['height']) != (count, 768, 552):
                raise ValueError(f'Frame validation failed for {demo}: {meta}')
            if abs(float(meta['duration']) - count / 20) > 0.061:
                raise ValueError(f'Duration mismatch for {demo}')
        meta = {'demo': demo, 'width': 768, 'height': 552, 'frames': count, 'fps': 20,
                'duration': round(count / 20, 2), 'source_sha256': item['sha256'],
                'bytes': {p.suffix[1:]: p.stat().st_size for p in (mp4, gif)}}
        stamp = scratch / 'verified.json'
        stamp.write_text(json.dumps(meta, indent=2) + '\n')
        mp4.replace(output_mp4)
        gif.replace(output_gif)
        stamp.replace(complete)
        print(f'Demo {demo} ready, {count} frames in both formats', flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--demo', type=int, action='append', help='render only this demo (repeatable)')
    p.add_argument('--workers', type=int, default=2)
    args = p.parse_args()
    all_sources = sources()
    order = args.demo or [25, 45, 44, 2, *[n for n in sorted(all_sources) if n not in (25, 45, 44, 2)]]
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        jobs = {pool.submit(render, demo, all_sources[demo]): demo for demo in order}
        errors = []
        for job in concurrent.futures.as_completed(jobs):
            try:
                job.result()
            except Exception as exc:
                print(f'Demo {jobs[job]} failed: {exc}', flush=True)
                errors.append(jobs[job])
    if errors:
        raise SystemExit(f'Incomplete demos: {sorted(errors)}')


if __name__ == '__main__':
    main()
