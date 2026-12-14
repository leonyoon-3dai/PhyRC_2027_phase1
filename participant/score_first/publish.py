"""Publish only a V9 pilot's public RGB montage, poster and gallery row.

Retry without launching the simulator: python -m participant.score_first.publish RUN
Use --local to leave a single media commit for a separate GitHub transport.
Use --prepare-only to verify and stage a run under RUN/publication without Git.
"""
import argparse
from fractions import Fraction
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw, ImageFont

from participant.score_first.check_zip import CP3, V9_STEPS, digest, read

ROOT = Path(__file__).resolve().parents[2]
GALLERY = Path('docs/initial-experiment/cp3-dec14')
ORIGIN = 'https://github.com/leonyoon-3dai/PhyRC_2027_phase1.git'
FONT = Path.home()/'.local/share/fonts/phyrc-NotoSansKR.ttf'
SIZE = (768, 624)
FRAME_STRIDE = 4  # 20 Hz policy, 5 Hz public frames
VIEWS = ((0, 8, 88, '개요'), (4, 260, 88, 'R1 머리'), (3, 512, 88, 'R0 머리'),
         (2, 260, 368, 'R1 손목'), (1, 512, 368, 'R0 손목'))


def verify(video, poster, count):
    """Decode every frame and verify presentation times, including the terminal boundary."""
    info = json.loads(subprocess.check_output([
        'ffprobe', '-v', 'error', '-show_entries',
        'stream=width,height,time_base,duration_ts:frame=best_effort_timestamp', '-of', 'json', video]))
    stream, = info['streams']
    base = Fraction(stream['time_base'])
    if ((stream['width'], stream['height']) != SIZE or stream['duration_ts']*base*15 != count
            or [f['best_effort_timestamp']*base*15 for f in info['frames']] != list(range(count))):
        raise ValueError('Unexpected montage dimensions, frame count or timing')
    with Image.open(poster) as image:
        image.load()
        if image.size != SIZE or image.format != 'JPEG':
            raise ValueError('Invalid poster')
    return dict(video_sha256=digest(video), poster_sha256=digest(poster))


def render(frames, video, poster, row, count, *, duration_s=60):
    back, text, mint, muted = '#112134', '#f6fbff', '#73ebd2', '#a0bad0'
    canvas = Image.new('RGB', SIZE, back)
    draw = ImageDraw.Draw(canvas)

    @lru_cache
    def font(size):
        face = ImageFont.truetype(str(FONT), size)
        if FONT.name == 'phyrc-NotoSansKR.ttf':
            face.set_variation_by_axes([600])
        return face

    def label(x, y, value, size=17, fill=text):
        draw.text((x, y), value, font=font(size), fill=fill, anchor='lt')

    draw.rectangle((8, 11, 76, 45), fill=mint)
    label(22, 19, 'CP3', 21, back)
    label(90, 15, row['title'], 22)
    label(582, 18, '공개 영상   /   3배속', 17, mint)
    draw.line((8, 54, 760, 54), fill='#40546a')
    for _, x, y, name in VIEWS:
        label(x+7, y-25, name, fill=muted)
    label(20, 380, f"개발 배치  {row['seed']}", 21)
    label(20, 417, '새 배치에서 시작' if row['valid'] else '실행 검증 미통과', 18, mint)
    draw.line((20, 463, 227, 463), fill='#40546a')
    label(20, 483, '시뮬레이션 시간', fill=muted)
    label(20, 580, '카메라 5대   ·   5 Hz', fill=muted)
    cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24',
           '-s', '768x624', '-r', '15', '-i', '-', '-an', '-c:v', 'libx264',
           '-crf', '20', '-threads', '4', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', video]
    target_x = 147 if duration_s >= 100 else 127
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as pipe:
        for i in range(count):
            with Image.open(frames/f'{FRAME_STRIDE*i:04d}.jpg') as strip:
                if strip.size != (1280, 256) or strip.mode != 'RGB' or strip.format != 'JPEG':
                    raise ValueError('Invalid public camera layout')
                for view, x, y, _ in VIEWS:
                    tile = strip.crop((256*view, 0, 256*(view+1), 256))
                    canvas.paste(tile.resize((248, 248)), (x, y))
            draw.rectangle((16, 504, 247, 565), fill=back)
            label(19, 514, f'{i/5:04.1f}', 38)
            label(target_x, 529, f'/  {duration_s}초', 20, muted)
            if i == count*2//3:
                canvas.save(poster, quality=90, optimize=True)
            pipe.stdin.write(canvas.tobytes())
        pipe.stdin.close()
        if pipe.wait():
            raise RuntimeError('Montage encoding failed')


def prepare(run):
    launch = read(run/'launch.json')
    version, seed, steps = launch['version'], launch['seed'], launch['steps']
    if (not re.fullmatch(r'v9-[0-9]{2,}', version) or seed not in (42, 18207, 26385)
            or launch['purpose'] != 'development' or not isinstance(steps, int) or steps not in V9_STEPS
            or launch['run'] != run.name or not re.fullmatch(f'dev{seed}_[a-f0-9]{{12}}', run.name)
            or launch['cp3'] != CP3 or '--record-rgbd' not in launch['command']):
        raise ValueError('Expected a V9 development run')
    report = read(run/'quantitative.json') if (run/'quantitative.json').exists() else {}
    resources = read(run/'resources.json')
    frames = run/'result/frames'
    expected = steps//FRAME_STRIDE + 1  # Include both initial and terminal observations.
    count = 0
    while count < expected and (frames/f'{FRAME_STRIDE*count:04d}.jpg').is_file():
        count += 1
    if count == 0 or (report.get('valid') and count != expected):
        raise ValueError('No publishable footage or incomplete validated run')
    key = f'{version}-{seed}'
    title = version.upper().replace('-', '.') + ' · ' + launch['stage_title']
    if not report.get('valid'):
        title += ' · 중단'
    row = dict(id=key, run=run.name, title=title, seed=seed, sim_s=(count-1)/5,
               finished_kst=resources['finished_kst'], valid=report.get('valid', False),
               video=f'media/{key}.mp4', code=launch['code'], zip_sha256=launch['zip_sha256'],
               result_sha256=report.get('result_sha256'), raw_points=report.get('raw_points'),
               success=report.get('success'), first_sleeve_points=report.get(
                   'score_items', {}).get('first_sleeve', {}).get('points'))
    out = run/'publication'
    out.mkdir(exist_ok=True)
    video, poster = out/row['video'], out/f'media/{key}-poster.jpg'
    if not (out/'row.json').exists():
        video.parent.mkdir(exist_ok=True)
        with TemporaryDirectory(dir=out) as folder:
            tmp = Path(folder)
            render(frames, tmp/video.name, tmp/poster.name, row, count, duration_s=steps//20)
            checks = verify(tmp/video.name, tmp/poster.name, count)
            (tmp/video.name).replace(video)
            (tmp/poster.name).replace(poster)
            (tmp/'row.json').write_text(json.dumps(dict(row, **checks), allow_nan=False))
            (tmp/'row.json').replace(out/'row.json')
    row.update(verify(video, poster, count))
    if read(out/'row.json') != row:
        raise ValueError('Changed publication evidence')
    return row, video, poster


def publish(run, *, local=False, prepare_only=False, root=None):
    if local and prepare_only:
        raise ValueError('Choose one publication mode')
    if root is None:
        root = ROOT
    row, video, poster = prepare(run)
    out = run/'publication'
    env = dict(os.environ, GIT_TERMINAL_PROMPT='0')

    def git(*args, **extra):
        return subprocess.check_output(['git', *args], cwd=root, text=True, timeout=120,
                                       env=dict(env, **extra)).strip()

    if not prepare_only and git('status', '--porcelain'):
        raise RuntimeError(f'Clean the development worktree before publishing {run.name}')
    if not local and not prepare_only:
        if any(git('remote', 'get-url', *flags, '--all', 'origin') != ORIGIN
               for flags in ((), ('--push',))):
            raise ValueError('Unexpected gallery remote')
        git('fetch', '--no-tags', 'origin', 'main')
        git('merge', '--ff-only', 'FETCH_HEAD')
        if git('rev-parse', 'FETCH_HEAD') != git('rev-parse', 'HEAD'):
            raise ValueError('Publish validated source commits before publishing a pilot')
    gallery = root/GALLERY
    index = read(gallery/'latest.json')
    for item in index['runs'] + read(gallery/'records.json')['runs']:
        if item['run'] == run.name or item['id'] == row['id']:
            if (all(item.get(k) == v for k, v in row.items())
                    and digest(gallery/row['video']) == row['video_sha256']
                    and digest(gallery/'media'/poster.name) == row['poster_sha256']):
                return item
            raise ValueError('Conflicting publication ID')
    if any((gallery/'media'/p.name).exists() for p in (video, poster)):
        raise FileExistsError('Media path already exists')
    index['runs'].insert(0, row)
    latest = out/'latest.json'
    with TemporaryDirectory(dir=out) as folder:
        pending = Path(folder)/'latest.json'
        pending.write_text(json.dumps(index, ensure_ascii=False, indent=2, allow_nan=False)+'\n')
        pending.replace(latest)
    if prepare_only:
        return row
    # Create an isolated commit. A failed push leaves the visible gallery untouched.
    head = git('rev-parse', 'HEAD')
    with TemporaryDirectory() as tmp:
        opts = dict(GIT_INDEX_FILE=str(Path(tmp)/'index'))
        git('read-tree', head, **opts)
        for path in (latest, video, poster):
            blob = git('hash-object', '-w', path.resolve())
            git('update-index', '--add', '--cacheinfo', '100644', blob,
                GALLERY/path.relative_to(out), **opts)
        commit = git('commit-tree', git('write-tree', **opts), '-p', head, '-m',
                     f"Publish {row['title']} ({run.name})")
    if not local:
        git('push', '--no-follow-tags', 'origin', f'{commit}:refs/heads/main')
        if git('ls-remote', 'origin', 'refs/heads/main').split()[0] != commit:
            raise RuntimeError('Verify origin/main before retrying publication')
    git('merge', '--ff-only', commit)
    return row


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--local', action='store_true')
    modes.add_argument('--prepare-only', action='store_true')
    args = parser.parse_args()
    print(json.dumps(publish(args.run.resolve(), local=args.local, prepare_only=args.prepare_only),
                     ensure_ascii=False))
